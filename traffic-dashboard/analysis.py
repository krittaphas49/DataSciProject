"""Compute the traffic indicators from the study CSV files."""
import csv
import io
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median, quantiles

ROOT = Path(__file__).resolve().parent.parent
BANGKOK = timezone(timedelta(hours=7))
NON = "Non-adaptive"
ADAPT = "Near adaptive"
GROUPS = (NON, ADAPT)
OUTSIDE = "Outside signal areas"
GROUP_LABELS = {"adaptive_candidate": ADAPT, "other_signal_candidate": NON, "neither": OUTSIDE}
SITE_NAMES = {
    "เซนต์หลุย (สะพาน 3) ,ซอยจันทร์ 18/7": "Saint Louis (Saphan 3), Chan Soi 18/7",
    "แยกจุฬา 12": "Chula 12", "แยกนรารมณ์": "Naralom", "แยกประตูน้ำ": "Pratu Nam",
    "แยกพระราม 9": "Rama IX", "แยกมเหสักข์": "Mahesak", "แยกรามคำแหง": "Ramkhamhaeng",
    "แยกวิทยุ - เพชร": "Witthayu – Phetchaburi", "แยกสาทรคอนแวนต์": "Sathon – Convent",
    "แยกสามย่าน": "Sam Yan", "แยกสามเหลี่ยมดินแดง": "Din Daeng Triangle",
    "แยกหลังสวน": "Lang Suan", "แยกอังรีดูนังต์": "Henri Dunant", "แยกอโศก - เพชร": "Asok – Phetchaburi",
}


def read_rows(filename):
    with (ROOT / "data" / filename).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def load_study():
    districts = {(r["camera_id"],float(r["latitude"]),float(r["longitude"])):r["district"]
                 for r in read_rows("camera_districts.csv")}
    inventory = {}
    invalid = {}
    for row in read_rows("cameras_matched.csv"):
        cam = row["camera_id"].strip()
        if cam in inventory or cam in invalid:
            raise ValueError(f"Duplicate camera ID {cam} in camera inventory")
        valid = row["camera_angle_valid"].strip().lower()
        if valid == "false":
            invalid[cam] = row["camera_invalid_reason"].strip()
            continue
        if valid != "true":
            raise ValueError(f"Unknown camera validity for {cam}")
        group = GROUP_LABELS[row["camera_group"].strip()]
        label = row["matched_intersection_name"].strip()
        site = SITE_NAMES.get(label, label) if label else None
        location = row["location_en"].strip().removeprefix("17/5000 ")
        if not location or location == "connect BMAcctv":
            location = site or f"Camera #{cam}"
        district = districts.get((cam,float(row["latitude"]),float(row["longitude"])), "Unassigned")
        inventory[cam] = dict(district=district, id=cam, name=location, group=group, site=site, signal_area=group!=OUTSIDE,
                              lat=float(row["latitude"]), lon=float(row["longitude"]))
    observations, source_ids, missing = [], set(), 0
    classified = {}
    for row in read_rows("hourly_traffic_final.csv"):
        cam = row["camera_id"].strip()
        source_ids.add(cam)
        if cam not in inventory:
            continue
        stamp = datetime.fromisoformat(row["hour_start"]).astimezone(BANGKOK)
        traffic_class = row["hourly_traffic_class"].strip()
        if traffic_class not in ("Low", "Medium", "High"):
            missing += 1
            continue
        classified[cam, stamp] = traffic_class
        # Averaging this indicator gives the percentage of classified hours at Medium or High.
        observations.append((cam, stamp, 100.0 if traffic_class in ("Medium", "High") else 0.0))
    return inventory, invalid, observations, source_ids, missing, classified


INVENTORY, INVALID_CAMERAS, ALL_ROWS, TRAFFIC_IDS, MISSING_CLASS, TRAFFIC_CLASSES = load_study()
CAMERAS = {c:(m["site"],m["group"]) for c,m in INVENTORY.items() if m["site"]}
ROWS = [row for row in ALL_ROWS if INVENTORY[row[0]]["signal_area"]]
SIGNAL_TRAFFIC = {(c,t):v for c,t,v in ROWS}
STUDY_START = min(t for _, t, _ in ALL_ROWS)
STUDY_END = max(t for _, t, _ in ALL_ROWS) + timedelta(hours=1)


RUSH_HOURS = frozenset((*range(7, 10), *range(16, 20)))
DAY_PRESETS = ("All days", "Weekdays", "Weekends")


def selected_day(stamp, day):
    """Match a Bangkok-local observation to a day preset or an ISO calendar date."""
    if day == "All days":
        return True
    if day == "Weekdays":
        return stamp.weekday() < 5
    if day == "Weekends":
        return stamp.weekday() >= 5
    return stamp.date().isoformat() == day


def summarize(day, camera_ids=None):
    periods = defaultdict(lambda: [[], []])
    hours = defaultdict(list)
    for cam, time, value in ROWS:
        if (camera_ids is not None and cam not in camera_ids) or not selected_day(time, day):
            continue
        peak = time.hour in RUSH_HOURS
        periods[cam][int(peak)].append(value)
        hours[cam, time.hour].append(value)

    units = {}
    for cam, (off, peak) in periods.items():
        info = INVENTORY[cam]
        group = info["group"]
        # Use a camera as the unit when the source supplies no intersection assignment.
        unit_id = info["site"] if info["site"] else cam
        name = info["site"] or f"{info['name']} · #{cam}"
        site = units.setdefault((group,unit_id), dict(name=name,group=group,ids=[],count=0,base=[],rush=[]))
        site["count"] += len(off) + len(peak)
        site["ids"].append(cam)
        if off and peak:
            site["base"].append(mean(off))
            site["rush"].append(mean(peak))
    for site in units.values():
        off, peak = site.pop("base"), site.pop("rush")
        site["off"] = mean(off) if off else None
        site["peak"] = mean(peak) if peak else None
        site["ratio"] = site["peak"] / site["off"] if site["off"] else None

    by_group = defaultdict(list)
    for (cam, hour), values in hours.items():
        by_group[INVENTORY[cam]["group"],hour].append(mean(values))
    result = {}
    for group in GROUPS:
        cohort = [s for s in units.values() if s["group"] == group]
        ranked = sorted((s for s in cohort if s["ratio"] is not None),
                        key=lambda s: (-s["ratio"], -s["peak"], s["name"]))
        ratios = [s["ratio"] for s in ranked]
        limit = None
        if len(ratios) >= 4:
            q1, _, q3 = quantiles(ratios, n=4, method="inclusive")
            limit = q3 + 1.5 * (q3 - q1)
        camera_ratios = [mean(p)/mean(o) for cam,(o,p) in periods.items()
                        if INVENTORY[cam]["group"] == group and o and p and mean(o)>0]
        result[group] = dict(unranked=len(cohort)-len(ranked), camera_median=median(camera_ratios) if camera_ratios else None, camera_n=len(camera_ratios), ranked=ranked, median=median(ratios) if ratios else None, limit=limit,
                             count=sum(s["count"] for s in cohort),
                             hourly={h: mean(v) for (g, h), v in by_group.items() if g == group})
    return result


def parse_rain(text):
    text = text.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
    except (csv.Error, IndexError):
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect, strict=True)
    reader.fieldnames = [name.strip().lower() for name in (reader.fieldnames or [])]
    headers = set(reader.fieldnames)
    stamp_field = "hour_start" if "hour_start" in headers else "hour_start_bangkok"
    rain_field = "rainfall_mm" if "rainfall_mm" in headers else "rain_mm"
    required = ("camera_id", stamp_field, rain_field)
    if not set(required).issubset(reader.fieldnames or []):
        raise ValueError("The CSV must include camera_id, hour_start and rainfall_mm.")
    paired = 0
    readings = {}
    unmatched = missing = 0
    # Preserve gauge identity for peak-rainfall reporting, including stations that move between cameras.
    gauge_at = {}
    gauge_names = {}
    for row in reader:
        try:
            cam, stamp, raw = (row[k].strip() for k in required)
            t = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if stamp_field == "hour_start_bangkok" and t.tzinfo is None:
                t = t.replace(tzinfo=BANGKOK)
            if not cam.isdecimal() or t.tzinfo is None or t.minute or t.second or t.microsecond:
                raise ValueError
            if raw == "":
                missing += 1
                continue
            mm = float(raw)
            if not math.isfinite(mm) or mm < 0:
                raise ValueError
        except (ValueError, AttributeError) as error:
            raise ValueError(f"Check the camera ID, timestamp and rainfall on row {reader.line_num}.") from error
        t = t.astimezone(BANGKOK)
        if cam not in INVENTORY or not STUDY_START.date() <= t.date() <= (STUDY_END - timedelta(hours=1)).date():
            unmatched += 1
            continue
        stamp = t.isoformat()
        hour = readings.setdefault(stamp, {})
        if cam in hour:
            raise ValueError(f"Duplicate camera-hour on row {reader.line_num}.")
        hour[cam] = mm
        station = (row.get("nearest_station") or "").strip()
        if station:
            gauge_at.setdefault(stamp, {})[cam] = station
            gauge_names[station] = (row.get("station_name") or station).strip()
        paired += (cam, t) in SIGNAL_TRAFFIC
    if not readings:
        raise ValueError("No rainfall observations matched eligible camera-hours.")
    count = sum(map(len, readings.values()))
    return {"readings": readings, "gauge_at": gauge_at, "gauge_names": gauge_names}, (
        f"{count:,} rainfall readings · {paired:,} matched signal-area camera-hours before day filtering · "
        f"{unmatched:,} outside study coverage · {missing:,} missing readings."
    )
