"""Prepare and validate the manual review queue for the full CCTV run."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
SOURCES = ("traffic_image_level_full.csv", "hourly_traffic_full.csv", "excluded_images.csv")
REVIEWS = "human_reviews.csv"
FINGERPRINTS = ".human_review_sources.json"
ORIGINAL_FIELDS = (
    "image_id", "camera_id", "timestamp", "image_path", "yolo_road_coverage_percent",
    "yolo_class", "resnet18_class", "agreement_status",
)
REVIEW_FIELDS = ("human_label", "coverage_decision", "corrected_coverage_percent")
FIELDS = ORIGINAL_FIELDS + REVIEW_FIELDS
CLASSES = {"Low", "Medium", "High"}
DECISIONS = {"keep", "corrected", "exclude"}


def image_id(image_path: str) -> str:
    return "img_" + hashlib.sha256(image_path.encode("utf-8")).hexdigest()[:24]


def source_hashes() -> dict[str, str]:
    hashes = {}
    for name in SOURCES:
        with (RESULTS / name).open("rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def verify_sources(expected: dict[str, str]) -> None:
    current = source_hashes()
    changed = [name for name in SOURCES if current[name] != expected.get(name)]
    if changed:
        raise ValueError("Original export changed since review preparation: " + ", ".join(changed))


def review_rows() -> list[dict[str, str]]:
    required = {"camera_id", "timestamp", "image_path", "yolo_road_coverage_percent",
                "yolo_traffic_class", "resnet18_traffic_class", "agreement_status",
                "image_quality_status", "processing_status"}
    rows, paths, ids = [], set(), set()
    with (RESULTS / SOURCES[0]).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not required <= set(reader.fieldnames or []):
            raise ValueError("Image-level CSV is missing required prediction columns")
        for source in reader:
            path = source["image_path"]
            if not path or path in paths:
                raise ValueError(f"Missing or duplicate source image path: {path!r}")
            paths.add(path)
            if source["image_quality_status"] == "unusable":
                continue
            if (source["agreement_status"] not in {"disagree", "unavailable"}
                    and source["processing_status"] != "failed"):
                continue
            identifier = image_id(path)
            if identifier in ids:
                raise ValueError(f"Duplicate generated image ID: {identifier}")
            ids.add(identifier)
            rows.append(dict(
                image_id=identifier, camera_id=source["camera_id"], timestamp=source["timestamp"],
                image_path=path, yolo_road_coverage_percent=source["yolo_road_coverage_percent"],
                yolo_class=source["yolo_traffic_class"], resnet18_class=source["resnet18_traffic_class"],
                agreement_status=source["agreement_status"], human_label="", coverage_decision="",
                corrected_coverage_percent="",
            ))
    return sorted(rows, key=lambda row: (
        int(row["camera_id"]) if row["camera_id"].isdigit() else math.inf,
        row["camera_id"], not row["timestamp"], row["timestamp"], row["image_path"],
    ))


def create_once(destination: Path, write) -> None:
    """Publish a complete file without replacing a file another process created."""
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="",
                                         dir=destination.parent, delete=False)
    staging = Path(stream.name)
    try:
        with stream:
            write(stream)
        os.link(staging, destination)
    finally:
        staging.unlink(missing_ok=True)


def prepare() -> None:
    review_path, fingerprint_path = RESULTS / REVIEWS, RESULTS / FINGERPRINTS
    if review_path.exists():
        print(f"Preserved existing review CSV: {review_path}")
        return
    hashes = source_hashes()
    rows = review_rows()
    for row in rows:
        path = Path(row["image_path"])
        if (path.is_absolute() or path.parts[0] != "cctv_images" or ".." in path.parts
                or not (ROOT / path).is_file()):
            raise ValueError(f"Original review image does not resolve: {path}")
    verify_sources(hashes)
    if fingerprint_path.exists():
        verify_sources(json.loads(fingerprint_path.read_text(encoding="utf-8-sig")))
    else:
        create_once(fingerprint_path, lambda stream: json.dump(hashes, stream, indent=2))

    def write_reviews(stream):
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    create_once(review_path, write_reviews)
    print(f"Created {review_path} with {len(rows):,} images to review")


def percent(value: str) -> float | None:
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) and 0 <= number <= 100 else None


def validate_decision(row: dict[str, str], original: dict[str, str]) -> tuple[list[str], list[str]]:
    invalid, incomplete = [], []
    label, decision, corrected = (row[field].strip() for field in REVIEW_FIELDS)
    if label and label not in CLASSES:
        invalid.append("human_label must be Low, Medium, or High")
    elif not label and decision != "exclude":
        incomplete.append("human_label is blank")
    if not decision:
        incomplete.append("coverage_decision is blank")
    elif decision not in DECISIONS:
        invalid.append("coverage_decision must be keep, corrected, or exclude")
    elif decision == "keep" and percent(original["yolo_road_coverage_percent"]) is None:
        invalid.append("keep requires a valid original YOLO coverage percentage")
    elif decision == "corrected" and not corrected:
        incomplete.append("corrected_coverage_percent is required for corrected")
    if corrected and percent(corrected) is None:
        invalid.append("corrected_coverage_percent must be a number from 0 to 100")
    return invalid, incomplete


def validate(*, all_issues: bool = False) -> int:
    fingerprint_path = RESULTS / FINGERPRINTS
    if not fingerprint_path.is_file():
        raise ValueError(f"Missing original-export fingerprints: {fingerprint_path}")
    hashes = json.loads(fingerprint_path.read_text(encoding="utf-8-sig"))
    verify_sources(hashes)
    originals = {row["image_id"]: row for row in review_rows()}
    seen, issues = {}, []
    complete = 0
    with (RESULTS / REVIEWS).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if not set(FIELDS) <= set(headers) or len(headers) != len(set(headers)):
            raise ValueError("Review CSV has missing or duplicate headers")
        for line, row in enumerate(reader, 2):
            identifier = row.get("image_id") or "(blank image ID)"
            if identifier in seen:
                issues.append(("invalid", line, identifier, f"duplicate image ID, first on row {seen[identifier]}"))
                continue
            seen[identifier] = line
            original = originals.get(identifier)
            if original is None or None in row or any(row[field] is None for field in FIELDS):
                issues.append(("invalid", line, identifier, "unknown image ID or malformed CSV row"))
                continue
            changed = []
            for field in ORIGINAL_FIELDS:
                if row[field] == original[field]:
                    continue
                if field == "yolo_road_coverage_percent":
                    current_value, original_value = percent(row[field]), percent(original[field])
                    if (current_value is not None and original_value is not None
                            and math.isclose(current_value, original_value, rel_tol=1e-12, abs_tol=1e-12)):
                        continue  # Excel can round the last few digits on export.
                changed.append(field)
            invalid, incomplete = validate_decision(row, original)
            if changed:
                invalid.append("source columns were edited: " + ", ".join(changed))
            if invalid or incomplete:
                issues.append(("invalid" if invalid else "incomplete", line, identifier,
                               "; ".join(invalid + incomplete)))
            else:
                complete += 1
    for identifier in originals.keys() - seen.keys():
        issues.append(("missing", None, identifier, "required image has no review row"))
    verify_sources(hashes)
    counts = Counter(issue[0] for issue in issues)
    print(f"Required {len(originals):,} | Complete {complete:,} | Incomplete {counts['incomplete']:,} | "
          f"Invalid {counts['invalid']:,} | Missing {counts['missing']:,}")
    print("Original image-level, hourly, and exclusion CSVs match their saved fingerprints.")
    displayed = issues if all_issues else issues[:20]
    for kind, line, identifier, message in displayed:
        print(f"{kind}: CSV row {line if line is not None else 'missing'}, {identifier}: {message}")
    if len(displayed) < len(issues):
        print(f"Showing {len(displayed):,} of {len(issues):,} issues. Use --all-issues to list every issue.")
    return int(bool(issues))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "validate"))
    parser.add_argument("--all-issues", action="store_true", help="List every incomplete or invalid row")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare()
            return 0
        return validate(all_issues=args.all_issues)
    except (OSError, ValueError, csv.Error) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
