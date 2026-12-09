
from pathlib import Path
import sys
import random
import csv

import torch
from PIL import Image, ImageOps
from transformers import pipeline
from ultralytics import YOLO

# ------------------------------------
# 1. Set up project paths
# ------------------------------------

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.prompts import (
    MODEL_NAME,
    PROMPTS,
    PROMPT_TO_LABEL
)

RAW_DIR = ROOT / "cctv_images"
OUTPUT_DIR = ROOT / "output"
DETECTOR_WEIGHTS = ROOT / "yolo26n.pt"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
VEHICLE_CLASSES = [2, 3, 5, 7]  # COCO: car, motorcycle, bus, truck
MIN_VEHICLES_FOR_HIGH = 8

# ------------------------------------
# 2. Load CLIP
# ------------------------------------

device = torch.device("mps") if torch.backends.mps.is_available() else -1

print("Using device:", device)
print("Loading CLIP model...")

classifier = pipeline(
    task="zero-shot-image-classification",
    model=MODEL_NAME,
    device=device
)

print("CLIP model loaded!")
detector = YOLO(DETECTOR_WEIGHTS)

# ------------------------------------
# 3. Select sample images
# ------------------------------------

if not RAW_DIR.is_dir():
    raise FileNotFoundError(
        f"Camera folder not found: {RAW_DIR}"
    )

cameras = sorted(
    p for p in RAW_DIR.iterdir()
    if p.is_dir()
)

if not cameras:
    raise ValueError("No camera folders found.")

rng = random.Random(42)

selected_cameras = rng.sample(
    cameras,
    min(5, len(cameras))
)

sample_images = []

for camera in selected_cameras:

    images = sorted(
        p for p in camera.rglob("*")
        if p.suffix.lower() in IMAGE_EXTENSIONS
    )

    if not images:
        continue

    # Start, middle and end of the image sequence
    indices = sorted(set([
        0,
        len(images) // 2,
        len(images) - 1
    ]))

    for i in indices:
        sample_images.append(images[i])

print(f"Testing {len(sample_images)} images")

# ------------------------------------
# 4. Predict traffic density
# ------------------------------------

records = []

for image_path in sample_images:

    try:
        with Image.open(image_path) as im:
            image = ImageOps.exif_transpose(im).convert("RGB")

        results = classifier(
            image,
            candidate_labels=list(PROMPTS.values())
        )

        # Convert descriptions back to class names
        scores = {
            PROMPT_TO_LABEL[item["label"]]: item["score"]
            for item in results
        }

        clip_prediction = max(scores, key=scores.get)

        detections = detector.predict(
            source=image,
            classes=VEHICLE_CLASSES,
            conf=0.15,
            imgsz=640,
            verbose=False,
        )[0]
        vehicle_count = len(detections.boxes)

        # CLIP compares descriptions, but cannot reliably count vehicles.
        # Keep its original answer in the CSV so these adjustments are visible.
        if vehicle_count == 0:
            prediction = "low"
        elif clip_prediction == "high" and vehicle_count < MIN_VEHICLES_FOR_HIGH:
            prediction = "medium"
        else:
            prediction = clip_prediction

        camera_id = image_path.relative_to(
            RAW_DIR
        ).parts[0]

        record = {
            "camera_id": camera_id,
            "image_path": str(
                image_path.relative_to(ROOT)
            ),
            "prediction": prediction,
            "clip_prediction": clip_prediction,
            "vehicle_count": vehicle_count,
            "needs_review": clip_prediction != prediction or prediction == "high",
            "score_low": scores["low"],
            "score_medium": scores["medium"],
            "score_high": scores["high"]
        }

        records.append(record)

        print(
            f"{camera_id} | {image_path.name} "
            f"-> {prediction.upper()} "
            f"(CLIP: {clip_prediction}, vehicles: {vehicle_count})"
        )

    except Exception as e:
        print(f"Error processing {image_path}: {e}")

# ------------------------------------
# 5. Save results to CSV
# ------------------------------------

output_file = OUTPUT_DIR / "test_clip_yolo_resultsv2.csv"

if records:
    with open(
        output_file, "w",
        newline="", encoding="utf-8"
    ) as f:
        writer = csv.DictWriter(
            f, fieldnames=list(records[0].keys())
        )
        writer.writeheader()
        writer.writerows(records)

    print(f"\nSaved results to: {output_file}")
else:
    print("No images were successfully processed.")
