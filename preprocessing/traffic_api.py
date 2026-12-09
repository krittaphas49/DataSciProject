"""Bangkok camera proximity study. Run: python3 preprocessing/traffic_api.py"""
import csv
import json
import math
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
INPUT_CSV = DATA / "cctv_info.csv"
RADIUS_M = 500
USE_SAVED_RESPONSES = True  # True: use the included OSM and BMA snapshot
OUTPUT_CSV = ROOT / "output" / f"cctv_{RADIUS_M}m.csv"
OVERPASS = "https://overpass-api.de/api/interpreter"
CATALOG = "https://data.bangkok.go.th/api/3/action/package_show?id=traffic"
QUERY = ('[out:json][timeout:45][bbox:13.45,100.2,14.05,101.0];'
         '(node[highway=traffic_signals];node[crossing=traffic_signals];'
         'node["crossing:signals"=yes];);out body;')
UA = "BangkokTrafficStudy/1.0"


def fetch(url):
    if shutil.which("curl"):
        return subprocess.run(
            ["curl", "--fail", "--silent", "--show-error", "--location", "--connect-timeout",
             "10", "--max-time", "75", "--user-agent", UA, url],
            check=True, stdout=subprocess.PIPE,
        ).stdout
    headers = {"User-Agent": UA}
    with urlopen(Request(url, headers=headers), timeout=90) as response:
        return response.read()


def collect():
    osm = fetch(OVERPASS + "?data=" + quote(QUERY, safe="()"))
    catalog = json.loads(fetch(CATALOG))
    resources = [r for r in catalog["result"]["resources"]
                 if r["id"] == "8f0c5a42-b86e-4a39-8d23-cc2ef9359c69"
                 and r["format"].upper() == "XLSX"]
    if not catalog.get("success") or len(resources) != 1:
        raise ValueError("BMA traffic resource changed. Check the catalog.")
    url = resources[0]["url"]
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname != "data.bangkok.go.th":
        raise ValueError("Unexpected BMA resource URL")
    return osm, BytesIO(fetch(url))


def read_points():
    if USE_SAVED_RESPONSES:
        osm_data, workbook = (DATA / "overpass.json").read_bytes(), DATA / "bma.xlsx"
    else:
        osm_data, workbook = collect()
    osm = json.loads(osm_data)
    if osm.get("remark") or not osm.get("elements"):
        raise ValueError("Overpass returned an incomplete or empty result")
    osm_points = [(float(n["lat"]), float(n["lon"])) for n in osm["elements"]]
    book = load_workbook(workbook, read_only=True, data_only=True)
    sites = []
    try:
        records = iter(book.active.values)
        columns = next(records)
        required = {"asset_id_status_traffic_light", "lat", "long"}
        if not required.issubset(columns):
            raise ValueError("BMA spreadsheet schema changed")
        for values in records:
            item = dict(zip(columns, values))
            if item["asset_id_status_traffic_light"] == "ปกติ":
                lat, lon = float(item["lat"]), float(item["long"])
                if not (13 < lat < 15 and 99 < lon < 102):
                    raise ValueError("Invalid Bangkok signal coordinates")
                sites.append((lat, lon))
    finally:
        book.close()
    if not sites:
        raise ValueError("No BMA signals with normal status")
    return osm_points, sites


def distance(lat, lon, site):
    a, b = math.radians(lat), math.radians(site[0])
    h = math.sin((b - a) / 2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(site[1]-lon)/2)**2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1, h)))


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def match_cameras(points):
    field = f"near_traffic_signal_{RADIUS_M}m"
    with INPUT_CSV.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = reader.fieldnames or []
        if field in columns or not {"camera_id", "latitude", "longitude"}.issubset(columns):
            raise ValueError("Use the original camera CSV")
        cameras = list(reader)
    if not cameras:
        raise ValueError("Empty camera CSV")
    margin_lat = math.degrees(RADIUS_M / 6371008.8)
    margin_lon = margin_lat / math.cos(math.radians(14.06))
    for camera in cameras:
        lat, lon = float(camera["latitude"]), float(camera["longitude"])
        # The full search circle must fit within the Overpass query rectangle.
        if not (13.45+margin_lat < lat < 14.05-margin_lat and 100.2+margin_lon < lon < 101-margin_lon):
            raise ValueError(f"Camera outside study coverage: {camera['camera_id']}")
        nearby = any(distance(lat, lon, point) <= RADIUS_M for point in points)
        camera[field] = "yes" if nearby else "no"

    OUTPUT_CSV.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT_CSV.parent) as tmp:
        draft = Path(tmp) / "result.csv"
        write_csv(draft, columns + [field], cameras)
        draft.replace(OUTPUT_CSV)
    print(OUTPUT_CSV)


def main():
    osm, sites = read_points()
    match_cameras(osm + sites)


if __name__ == "__main__":
    main()
