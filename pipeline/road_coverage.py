"""Experimental vehicle-mask coverage for Bangkok CCTV images.

This script never scans the full dataset unless --all-cameras is given explicitly.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps


ROOT = Path(__file__).resolve().parents[1]
IMAGE_ROOT = ROOT / "cctv_images"
NIGHT_ROOT = ROOT / "night_pics"
ROI_FILE = ROOT / "config" / "road_rois.json"
OBSTACLE_FILE = ROOT / "config" / "obstacle_masks.json"
RESULTS_DIR = ROOT / "results" / "improved"
NIGHT_RESULTS_DIR = ROOT / "results" / "night_predictions"
DEFAULT_WEIGHTS = ROOT / ("yolo26s-seg.pt" if (ROOT / "yolo26s-seg.pt").is_file() else "yolo26n-seg.pt")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
VEHICLE_CLASS_IDS = [2, 3, 5, 7]  # COCO: car, motorcycle, bus, truck
CSV_FIELDS = [
    "camera_id", "image_path", "timestamp", "road_pixels",
    "vehicle_covered_pixels", "road_coverage_percent",
    "vehicle_detection_count", "model_name",
]
NIGHT_CSV_FIELDS = CSV_FIELDS + ["mode", "quality_flag", "road_median_luminance", "glare_pixel_fraction"]


def camera_id_for(image_path: Path) -> str:
    image_path = image_path.resolve()
    if image_path.parent == NIGHT_ROOT.resolve() and image_path.suffix.lower() in IMAGE_EXTENSIONS:
        match = re.match(r"^(\d+)_", image_path.name)
        if match:
            return match.group(1)
    try:
        relative = image_path.relative_to(IMAGE_ROOT.resolve())
    except ValueError as error:
        raise ValueError(f"Expected a CCTV or night_pics image: {image_path}") from error
    if len(relative.parts) != 2 or relative.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"Expected cctv_images/<camera_id>/<image>: {image_path}")
    return relative.parts[0]


def is_night_pic(image_path: Path) -> bool:
    return image_path.resolve().parent == NIGHT_ROOT.resolve()


def enhance_night_image(image: np.ndarray, clip_limit: float = 1.8,
                        tile_size: int = 8, strength: float = 0.6,
                        highlight_start: int = 190) -> np.ndarray:
    """Moderate LAB-luminance CLAHE, protecting already bright headlights."""
    if not (0 <= strength <= 1) or clip_limit <= 0 or tile_size < 1:
        raise ValueError("Invalid CLAHE settings")
    lab = cv2.cvtColor(image, cv2.COLOR_RGB2LAB)
    original_l = lab[:, :, 0].copy()
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tile_size, tile_size))
    enhanced_l = clahe.apply(original_l)
    highlight_weight = np.clip((255 - original_l.astype(np.float32)) /
                               max(1, 255 - highlight_start), 0, 1)
    blend = np.where(original_l < highlight_start, 1.0, highlight_weight)
    lab[:, :, 0] = np.clip(original_l + strength * blend *
                           (enhanced_l.astype(np.float32) - original_l), 0, 255).astype(np.uint8)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def image_quality(image: np.ndarray, road: np.ndarray,
                  dark_threshold: int = 55, glare_threshold: float = 0.03) -> tuple[str, int, float]:
    luminance = cv2.cvtColor(image, cv2.COLOR_RGB2LAB)[:, :, 0][road]
    median = int(np.median(luminance))
    glare_fraction = float(np.mean(luminance >= 235))
    flags = []
    if median < dark_threshold:
        flags.append("possible_darkness")
    if glare_fraction >= glare_threshold:
        flags.append("possible_glare")
    return ";".join(flags) if flags else "ok", median, glare_fraction


def choose_mode(image: np.ndarray, road: np.ndarray, image_path: Path,
                requested: str, dark_luma: int, evening_luma: int,
                evening_hour: int) -> str:
    if is_night_pic(image_path):
        return "night"
    if requested != "auto":
        return requested
    _, median, _ = image_quality(image, road)
    timestamp = timestamp_from_name(image_path)
    hour = datetime.fromisoformat(timestamp).hour if timestamp else None
    return "night" if median < dark_luma or (hour is not None and hour >= evening_hour and median < evening_luma) else "day"


def load_rois(path: Path = ROI_FILE) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"ROI file must contain a JSON object: {path}")
    return data


def load_obstacle_masks(path: Path = OBSTACLE_FILE) -> dict:
    """Load camera-specific polygons that physically obscure the visible road."""
    return load_rois(path)


def save_camera_roi(camera_id: str, polygons: list, width: int, height: int,
                    path: Path = ROI_FILE) -> None:
    if width < 2 or height < 2 or not polygons:
        raise ValueError("ROI needs an image and at least one polygon")
    normalized = []
    for polygon in polygons:
        if len(polygon) < 3:
            raise ValueError("Each road polygon needs at least three points")
        points = []
        for x, y in polygon:
            if not (0 <= x < width and 0 <= y < height):
                raise ValueError("ROI point is outside the image")
            points.append([round(x / (width - 1), 8), round(y / (height - 1), 8)])
        normalized.append(points)
    data = load_rois(path)
    previous = data.get(camera_id, {})
    data[camera_id] = {
        "reference_width": width,
        "reference_height": height,
        "polygons": normalized,
        **({"distant_crops": previous["distant_crops"]} if "distant_crops" in previous else {}),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def roi_mask(entry: dict, width: int, height: int) -> np.ndarray:
    reference_ratio = entry["reference_width"] / entry["reference_height"]
    if abs(width / height - reference_ratio) / reference_ratio > 0.02:
        raise ValueError("Image aspect ratio differs from the saved camera ROI")
    mask = np.zeros((height, width), dtype=np.uint8)
    for polygon in entry["polygons"]:
        if len(polygon) < 3:
            raise ValueError("Each road polygon needs at least three points")
        points = np.array([
            [round(float(x) * (width - 1)), round(float(y) * (height - 1))]
            for x, y in polygon
        ], dtype=np.int32)
        if np.any(points < 0) or np.any(points[:, 0] >= width) or np.any(points[:, 1] >= height):
            raise ValueError("ROI coordinates must be between 0 and 1")
        cv2.fillPoly(mask, [points], 1)
    if not mask.any():
        raise ValueError("Road ROI contains no pixels")
    return mask.astype(bool)


def observable_road_mask(entry: dict, width: int, height: int,
                         camera_id: str, obstacles: dict) -> np.ndarray:
    """Remove physical occlusions from the road denominator and covered pixels."""
    road = roi_mask(entry, width, height)
    if camera_id not in obstacles:
        return road
    obstacle = roi_mask(obstacles[camera_id], width, height)
    visible = road & ~obstacle
    if not visible.any():
        raise ValueError(f"Camera {camera_id} obstacle mask removes the entire road ROI")
    return visible


def calculate_coverage(road: np.ndarray, vehicle_masks: list[np.ndarray]) -> tuple[int, int, float, int, np.ndarray]:
    """Union vehicle masks before measuring their intersection with the road."""
    if road.ndim != 2 or road.dtype != np.bool_:
        raise ValueError("road must be a 2D boolean mask")
    road_pixels = int(road.sum())
    if road_pixels == 0:
        raise ValueError("Road ROI contains no pixels")
    combined = np.zeros_like(road)
    detection_count = 0
    for mask in vehicle_masks:
        if mask.shape != road.shape:
            raise ValueError("Vehicle and road masks must have identical dimensions")
        within_road = mask.astype(bool) & road
        if within_road.any():
            combined |= within_road
            detection_count += 1
    covered_pixels = int(combined.sum())
    return road_pixels, covered_pixels, 100 * covered_pixels / road_pixels, detection_count, combined


def crop_boxes(entry: dict, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Convert camera-specific normalized crop rectangles to original pixels."""
    boxes = []
    for crop in entry.get("distant_crops", []):
        if len(crop) != 4 or any(not 0 <= float(v) <= 1 for v in crop):
            raise ValueError("Each distant crop needs four normalized coordinates")
        x1, y1, x2, y2 = crop
        box = (round(x1 * width), round(y1 * height), round(x2 * width), round(y2 * height))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("Distant crop must have positive width and height")
        boxes.append(box)
    return boxes


def map_crop_mask(mask: np.ndarray, box: tuple[int, int, int, int],
                  image_shape: tuple[int, int]) -> np.ndarray:
    x1, y1, x2, y2 = box
    if mask.shape != (y2 - y1, x2 - x1):
        raise ValueError("Crop mask must exactly match crop dimensions")
    mapped = np.zeros(image_shape, dtype=bool)
    mapped[y1:y2, x1:x2] = mask.astype(bool)
    return mapped


def dedupe_masks(masks: list[np.ndarray], overlap_threshold: float = 0.5) -> list[np.ndarray]:
    """Merge duplicate full-frame/crop instances without merging nearby cars."""
    unique: list[np.ndarray] = []
    for mask in masks:
        match = None
        for index, earlier in enumerate(unique):
            intersection = np.count_nonzero(mask & earlier)
            if intersection and intersection / np.count_nonzero(mask | earlier) >= overlap_threshold:
                match = index
                break
        if match is None:
            unique.append(mask.copy())
        else:
            unique[match] |= mask
    return unique


def screen_night_masks(masks: list[np.ndarray], road: np.ndarray,
                       max_fraction: float = 0.5) -> tuple[list[np.ndarray], np.ndarray]:
    """Flag implausibly large single masks; keep them visible but out of coverage."""
    accepted = []
    rejected = np.zeros_like(road)
    for mask in masks:
        if np.count_nonzero(mask & road) / np.count_nonzero(road) > max_fraction:
            rejected |= mask & road
        else:
            accepted.append(mask)
    return accepted, rejected


def infer_vehicle_masks(model, image: np.ndarray, entry: dict, device: str,
                        imgsz: int, conf: float, crop_conf: float) -> list[np.ndarray]:
    """Run the existing full-image plus camera-crop segmentation path."""
    height, width = image.shape[:2]
    prediction = model.predict(
        source=image, classes=VEHICLE_CLASS_IDS, conf=conf,
        imgsz=imgsz, retina_masks=True, device=device, verbose=False,
    )[0]
    masks = [] if prediction.masks is None else [mask.cpu().numpy() > 0.5 for mask in prediction.masks.data]
    for box in crop_boxes(entry, width, height):
        x1, y1, x2, y2 = box
        crop = image[y1:y2, x1:x2]
        crop_result = model.predict(
            source=crop, classes=VEHICLE_CLASS_IDS, conf=crop_conf,
            imgsz=imgsz, retina_masks=True, device=device, verbose=False,
        )[0]
        if crop_result.masks is not None:
            masks.extend(map_crop_mask(mask.cpu().numpy() > 0.5, box, (height, width))
                         for mask in crop_result.masks.data)
    return masks


def timestamp_from_name(path: Path) -> str:
    match = re.search(r"(?:^|_)(20\d{6})_(\d{6})(?:\D|$)", path.stem)
    if not match:
        return ""
    try:
        return datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S").isoformat()
    except ValueError:
        return ""


def annotated_image(image: np.ndarray, road: np.ndarray, vehicles: np.ndarray,
                    coverage: float | None, count: int, quality_flag: str = "",
                    rejected: np.ndarray | None = None) -> np.ndarray:
    """One enlarged CCTV image with translucent ROI and vehicle masks."""
    original = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    overlay = original.copy()
    overlay[road] = (0.8 * overlay[road] + 0.2 * np.array([255, 180, 0])).astype(np.uint8)
    overlay[vehicles] = (0.3 * original[vehicles] + 0.7 * np.array([0, 255, 50])).astype(np.uint8)
    if rejected is not None:
        overlay[rejected] = (0.4 * original[rejected] + 0.6 * np.array([0, 100, 255])).astype(np.uint8)
    contours, _ = cv2.findContours(road.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(overlay, contours, -1, (255, 220, 0), 1)
    h, w = original.shape[:2]
    header = np.full((54 if quality_flag else 36, w, 3), (30, 30, 30), dtype=np.uint8)
    coverage_text = f"{coverage:.2f}%" if coverage is not None else "N/A"
    cv2.putText(header, f"Road coverage: {coverage_text} | vehicles: {count}",
                (8, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 1)
    if quality_flag:
        short_flags = {
            "possible_darkness": "dark",
            "possible_glare": "glare",
            "oversized_mask_review": "mask too large",
            "no_detections_review": "no detections",
        }
        quality_text = ("Quality: OK" if quality_flag == "ok" else
                        "Review: " + ", ".join(short_flags.get(flag, flag) for flag in quality_flag.split(";")))
        cv2.putText(header, quality_text, (8, 46),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.37, (180, 220, 255), 1)
    panel = np.vstack([header, overlay])
    return cv2.resize(panel, (2 * panel.shape[1], 2 * panel.shape[0]), interpolation=cv2.INTER_NEAREST)


def select_images(args: argparse.Namespace) -> list[Path]:
    if args.image:
        return [p.resolve() for p in args.image]
    if args.all_cameras:
        return sorted(p for p in IMAGE_ROOT.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
    if not args.camera:
        raise ValueError("Give --image, or --camera with --sample/--all")
    camera_dir = IMAGE_ROOT / args.camera
    if not camera_dir.is_dir():
        raise FileNotFoundError(f"Camera folder not found: {camera_dir}")
    images = sorted(p for p in camera_dir.iterdir() if p.suffix.lower() in IMAGE_EXTENSIONS)
    if not images:
        raise ValueError(f"No images found in {camera_dir}")
    if args.all:
        return images
    count = min(args.sample, len(images))
    indices = np.linspace(0, len(images) - 1, count, dtype=int)
    return [images[i] for i in indices]


def save_rows(rows: list[dict], csv_path: Path, fieldnames: list[str] = CSV_FIELDS) -> None:
    existing = {}
    if csv_path.exists():
        with csv_path.open(newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                existing[row["image_path"]] = row
    for row in rows:
        existing[row["image_path"]] = row
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(existing[key] for key in sorted(existing))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, action="append", help="One CCTV image; repeat for several")
    parser.add_argument("--camera", help="Camera folder name under cctv_images")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sample", type=int, help="Evenly spaced images from one camera")
    mode.add_argument("--all", action="store_true", help="Process every image for the selected camera")
    mode.add_argument("--all-cameras", action="store_true", help="Explicitly process the entire CCTV dataset")
    parser.add_argument("--model", type=Path, default=DEFAULT_WEIGHTS, help="Local COCO YOLO segmentation weights")
    parser.add_argument("--roi-file", type=Path, default=ROI_FILE)
    parser.add_argument("--results-dir", type=Path, help="Output folder (defaults to separate day/night folders)")
    parser.add_argument("--mode", choices=("day", "night", "auto"), default="day")
    parser.add_argument("--imgsz", type=int, default=960, help="YOLO input size for small distant vehicles")
    parser.add_argument("--conf", type=float, default=0.15)
    parser.add_argument("--crop-conf", type=float, default=0.20, help="Confidence for magnified distant-road crops")
    parser.add_argument("--night-conf", type=float, default=0.20)
    parser.add_argument("--night-crop-conf", type=float, default=0.25)
    parser.add_argument("--enhanced-conf", type=float, default=0.28)
    parser.add_argument("--enhanced-crop-conf", type=float, default=0.30)
    parser.add_argument("--clahe-clip", type=float, default=1.8)
    parser.add_argument("--clahe-tile", type=int, default=8)
    parser.add_argument("--clahe-strength", type=float, default=0.6)
    parser.add_argument("--max-night-mask-fraction", type=float, default=0.5)
    parser.add_argument("--auto-dark-luma", type=int, default=85)
    parser.add_argument("--auto-evening-luma", type=int, default=150)
    parser.add_argument("--auto-evening-hour", type=int, default=18)
    args = parser.parse_args()
    if args.sample is not None and args.sample < 1:
        parser.error("--sample must be at least 1")
    if not args.image and not args.all and not args.all_cameras and args.sample is None:
        parser.error("Give --image, --camera with --sample N, --camera with --all, or --all-cameras")
    if args.all and not args.camera:
        parser.error("--all requires --camera; the entire dataset is never processed implicitly")
    if args.image and (args.camera or args.sample is not None or args.all or args.all_cameras):
        parser.error("Use --image by itself, or select a camera/dataset mode")
    if args.all_cameras and args.mode == "auto":
        parser.error("Auto mode has not been validated for the full CCTV dataset")
    images = select_images(args)
    rois = load_rois(args.roi_file)
    obstacles = load_obstacle_masks()
    for image_path in images:
        camera_id = camera_id_for(image_path)
        if camera_id not in rois:
            raise ValueError(f"No road ROI for camera {camera_id}; run preprocessing/select_road_roi.py first")
    weights = args.model.resolve()
    if not weights.is_file():
        raise FileNotFoundError(f"Local segmentation weights missing: {weights}. Place yolo26n-seg.pt here or pass --model PATH.")

    import torch
    from ultralytics import YOLO

    model = YOLO(weights)  # Load once, before the image loop.
    if model.task != "segment":
        raise ValueError(f"Weights are for {model.task}, not instance segmentation: {weights}")
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    includes_night_pics = any(is_night_pic(path) for path in images)
    results_dir = args.results_dir or (
        ROOT / "results" / "auto_predictions" if args.mode == "auto" else
        NIGHT_RESULTS_DIR if args.mode == "night" or includes_night_pics else RESULTS_DIR
    )
    results_dir.mkdir(parents=True, exist_ok=True)
    include_quality_columns = args.mode != "day" or includes_night_pics
    rows = []
    for image_path in images:
        with Image.open(image_path) as source:
            image = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
        height, width = image.shape[:2]
        camera_id = camera_id_for(image_path)
        entry = rois[camera_id]
        original_road = roi_mask(entry, width, height)
        road = observable_road_mask(entry, width, height, camera_id, obstacles)
        # Keep the existing mode and detection screening so only the coverage
        # geometry changes for cameras with a physical obstacle mask.
        mode_for_image = choose_mode(image, original_road, image_path, args.mode,
                                     args.auto_dark_luma, args.auto_evening_luma,
                                     args.auto_evening_hour)
        quality_flag = ""
        median_luma = ""
        glare_fraction = ""
        if mode_for_image == "night":
            quality_flag, median_luma, glare_fraction = image_quality(image, original_road)
            enhanced = enhance_night_image(image, args.clahe_clip,
                                           args.clahe_tile, args.clahe_strength)
            masks = infer_vehicle_masks(model, image, entry, device, args.imgsz,
                                        args.night_conf, args.night_crop_conf)
            masks.extend(infer_vehicle_masks(model, enhanced, entry, device, args.imgsz,
                                             args.enhanced_conf, args.enhanced_crop_conf))
        else:
            masks = infer_vehicle_masks(model, image, entry, device, args.imgsz,
                                        args.conf, args.crop_conf)
        masks = dedupe_masks(masks)
        rejected = None
        if mode_for_image == "night":
            masks, rejected = screen_night_masks(masks, original_road, args.max_night_mask_fraction)
            if rejected.any():
                quality_flag = (quality_flag + ";" if quality_flag != "ok" else "") + "oversized_mask_review"
        road_pixels, covered_pixels, coverage, count, combined = calculate_coverage(road, masks)
        if mode_for_image == "night" and count == 0:
            quality_flag = (quality_flag + ";" if quality_flag != "ok" else "") + "no_detections_review"
            coverage = None
        relative = image_path.relative_to(ROOT)
        annotated_path = results_dir / "annotated" / camera_id / f"{image_path.stem}_coverage.png"
        annotated_path.parent.mkdir(parents=True, exist_ok=True)
        panel = annotated_image(image, road, combined, coverage, count, quality_flag, rejected)
        Image.fromarray(cv2.cvtColor(panel, cv2.COLOR_BGR2RGB)).save(annotated_path)
        row = {
            "camera_id": camera_id,
            "image_path": relative.as_posix(),
            "timestamp": timestamp_from_name(image_path),
            "road_pixels": road_pixels,
            "vehicle_covered_pixels": covered_pixels,
            "road_coverage_percent": f"{coverage:.2f}" if coverage is not None else "",
            "vehicle_detection_count": count,
            "model_name": weights.name,
        }
        if include_quality_columns:
            row.update(mode=mode_for_image, quality_flag=quality_flag,
                       road_median_luminance=median_luma,
                       glare_pixel_fraction=f"{glare_fraction:.4f}" if glare_fraction != "" else "")
        rows.append(row)
        coverage_text = f"{coverage:.2f}%" if coverage is not None else "N/A (review)"
        print(f"{camera_id} {image_path.name}: {mode_for_image} Visual Road Coverage {coverage_text} ({count} vehicles) -> {annotated_path}")
    csv_path = results_dir / "road_coverage_predictions.csv"
    save_rows(rows, csv_path, NIGHT_CSV_FIELDS if include_quality_columns else CSV_FIELDS)
    print(f"Saved {len(rows)} predictions to {csv_path}")


if __name__ == "__main__":
    main()
