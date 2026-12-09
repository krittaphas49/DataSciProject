#!/usr/bin/env python3
"""Run existing ResNet18 and YOLO coverage on the same CCTV files; review in CSV."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import shutil
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import sys

import numpy as np
import torch
from PIL import Image, ImageOps

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import road_coverage as coverage
from src.classification import traffic_classifier as classifier


ROOT = Path(__file__).resolve().parents[1]
IMAGE_CSV = ROOT / "results/traffic_image_level.csv"
HOURLY_CSV = ROOT / "results/hourly_traffic_final.csv"
CONFIG = ROOT / "config/traffic_integration.json"
CLASSES = classifier.CLASSES
IMAGE_FIELDS = [
    "camera_id", "camera_name", "image_path", "timestamp", "yolo_road_coverage",
    "yolo_class", "resnet18_class", "resnet_score_low", "resnet_score_medium",
    "resnet_score_high", "agreement", "status", "human_label",
    "corrected_coverage_percent", "review_decision", "final_coverage_percent",
    "resnet_model_version", "yolo_model_name", "yolo_mode", "quality_flag",
    "coverage_threshold_version", "obstacle_mask_version",
]
HOURLY_FIELDS = [
    "camera_id", "camera_name", "date", "hour_start",
    "average_road_coverage_percent", "hourly_traffic_class", "total_observations",
    "valid_observations", "pending_review", "rejected_observations",
    "data_completeness", "quality_status",
]
REVIEW_FIELDS = ("human_label", "corrected_coverage_percent", "review_decision")
OPTIONAL_IMAGE_FIELDS = {"obstacle_mask_version"}  # Absent from the original pilot CSV.
ACCEPTED = {"accepted_provisional", "accepted_human", "accepted_corrected"}


def load_config(path: Path = CONFIG) -> dict:
    config = json.loads(path.read_text(encoding="utf-8"))
    low = float(config["low_below_percent"])
    high = float(config["high_at_or_above_percent"])
    expected = int(config["expected_observations_per_hour"])
    minimum = int(config["minimum_valid_observations"])
    if not (0 <= low < high <= 100 and 0 < minimum <= expected):
        raise ValueError("Invalid coverage thresholds or hourly observation counts")
    if not config.get("threshold_version"):
        raise ValueError("threshold_version is required")
    return config


def coverage_class(value: float | None, config: dict) -> str:
    if value is None:
        return ""
    if value < float(config["low_below_percent"]):
        return "Low"
    if value < float(config["high_at_or_above_percent"]):
        return "Medium"
    return "High"


def optional_percent(raw: str, field: str, path: str) -> float | None:
    raw = raw or ""
    if not raw.strip():
        return None
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{path}: {field} must be a number from 0 to 100") from exc
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError(f"{path}: {field} must be a number from 0 to 100")
    return value


def apply_review(row: dict, config: dict) -> dict:
    """Recalculate derived fields while leaving the three human-editable fields intact."""
    result = row.copy()
    path = row.get("image_path", "<unknown image>")
    yolo_value = optional_percent(row.get("yolo_road_coverage", ""), "yolo_road_coverage", path)
    correction = optional_percent(row.get("corrected_coverage_percent", ""),
                                  "corrected_coverage_percent", path)
    human = row.get("human_label", "").strip().title()
    decision = row.get("review_decision", "").strip().lower()
    if human and human not in CLASSES:
        raise ValueError(f"{path}: human_label must be Low, Medium, High, or blank")
    if decision not in ("", "accept_yolo", "exclude"):
        raise ValueError(f"{path}: review_decision must be accept_yolo, exclude, or blank")
    if decision == "accept_yolo" and correction is not None:
        raise ValueError(f"{path}: choose accept_yolo or enter a corrected percentage, not both")
    yolo_label = coverage_class(yolo_value, config)
    resnet_label = row.get("resnet18_class", "")
    if resnet_label and resnet_label not in CLASSES:
        raise ValueError(f"{path}: invalid resnet18_class")
    agreement = ("agree" if yolo_label == resnet_label else "disagree") if yolo_label and resnet_label else "unavailable"
    status = "pending_review"
    final = None
    if decision == "exclude":
        status = "excluded"
    elif human:
        if correction is not None:
            status, final = "accepted_corrected", correction
        elif human == yolo_label and decision == "accept_yolo" and yolo_value is not None:
            status, final = "accepted_human", yolo_value
        elif human != yolo_label:
            status = "excluded"
    elif correction is not None:
        status = "pending_review"
    elif agreement == "agree" and yolo_value is not None:
        status, final = "accepted_provisional", yolo_value
    result.update(yolo_class=yolo_label, agreement=agreement, status=status,
                  final_coverage_percent=f"{final:.4f}" if final is not None else "",
                  coverage_threshold_version=config["threshold_version"])
    return result


def read_image_rows(path: Path = IMAGE_CSV) -> tuple[list[dict], list[str]]:
    if not path.exists():
        return [], IMAGE_FIELDS.copy()
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        fields = list(reader.fieldnames or [])
        missing = set(IMAGE_FIELDS) - set(fields) - OPTIONAL_IMAGE_FIELDS
        if missing:
            raise ValueError(f"Image CSV is missing columns: {sorted(missing)}")
        rows = list(reader)
    for field in sorted(OPTIONAL_IMAGE_FIELDS - set(fields)):
        fields.append(field)
        for row in rows:
            row[field] = ""
    paths = [row["image_path"] for row in rows]
    if len(paths) != len(set(paths)):
        raise ValueError("Image CSV has duplicate image_path records")
    return rows, fields


def atomic_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8-sig",
                                         dir=path.parent, prefix=".traffic_", suffix=".tmp",
                                         delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def aggregate_rows(rows: list[dict], config: dict) -> tuple[list[dict], list[dict]]:
    updated = [apply_review(row, config) for row in rows]
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in updated:
        if not row.get("camera_id") or not row.get("timestamp"):
            continue
        timestamp = datetime.fromisoformat(row["timestamp"])
        if timestamp.utcoffset() is None or timestamp.utcoffset().total_seconds() != 7 * 3600:
            raise ValueError(f"{row['image_path']}: timestamp must use Asia/Bangkok (+07:00)")
        hour = timestamp.replace(minute=0, second=0, microsecond=0).isoformat()
        groups[(row["camera_id"], timestamp.date().isoformat(), hour)].append(row)
    hourly = []
    expected = int(config["expected_observations_per_hour"])
    minimum = int(config["minimum_valid_observations"])
    for (camera_id, date, hour), items in sorted(groups.items()):
        values = [float(row["final_coverage_percent"]) for row in items
                  if row["status"] in ACCEPTED and row["final_coverage_percent"] != ""]
        valid = len(values)
        pending = sum(row["status"] == "pending_review" for row in items)
        rejected = sum(row["status"] == "excluded" for row in items)
        names = Counter(row["camera_name"] for row in items if row["camera_name"])
        average = sum(values) / valid if valid >= minimum else None
        if valid < minimum:
            quality = "insufficient_data"
        elif len(items) > expected:
            quality = "more_than_expected"
        elif pending:
            quality = "provisional"
        elif valid < expected:
            quality = "partial"
        else:
            quality = "complete"
        hourly.append({
            "camera_id": camera_id,
            "camera_name": names.most_common(1)[0][0] if names else "",
            "date": date,
            "hour_start": hour,
            "average_road_coverage_percent": f"{average:.2f}" if average is not None else "",
            "hourly_traffic_class": coverage_class(average, config) if average is not None else "",
            "total_observations": len(items),
            "valid_observations": valid,
            "pending_review": pending,
            "rejected_observations": rejected,
            "data_completeness": f"{min(valid / expected, 1) * 100:.2f}",
            "quality_status": quality,
        })
    return updated, hourly


def aggregate_files(image_csv: Path = IMAGE_CSV, hourly_csv: Path = HOURLY_CSV,
                    config_path: Path = CONFIG) -> tuple[int, int]:
    config = load_config(config_path)
    rows, fields = read_image_rows(image_csv)
    updated, hourly = aggregate_rows(rows, config)
    atomic_csv(image_csv, fields, updated)
    atomic_csv(hourly_csv, HOURLY_FIELDS, hourly)
    return len(updated), len(hourly)


def obstacle_version(entry: dict) -> str:
    encoded = json.dumps(entry, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "camera88_obstacle_" + hashlib.sha256(encoded).hexdigest()[:12]


def pilot_images(rois: dict, sample: int, seed: int) -> list[Path]:
    """Choose complete hour blocks so the pilot exercises hourly averages."""
    if sample < 1 or sample % (len(rois) * 2 * 6):
        raise ValueError("--sample must be a positive multiple of 48 for four ROI cameras")
    rng = random.Random(seed)
    hours_per_period = sample // (len(rois) * 2 * 6)
    selected = []
    for camera_id in sorted(rois, key=int):
        by_hour: dict[datetime, list[Path]] = defaultdict(list)
        for path in (ROOT / "cctv_images" / camera_id).glob("*.jpg"):
            try:
                parsed_id, _, timestamp = classifier.parse_image_path(path)
            except ValueError:
                continue
            if parsed_id == camera_id:
                by_hour[timestamp.replace(minute=0, second=0, microsecond=0)].append(path)
        for period in ("day", "night"):
            candidates = [(hour, sorted(paths)) for hour, paths in by_hour.items()
                          if len(paths) >= 6 and ((7 <= hour.hour < 18) if period == "day"
                                                  else (hour.hour >= 19 or hour.hour < 6))]
            by_date: dict[str, list[tuple[datetime, list[Path]]]] = defaultdict(list)
            for hour, paths in candidates:
                by_date[hour.date().isoformat()].append((hour, paths))
            for group in by_date.values():
                rng.shuffle(group)
            dates = sorted(by_date)
            rng.shuffle(dates)
            chosen = []
            while len(chosen) < hours_per_period and any(by_date.values()):
                for date in dates:
                    if by_date[date] and len(chosen) < hours_per_period:
                        chosen.append(by_date[date].pop())
            if len(chosen) != hours_per_period:
                raise ValueError(f"Camera {camera_id} has too few complete {period} hours")
            selected.extend(path for _, paths in chosen for path in paths[:6])
    assert len(selected) == sample and len({p.as_posix() for p in selected}) == sample
    return sorted(selected)


def yolo_measure(model, image: np.ndarray, image_path: Path, entry: dict,
                 device: str, obstacles: dict, *, keep_zero: bool = False
                 ) -> tuple[float | None, str, str]:
    height, width = image.shape[:2]
    camera_id = coverage.camera_id_for(image_path)
    original_road = coverage.roi_mask(entry, width, height)
    road = coverage.observable_road_mask(entry, width, height, camera_id, obstacles)
    # Preserve the original detection path; clip only the physical obstruction
    # out of the final road and vehicle pixel counts.
    mode = coverage.choose_mode(image, original_road, image_path, "auto", 85, 150, 18)
    if mode == "night":
        quality, _, _ = coverage.image_quality(image, original_road)
        enhanced = coverage.enhance_night_image(image)
        masks = coverage.infer_vehicle_masks(model, image, entry, device, 960, 0.20, 0.25)
        masks.extend(coverage.infer_vehicle_masks(model, enhanced, entry, device,
                                                  960, 0.28, 0.30))
    else:
        quality = "ok"
        masks = coverage.infer_vehicle_masks(model, image, entry, device, 960, 0.15, 0.20)
    masks = coverage.dedupe_masks(masks)
    if mode == "night":
        masks, rejected = coverage.screen_night_masks(masks, original_road)
        if rejected.any():
            quality = ("" if quality == "ok" else quality + ";") + "oversized_mask_review"
    _, _, value, count, _ = coverage.calculate_coverage(road, masks)
    if mode == "night" and count == 0:
        quality = ("" if quality == "ok" else quality + ";") + "no_detections_review"
        if not keep_zero:
            value = None
    return value, mode, quality


def predict_one(path: Path, resnet, resnet_version: str, yolo, yolo_device: str,
                rois: dict, obstacles: dict, config: dict) -> dict:
    relative = path.relative_to(ROOT).as_posix()
    row = {field: "" for field in IMAGE_FIELDS}
    row.update(image_path=relative, resnet_model_version=resnet_version,
               yolo_model_name=coverage.DEFAULT_WEIGHTS.name,
               coverage_threshold_version=config["threshold_version"])
    try:
        camera_id, name, timestamp = classifier.parse_image_path(path)
        if path.parent.name != camera_id:
            raise ValueError("camera folder and filename ID disagree")
        row.update(camera_id=camera_id, camera_name=name, timestamp=timestamp.isoformat())
        if camera_id in obstacles:
            row["obstacle_mask_version"] = obstacle_version(obstacles[camera_id])
    except ValueError as exc:
        row["quality_flag"] = f"filename_error:{exc}"
        return apply_review(row, config)
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        pixels = np.asarray(image)
    except Exception as exc:
        row["quality_flag"] = f"unreadable_image:{type(exc).__name__}"
        return apply_review(row, config)
    if np.all(pixels == 255):
        row["quality_flag"] = "blank_white_frame"
        return apply_review(row, config)
    try:
        tensor = classifier.transform()(image).unsqueeze(0)
        with torch.inference_mode():
            scores = resnet(tensor.to(next(resnet.parameters()).device)).softmax(1).cpu()[0].tolist()
        row.update(resnet18_class=CLASSES[max(range(3), key=lambda i: scores[i])],
                   resnet_score_low=f"{scores[0]:.6f}",
                   resnet_score_medium=f"{scores[1]:.6f}",
                   resnet_score_high=f"{scores[2]:.6f}")
    except Exception as exc:
        row["quality_flag"] = f"resnet_error:{type(exc).__name__}"
    if camera_id not in rois:
        row["quality_flag"] = ";".join(filter(None, (row["quality_flag"], "missing_road_roi")))
        return apply_review(row, config)
    try:
        value, mode, quality = yolo_measure(yolo, pixels, path, rois[camera_id],
                                            yolo_device, obstacles)
        row["yolo_mode"] = mode
        row["quality_flag"] = ";".join(filter(None, (row["quality_flag"], quality)))
        if value is not None:
            row["yolo_road_coverage"] = f"{value:.4f}"
    except Exception as exc:
        row["quality_flag"] = ";".join(filter(None, (row["quality_flag"],
                                                        f"yolo_error:{type(exc).__name__}")))
    return apply_review(row, config)


def run_predict(args: argparse.Namespace) -> None:
    config = load_config()
    rois = coverage.load_rois()
    obstacles = coverage.load_obstacle_masks()
    if args.image:
        paths = [path.resolve() for path in args.image]
    elif args.all_cameras:
        camera_dirs = {p.name for p in (ROOT / "cctv_images").iterdir() if p.is_dir()}
        missing = camera_dirs - set(rois)
        if missing:
            raise ValueError(f"{len(missing)} cameras lack road ROIs; complete their ROIs before a full run")
        paths = classifier.iter_images()
    else:
        paths = pilot_images(rois, args.sample, args.seed)
    for path in paths:
        try:
            relative = path.relative_to(ROOT / "cctv_images")
        except ValueError as exc:
            raise ValueError(f"Only original files in cctv_images are supported: {path}") from exc
        if len(relative.parts) != 2 or not path.is_file():
            raise ValueError(f"Expected cctv_images/<camera_id>/<filename>: {path}")
    if len({p.as_posix() for p in paths}) != len(paths):
        raise ValueError("Selection contains duplicate image paths")
    existing, fields = read_image_rows()
    seen = {row["image_path"] for row in existing}
    resnet, actual_version = classifier.load_checkpoint()
    for row in existing:
        if row["resnet_model_version"] and row["resnet_model_version"] != actual_version:
            raise ValueError("Existing CSV uses a different ResNet checkpoint; preserve reviews before changing models")
        if row["yolo_model_name"] and row["yolo_model_name"] != coverage.DEFAULT_WEIGHTS.name:
            raise ValueError("Existing CSV uses different YOLO weights")
    selected = [path for path in paths if path.relative_to(ROOT).as_posix() not in seen]
    print(f"selected={len(paths)} new={len(selected)} cameras={len({p.parent.name for p in paths})}", flush=True)
    if selected:
        if not coverage.DEFAULT_WEIGHTS.is_file():
            raise FileNotFoundError(f"YOLO segmentation weights missing: {coverage.DEFAULT_WEIGHTS}")
        from ultralytics import YOLO
        yolo = YOLO(coverage.DEFAULT_WEIGHTS)
        if yolo.task != "segment":
            raise ValueError("YOLO weights are not a segmentation model")
        yolo_device = "mps" if torch.backends.mps.is_available() else "cpu"
        IMAGE_CSV.parent.mkdir(parents=True, exist_ok=True)
        new_file = not IMAGE_CSV.exists()
        if not new_file:
            atomic_csv(IMAGE_CSV, fields, existing)  # Add optional columns before appending.
        with IMAGE_CSV.open("w" if new_file else "a", newline="",
                            encoding="utf-8-sig" if new_file else "utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
            if new_file:
                writer.writeheader()
            for index, path in enumerate(selected, 1):
                row = predict_one(path, resnet, actual_version, yolo, yolo_device,
                                  rois, obstacles, config)
                writer.writerow(row)
                stream.flush()
                if index % 20 == 0 or index == len(selected):
                    print(f"processed={index}/{len(selected)}", flush=True)
    image_count, hour_count = aggregate_files()
    print(f"image_rows={image_count} hourly_rows={hour_count}", flush=True)


def run_camera88_obstacle_update() -> None:
    """Remeasure saved Camera 88 images with YOLO; keep saved ResNet and reviews."""
    obstacles = coverage.load_obstacle_masks()
    if "88" not in obstacles:
        raise ValueError("Draw and save Camera 88's obstacle polygon first")
    rois = coverage.load_rois()
    if "88" not in rois:
        raise ValueError("Camera 88 road ROI is missing")
    version = obstacle_version(obstacles["88"])
    rows, fields = read_image_rows()
    indexes = [i for i, row in enumerate(rows) if row["camera_id"] == "88"]
    if not indexes:
        raise ValueError("No Camera 88 rows exist in the pilot CSV")
    for index in indexes:
        old_version = rows[index].get("obstacle_mask_version", "")
        if old_version and old_version != version:
            raise ValueError("Camera 88 rows already use a different obstacle mask; archive them before changing the polygon")
    protected = [i for i in indexes if any(rows[i].get(field, "").strip() for field in REVIEW_FIELDS)]
    selected = [i for i in indexes if i not in protected and rows[i].get("obstacle_mask_version", "") != version]
    if not selected:
        image_count, hour_count = aggregate_files()
        print(f"new_yolo_measurements=0 protected_human_reviews={len(protected)} "
              f"image_rows={image_count} hourly_rows={hour_count}")
        return
    weights = coverage.DEFAULT_WEIGHTS
    if not weights.is_file():
        raise FileNotFoundError(weights)
    for index in selected:
        if rows[index]["yolo_model_name"] != weights.name:
            raise ValueError("Saved YOLO weight name differs from the current weights")
    from ultralytics import YOLO
    yolo = YOLO(weights)
    if yolo.task != "segment":
        raise ValueError("YOLO weights are not a segmentation model")
    yolo_device = "mps" if torch.backends.mps.is_available() else "cpu"
    prepared = []
    for position, index in enumerate(selected, 1):
        row = rows[index].copy()
        path = (ROOT / row["image_path"]).resolve()
        if coverage.camera_id_for(path) != "88" or not path.is_file():
            raise ValueError(f"Invalid Camera 88 image path: {path}")
        with Image.open(path) as source:
            pixels = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
        if np.all(pixels == 255):
            value, mode, quality = None, "", "blank_white_frame"
        else:
            value, mode, quality = yolo_measure(yolo, pixels, path, rois["88"],
                                                yolo_device, obstacles)
        row.update(yolo_road_coverage=f"{value:.4f}" if value is not None else "",
                   yolo_mode=mode, quality_flag=quality,
                   obstacle_mask_version=version)
        prepared.append((index, row))
        if position % 20 == 0 or position == len(selected):
            print(f"remeasured_camera88={position}/{len(selected)}", flush=True)
    for index, row in prepared:
        rows[index] = row
    updated, hourly = aggregate_rows(rows, load_config())
    archive = ROOT / "archive/camera88_before_obstacle_mask"
    archive.mkdir(parents=True, exist_ok=True)
    for source in (IMAGE_CSV, HOURLY_CSV):
        destination = archive / source.name
        if not destination.exists():
            shutil.copy2(source, destination)
    atomic_csv(IMAGE_CSV, fields, updated)
    atomic_csv(HOURLY_CSV, HOURLY_FIELDS, hourly)
    print(f"new_yolo_measurements={len(selected)} protected_human_reviews={len(protected)} "
          f"image_rows={len(updated)} hourly_rows={len(hourly)}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    predict = sub.add_parser("predict", help="Run both models on a small pilot or explicit images")
    source = predict.add_mutually_exclusive_group()
    source.add_argument("--image", type=Path, action="append", help="Specific source CCTV image")
    source.add_argument("--all-cameras", action="store_true", help="Full run, only when all ROIs exist")
    predict.add_argument("--sample", type=int, default=240,
                         help="Pilot images from complete day/night camera hours (default: 240)")
    predict.add_argument("--seed", type=int, default=20261109)
    sub.add_parser("aggregate", help="Reapply CSV reviews and rebuild hourly CSV without models")
    sub.add_parser("update-camera88-obstacle", help="Remeasure saved Camera 88 pilot rows with its obstacle mask")
    args = parser.parse_args()
    if args.command == "aggregate":
        images, hours = aggregate_files()
        print(f"image_rows={images} hourly_rows={hours}")
    elif args.command == "update-camera88-obstacle":
        run_camera88_obstacle_update()
    else:
        run_predict(args)


if __name__ == "__main__":
    main()
