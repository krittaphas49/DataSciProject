"""Run with python3 preprocessing/check_completed_adaptive.py (Python standard library only)."""
import csv
import math
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import Request, urlopen


# Set the file paths and search radius here.
ROOT = Path(__file__).resolve().parents[1]
INPUT_CSV = ROOT / "data" / "cctv_info.csv"
RADIUS_M = 500
OUTPUT_CSV = ROOT / "output" / f"cctv_100_completed_adaptive_{RADIUS_M}m.csv"
KML_URL = ("https://www.google.com/maps/d/kml?"
           "mid=1RoNSrgsWmV1hiipkHc8VIjCdNaSE2Ww&forcekml=1")
LOCAL_KML = None  # Set to Path("map.kml") to use a saved map.


def completed_points():
    if LOCAL_KML is None:
        request = Request(KML_URL, headers={"User-Agent": "BangkokCameraStudy/1.0"})
        with urlopen(request, timeout=60) as response:
            root = ET.parse(response).getroot()
    else:
        root = ET.parse(LOCAL_KML).getroot()

    layers = []
    for folder in root.findall(".//{*}Folder"):
        name = " ".join(folder.findtext("{*}name", "").split())
        # Match the Thai layer title used by the map publisher.
        match = re.fullmatch(r"ทางแยกที่ดำเนินการแล้ว\s*(\d+)\s*ทางแยก", name)
        if match:
            layers.append((folder, int(match.group(1))))
    if len(layers) != 1:
        raise ValueError("Expected one layer for completed intersections. Check the layer names in the source map.")

    folder, expected_count = layers[0]
    points = []
    for mark in folder.findall("{*}Placemark"):
        coords = mark.findtext("{*}Point/{*}coordinates", "").strip().split(",")
        lon, lat = float(coords[0]), float(coords[1])  # KML lists longitude before latitude.
        validate(lat, lon)
        points.append((lat, lon))
    if not points or len(points) != expected_count:
        raise ValueError("The layer is empty or its point count differs from the number in its title. Check the source map.")
    return points


def validate(lat, lon):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitude or longitude is outside its valid range.")


def distance_m(lat1, lon1, lat2, lon2):
    a, b = math.radians(lat1), math.radians(lat2)
    h = (math.sin((b - a) / 2) ** 2
         + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6_371_008.8 * math.asin(math.sqrt(min(1.0, h)))


def main():
    if not math.isfinite(RADIUS_M) or RADIUS_M <= 0:
        raise ValueError("The search radius must be a finite number greater than zero.")
    if INPUT_CSV.resolve() == OUTPUT_CSV.resolve():
        raise ValueError("Choose different paths for the input and output CSV files.")
    with INPUT_CSV.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        if not {"latitude", "longitude"} <= set(fields):
            raise ValueError("The input CSV must include latitude and longitude columns.")
        rows = list(reader)
    if not rows:
        raise ValueError("The camera CSV contains no data rows.")

    column = f"near_adaptive_signal_{RADIUS_M:g}m"
    if column in fields:
        raise ValueError(f"The input CSV already contains {column}. Use the original camera CSV.")
    points = completed_points()
    for line, row in enumerate(rows, start=2):
        try:
            lat, lon = float(row["latitude"]), float(row["longitude"])
            validate(lat, lon)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Invalid camera coordinates in CSV row {line}.") from exc
        nearby = any(distance_m(lat, lon, y, x) <= RADIUS_M for y, x in points)
        row[column] = "yes" if nearby else "no"

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT_CSV.parent) as tmp:
        draft = Path(tmp) / "result.csv"
        with draft.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields + [column])
            writer.writeheader()
            writer.writerows(rows)
        draft.replace(OUTPUT_CSV)
    yes = sum(row[column] == "yes" for row in rows)
    print(f"Checked {len(rows)} cameras against {len(points)} mapped intersections. Within {RADIUS_M:g} m: {yes} yes, {len(rows) - yes} no.")
    print(OUTPUT_CSV)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ET.ParseError, ValueError, csv.Error, IndexError) as error:
        sys.exit(f"Could not create the CSV: {error}")
