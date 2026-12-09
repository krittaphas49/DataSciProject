"""Run the full CCTV dataset and export three audit and traffic CSVs."""
from __future__ import annotations

import argparse
import ast
import csv
import fcntl
import hashlib
import math
import sqlite3
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sys

import torch
from PIL import Image, ImageOps
from PIL.Image import open as open_source_image  # Bind before Ultralytics patches Image.open.
from ultralytics import YOLO, __version__ as ultralytics_version

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import road_coverage as road
from pipeline import traffic_integration as integration
from src.classification import traffic_classifier as classifier


ROOT = integration.ROOT
RESULTS = ROOT / "results"
BATCH_SIZE = 64
IMAGE_FIELDS = (
    "camera_id camera_name image_path timestamp date hour_start yolo_road_coverage_percent "
    "yolo_traffic_class resnet18_traffic_class resnet_score_low resnet_score_medium "
    "resnet_score_high agreement_status image_quality_status exclusion_reason processing_status"
).split()
EXCLUDED_FIELDS = "camera_id image_path timestamp exclusion_reason".split()
HOURLY_FIELDS = (
    "camera_id camera_name date hour_start average_road_coverage_percent hourly_traffic_class "
    "total_images valid_images agreed_images disagreed_images unavailable_images excluded_images "
    "data_completeness quality_status"
).split()


def file_stamp(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def inventory():
    return {
        path.relative_to(ROOT).as_posix(): file_stamp(path)
        for path in road.IMAGE_ROOT.rglob("*")
        if path.suffix.lower() in road.IMAGE_EXTENSIONS and path.is_file()
    }


def input_hashes():
    inputs = (classifier.CHECKPOINT, road.DEFAULT_WEIGHTS, road.ROI_FILE,
              road.OBSTACLE_FILE, integration.CONFIG, Path(__file__),
              Path(integration.__file__), Path(road.__file__), Path(classifier.__file__))
    hashes = {}
    for path in inputs:
        with path.open("rb") as stream:
            hashes[path.relative_to(ROOT).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def start_checkpoint(db, signature):
    db.execute("CREATE TABLE IF NOT EXISTS config (signature TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS predictions (image_path TEXT PRIMARY KEY, "
               "size INTEGER NOT NULL, mtime INTEGER NOT NULL, "
               + ", ".join(f"{field} TEXT NOT NULL" for field in IMAGE_FIELDS if field != "image_path") + ")")
    version = db.execute("SELECT signature FROM config").fetchone()
    if version and version[0] != signature:
        raise ValueError("Full-run checkpoint belongs to a different pipeline version or device. "
                         "Preserve the existing checkpoint before starting that version.")
    if version is None:
        db.execute("INSERT INTO config VALUES (?)", (signature,))
    db.commit()


def decode_source(relative):
    path = ROOT / relative
    row = dict.fromkeys(IMAGE_FIELDS, "")
    row.update(image_path=relative, agreement_status="unavailable", processing_status="excluded")
    try:
        camera, name, timestamp = classifier.parse_image_path(path)
        if camera != path.parent.name:
            raise ValueError("camera folder and filename ID disagree")
        row.update(camera_id=camera, camera_name=name, timestamp=timestamp.isoformat(),
                   date=timestamp.date().isoformat(),
                   hour_start=timestamp.replace(minute=0, second=0, microsecond=0).isoformat())
    except ValueError as error:
        row.update(camera_id=path.parent.name, processing_status="failed",
                   image_quality_status="not_checked", exclusion_reason=f"invalid_filename: {error}")
        return row, None
    try:
        with open_source_image(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        row.update(image_quality_status="unusable", exclusion_reason=f"unreadable_image: {type(error).__name__}")
        return row, None
    extrema = image.getextrema()
    max_range = max(high - low for low, high in extrema)
    if max_range <= 8:
        reason = "blank_near_white" if min(low for low, _ in extrema) >= 245 else (
            "blank_near_black" if max(high for _, high in extrema) <= 10 else "blank_near_uniform")
        row.update(image_quality_status="unusable", exclusion_reason=reason)
        return row, None
    quality = "flagged:low_contrast" if max_range <= 20 else "ok"
    row.update(image_quality_status=quality, processing_status="processed")
    return row, image


def fail(row, reason):
    row["processing_status"] = "failed"
    row["exclusion_reason"] = "; ".join(filter(None, (row["exclusion_reason"], reason)))


@torch.inference_mode()
def classify_batch(pending, model, device):
    if not pending:
        return
    try:
        inputs = torch.stack([tensor for _, tensor in pending]).to(device)
        probabilities = model(inputs).softmax(1).cpu().tolist()
    except (RuntimeError, ValueError) as error:
        if len(pending) == 1:
            fail(pending[0][0], f"resnet_failure: {type(error).__name__}")
        else:
            mid = len(pending) // 2
            classify_batch(pending[:mid], model, device)
            classify_batch(pending[mid:], model, device)
        return
    for (row, _), scores in zip(pending, probabilities, strict=True):
        if not all(math.isfinite(score) and 0 <= score <= 1 for score in scores):
            fail(row, "resnet_failure: invalid_scores")
            continue
        row.update(resnet18_traffic_class=classifier.CLASSES[max(range(3), key=scores.__getitem__)],
                   resnet_score_low=f"{scores[0]:.8f}", resnet_score_medium=f"{scores[1]:.8f}",
                   resnet_score_high=f"{scores[2]:.8f}")


def predict_batch(paths, resnet, transform, yolo, device, rois, obstacles, config):
    import numpy as np

    rows, pending = [], []
    for relative in paths:
        row, image = decode_source(relative)
        rows.append(row)
        if image is None:
            continue
        camera = row["camera_id"]
        if camera not in rois:
            row["processing_status"] = "missing_road_roi"
        else:
            try:
                value, _, quality = integration.yolo_measure(
                    yolo, np.asarray(image), ROOT / relative, rois[camera], str(device),
                    obstacles, keep_zero=True)
                if value is None or not math.isfinite(value) or not 0 <= value <= 100:
                    raise ValueError("Invalid YOLO coverage")
                row.update(yolo_road_coverage_percent=str(value),
                           yolo_traffic_class=integration.coverage_class(value, config))
                if quality != "ok":
                    existing = row["image_quality_status"].removeprefix("flagged:")
                    flags = (existing, quality) if existing != "ok" else (quality,)
                    row["image_quality_status"] = "flagged:" + ";".join(flags)
            except Exception as error:
                fail(row, f"yolo_failure: {type(error).__name__}: {str(error).splitlines()[0][:180] if str(error) else 'no details'}")
        try:
            pending.append((row, transform(image)))
        except (RuntimeError, ValueError) as error:
            fail(row, f"resnet_preprocessing_failure: {type(error).__name__}")
    classify_batch(pending, resnet, device)
    for row in rows:
        yolo_label, resnet_label = row["yolo_traffic_class"], row["resnet18_traffic_class"]
        if yolo_label and resnet_label and row["processing_status"] == "processed":
            row["agreement_status"] = "agree" if yolo_label == resnet_label else "disagree"
    return rows


def hourly_record(key, rows, config):
    camera, date, hour = key
    counts = Counter(row["agreement_status"] for row in rows if not row["exclusion_reason"])
    agreed = [row for row in rows if row["agreement_status"] == "agree" and not row["exclusion_reason"]]
    values = [float(row["yolo_road_coverage_percent"]) for row in agreed]
    valid = counts.total()
    expected = config["expected_observations_per_hour"]
    if len(values) < config["minimum_valid_observations"]:
        average, quality = None, "insufficient_data"
    else:
        average = math.fsum(values) / len(values)
        if counts["disagree"] or counts["unavailable"] or any(
                row["image_quality_status"].startswith("flagged:") for row in agreed):
            quality = "provisional"
        else:
            quality = "complete" if len(values) >= expected else "partial"
    return dict(camera_id=camera, camera_name=rows[0]["camera_name"], date=date, hour_start=hour,
                average_road_coverage_percent="" if average is None else f"{average:.6f}",
                hourly_traffic_class=integration.coverage_class(average, config), total_images=len(rows),
                valid_images=valid, agreed_images=counts["agree"], disagreed_images=counts["disagree"],
                unavailable_images=counts["unavailable"], excluded_images=len(rows) - valid,
                data_completeness=f"{min(len(values) / expected, 1) * 100:.2f}", quality_status=quality)


def export(db, sources, config, updates=None):
    groups = defaultdict(list)
    statuses, agreements = Counter(), Counter()
    with tempfile.TemporaryDirectory(prefix=".traffic_full_", dir=RESULTS) as directory:
        staging = Path(directory)
        image_csv = staging / "traffic_image_level_full.csv"
        excluded_csv = staging / "excluded_images.csv"
        with (image_csv.open("w", encoding="utf-8-sig", newline="") as images,
              excluded_csv.open("w", encoding="utf-8-sig", newline="") as excluded):
            image_writer = csv.DictWriter(images, IMAGE_FIELDS)
            exclusion_writer = csv.DictWriter(excluded, EXCLUDED_FIELDS, extrasaction="ignore")
            image_writer.writeheader()
            exclusion_writer.writeheader()
            for record in db.execute("SELECT * FROM predictions ORDER BY image_path"):
                relative = record["image_path"]
                if relative not in sources:
                    continue
                if sources[relative] != (record["size"], record["mtime"]):
                    raise ValueError(f"Checkpoint has stale data for {relative}")
                row = {field: record[field] for field in IMAGE_FIELDS}
                if updates and relative in updates:
                    row.update(updates[relative])
                statuses[row["processing_status"]] += 1
                agreements[row["agreement_status"]] += 1
                if row["exclusion_reason"]:
                    exclusion_writer.writerow(row)
                if row["hour_start"]:
                    groups[row["camera_id"], row["date"], row["hour_start"]].append(row)
                image_writer.writerow(row)
        if statuses.total() != len(sources):
            raise ValueError("Checkpoint does not cover every discovered image")
        hourly = [hourly_record(key, rows, config) for key, rows in sorted(groups.items())]
        integration.atomic_csv(staging / "hourly_traffic_full.csv", HOURLY_FIELDS, hourly)
        for path in sorted(staging.iterdir()):
            path.replace(RESULTS / path.name)
    quality = Counter(row["quality_status"] for row in hourly)
    print(f"discovered={len(sources)} statuses={dict(statuses)} agreements={dict(agreements)} "
          f"hourly={len(hourly)} hourly_quality={dict(quality)}", flush=True)


def run(db):
    sources = inventory()
    if not sources:
        raise ValueError("No CCTV images found")
    config = integration.load_config()
    rois, obstacles = road.load_rois(), road.load_obstacle_masks()
    device = classifier.device_for_run()
    if device.type == "cpu":
        torch.set_num_threads(min(6, torch.get_num_threads()))
    hashes = input_hashes()
    start_checkpoint(db, repr((hashes, str(device), torch.__version__, ultralytics_version, Image.__version__)))
    saved = {row["image_path"]: (row["size"], row["mtime"])
             for row in db.execute("SELECT image_path,size,mtime FROM predictions WHERE processing_status != 'failed'")}
    pending = [relative for relative, stamp in sources.items() if saved.get(relative) != stamp]
    pending.sort(key=lambda relative: (Path(relative).parent.name not in rois, relative))
    print(f"discovered={len(sources)} resume_skip={len(sources) - len(pending)} "
          f"remaining={len(pending)} device={device}", flush=True)
    if pending:
        resnet, _ = classifier.load_checkpoint()
        transform = classifier.transform()
        yolo = YOLO(road.DEFAULT_WEIGHTS)
        if yolo.task != "segment":
            raise ValueError("The configured YOLO weights are not a segmentation model")
        columns = [*IMAGE_FIELDS, "size", "mtime"]
        insert = f"INSERT OR REPLACE INTO predictions ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})"
        last_report = 0
        for offset in range(0, len(pending), BATCH_SIZE):
            batch = pending[offset:offset + BATCH_SIZE]
            rows = predict_batch(batch, resnet, transform, yolo, device, rois, obstacles, config)
            for relative in batch:
                if file_stamp(ROOT / relative) != sources[relative]:
                    raise ValueError(f"Source changed during inference: {relative}")
            with db:
                db.executemany(insert, ((*[row[field] for field in IMAGE_FIELDS], *sources[row["image_path"]])
                                        for row in rows))
            remaining = len(pending) - offset - len(batch)
            now = time.monotonic()
            if now - last_report >= 30 or not remaining:
                print(f"saved={len(sources) - remaining}/{len(sources)} remaining={remaining}", flush=True)
                last_report = now
    if inventory() != sources or input_hashes() != hashes:
        raise ValueError("Source inventory, model weights, configuration or pipeline changed during the run")
    export(db, sources, config)


def measure_saved_frame(model, relative, stamp, entry, device, obstacles):
    import numpy as np

    row, image = decode_source(relative)
    if image is None or file_stamp(ROOT / relative) != stamp:
        raise ValueError(f"Saved usable source changed during coverage inference: {relative}")
    quality = row["image_quality_status"]
    try:
        percent, _, flags = integration.yolo_measure(
            model, np.asarray(image), ROOT / relative, entry, str(device), obstacles, keep_zero=True)
        if percent is None or not math.isfinite(percent) or not 0 <= percent <= 100:
            raise ValueError("Invalid YOLO coverage")
        if flags != "ok":
            previous = quality.removeprefix("flagged:")
            quality = "flagged:" + ";".join((flags,) if previous == "ok" else (previous, flags))
        return str(percent), quality, ""
    except Exception as exc:
        return "", quality, f"yolo_failure: {type(exc).__name__}: {str(exc)[:180]}"


def complete_yolo(db, *, cameras=None, export_results=True):
    """Add YOLO coverage to the saved ResNet18 rows as road outlines become available."""
    sources = inventory()
    config = integration.load_config()
    obstacles = road.load_obstacle_masks()
    hashes = input_hashes()
    original, *_ = ast.literal_eval(db.execute("SELECT signature FROM config").fetchone()[0])
    stable = hashes.keys() - {Path(__file__).resolve().relative_to(ROOT).as_posix(), "config/road_rois.json"}
    if any(hashes[name] != original.get(name) for name in stable):
        raise ValueError("Model, obstacle mask or prediction settings changed since the saved run")
    saved = {row["image_path"]: (row["size"], row["mtime"])
             for row in db.execute("SELECT image_path,size,mtime FROM predictions")}
    if saved != sources:
        raise ValueError("Source images differ from the saved ResNet18 run")
    by_camera = defaultdict(list)
    for row in db.execute("SELECT * FROM predictions WHERE processing_status = 'missing_road_roi' ORDER BY image_path"):
        if cameras is None or row["camera_id"] in cameras:
            by_camera[row["camera_id"]].append(row)
    db.execute("CREATE TABLE IF NOT EXISTS yolo_backfill (image_path TEXT PRIMARY KEY, "
               "signature TEXT NOT NULL, coverage TEXT NOT NULL, quality TEXT NOT NULL, error TEXT NOT NULL)")
    db.commit()
    device = classifier.device_for_run()
    worker_count = (3 if export_results else 2) if device.type == "cpu" else 1
    if device.type == "cpu":
        torch.set_num_threads(min(2, torch.get_num_threads()))
    version = ([(name, hashes[name]) for name in sorted(stable)], str(device), torch.__version__, ultralytics_version)
    models = []
    checked = {}
    while True:
        rois = road.load_rois()
        ready = {}
        for camera, entry in rois.items():
            if camera in by_camera:
                signature = hashlib.sha256(repr((version, entry)).encode()).hexdigest()
                if checked.get(camera) != signature:
                    ready[camera] = signature
        if not ready:
            break
        for camera, signature in sorted(ready.items(), key=lambda item: int(item[0]), reverse=not export_results):
            cached = {record[0] for record in db.execute(
                "SELECT image_path FROM yolo_backfill WHERE signature=? AND error=''", (signature,))}
            queue = [row["image_path"] for row in by_camera[camera] if row["image_path"] not in cached]
            print(f"camera={camera} remaining={len(queue)} device={device}", flush=True)
            if queue and not models:
                models = [YOLO(road.DEFAULT_WEIGHTS) for _ in range(worker_count)]
                if any(model.task != "segment" for model in models):
                    raise ValueError("The configured YOLO weights are not a segmentation model")
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                for offset in range(0, len(queue), BATCH_SIZE):
                    paths = queue[offset:offset + BATCH_SIZE]

                    def measure_lane(lane):
                        return [(relative, signature, *measure_saved_frame(
                            models[lane], relative, sources[relative], rois[camera], device, obstacles))
                            for relative in paths[lane::worker_count]]

                    batch = [item for lane in executor.map(measure_lane, range(worker_count)) for item in lane]
                    with db:
                        db.executemany("INSERT OR REPLACE INTO yolo_backfill VALUES (?,?,?,?,?)", batch)
                    saved_count = offset + len(paths)
                    if saved_count % 256 == 0 or saved_count == len(queue):
                        print(f"camera={camera} saved={saved_count}/{len(queue)}", flush=True)
            checked[camera] = signature
    current_hashes = input_hashes()
    if inventory() != sources or any(current_hashes[key] != hashes[key] for key in stable):
        raise ValueError("Source images, model or configuration changed during YOLO backfill")
    if not export_results:
        return
    backfill = {r["image_path"]: r for r in db.execute("SELECT * FROM yolo_backfill")}
    updates = {}
    for camera, rows in by_camera.items():
        for row in rows:
            result = backfill.get(row["image_path"])
            if result is None or checked.get(camera) != result["signature"]:
                continue
            if result["error"]:
                updates[row["image_path"]] = dict(processing_status="failed", exclusion_reason=result["error"])
                continue
            label = integration.coverage_class(float(result["coverage"]), config)
            updates[row["image_path"]] = dict(
                yolo_road_coverage_percent=result["coverage"], yolo_traffic_class=label,
                image_quality_status=result["quality"], processing_status="processed",
                agreement_status="agree" if label == row["resnet18_traffic_class"] else "disagree")
    export(db, sources, config, updates)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--complete-yolo", action="store_true", help="Reuse saved ResNet18 results and add road coverage")
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    lock = Path(tempfile.gettempdir()) / ("traffic_full_" + hashlib.sha256(str(ROOT).encode()).hexdigest()[:16] + ".lock")
    with lock.open("a") as lockfile:
        fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(RESULTS / ".traffic_full.sqlite3")) as checkpoint:
            checkpoint.row_factory = sqlite3.Row
            (complete_yolo if args.complete_yolo else run)(checkpoint)
