"""Join traffic, gauge readings and citizen reports for the field-review examples."""
from collections import defaultdict
from datetime import datetime
from statistics import mean

from analysis import BANGKOK, DAY_PRESETS, INVENTORY, SIGNAL_TRAFFIC, TRAFFIC_CLASSES
import rain_impact


def site_cameras(name):
    return tuple(sorted((cam for cam, location in INVENTORY.items() if location["site"] == name), key=int))


# Editorial selections for the study week. Counts and comparisons are calculated below.
CASES = {
    "naralom": {
        "name": "Naralom",
        "cameras": site_cameras("Naralom"),
        "preferred_camera": "604",
        "action": "Check pedestrian signal timing and curbside stopping.",
    },
    "asok": {
        "name": "Asok – Phetchaburi",
        "cameras": site_cameras("Asok – Phetchaburi"),
        "preferred_camera": "250",
        "action": "Observe another rainy peak and check signal timing on dry days.",
    },
    "ratchapruek": {
        "name": "BRT Ratchapruek",
        "cameras": ("36",) if "36" in INVENTORY else (),
        "preferred_camera": "36",
        "action": "Inspect stopping and lane obstructions near the bus stop.",
    },
}
featured_sites = {INVENTORY[cam]["site"] for case in CASES.values() for cam in case["cameras"]}
for name in sorted({c["site"] for c in INVENTORY.values() if c["signal_area"] and c["site"]} - featured_sites):
    cameras = site_cameras(name)
    CASES["site-" + cameras[0]] = dict(name=name, cameras=cameras,
                                      preferred_camera=cameras[0], action=None)

REVIEW_TOPICS = {"1 Faulty traffic light", "2 Traffic light timing", "4 Traffic jam"}
JAM = "4 Traffic jam"


def dates(day, camera):
    """Selectable dates with traffic ratings at this camera, in Bangkok time."""
    return sorted({stamp.date().isoformat() for cam, stamp in SIGNAL_TRAFFIC
                   if cam == camera and rain_impact.selected_day(stamp, day)})


def build(day, weather, reports, camera_ids=None):
    """Summarize selected locations and count the coverage of distinct jam reports.

    A ticket can mention several topics but contributes only one report. Nearby
    reports use the existing single nearest-camera assignment, including its
    500 m limit. A filing-hour match does not establish the incident time.
    """
    readings = (weather or {}).get("readings", {})
    pairs, _ = rain_impact.compute(day, readings)
    baselines = {(pair.cam, pair.stamp): pair for pair in pairs}
    dry_traffic = defaultdict(list)
    for (cam, hour), busy in SIGNAL_TRAFFIC.items():
        if rain_impact.selected_day(hour, day) and readings.get(hour.isoformat(), {}).get(cam) == 0:
            dry_traffic[cam].append(busy)
    cases = {}
    case_by_camera = {}
    for key, location in CASES.items():
        cameras = tuple(c for c in location["cameras"] if camera_ids is None or c in camera_ids)
        if not cameras:
            continue
        stats = rain_impact.summarize([pair for pair in pairs if pair.cam in cameras])
        dry_samples = [dry_traffic[cam] for cam in cameras if dry_traffic[cam]]
        cases[key] = dict(cameras=cameras, stats=stats, dry_busy=mean(mean(s) for s in dry_samples) if dry_samples else None,
                          dry_hours=sum(map(len, dry_samples)), watch=None, reports=[], busy_rain=0, dry_reports=0,
                          rainy_reports=0, weather_missing=0, traffic_missing=0)
        case_by_camera.update({camera: key for camera in cameras})

    funnel = dict(unique=0, joined=0, rainy=0, busy_rain=0)
    for report in reports:
        mentions = report["mentions"]
        if report["repeat"] or REVIEW_TOPICS.isdisjoint(mentions):
            continue
        filed_at = datetime.fromisoformat(report["time"]).astimezone(BANGKOK)
        if not rain_impact.selected_day(filed_at, day):
            continue
        cam = report["cam"]
        hour = filed_at.replace(minute=0, second=0, microsecond=0)
        rating = TRAFFIC_CLASSES.get((cam, hour))
        rain = readings.get(hour.isoformat(), {}).get(cam)
        signal_camera = (camera_ids is None or cam in camera_ids) and cam in INVENTORY and INVENTORY[cam]["signal_area"]
        joined = signal_camera and rating is not None and rain is not None
        rainy = joined and rain > 0
        busy_rain = rainy and rating in {"Medium", "High"}

        if JAM in mentions:
            funnel["unique"] += 1
            funnel["joined"] += int(joined)
            funnel["rainy"] += int(rainy)
            funnel["busy_rain"] += int(busy_rain)

        if cam in case_by_camera:
            case = cases[case_by_camera[cam]]
            case["busy_rain"] += int(busy_rain)
            case["dry_reports"] += int(joined and rain == 0)
            case["rainy_reports"] += int(rainy)
            case["weather_missing"] += int(rain is None)
            case["traffic_missing"] += int(rating is None)
            comparison = baselines.get((cam, hour))
            case["reports"].append({
                "id": report["id"], "cam": cam, "time": report["time"], "filed_at": filed_at,
                "distance": report["distance"], "mentions": mentions,
                "topics": tuple(category.partition(" ")[2] for category in mentions),
                "rating": rating, "rain": rain, "busy_rain": busy_rain,
                "matched_dry": comparison.dry if comparison else None,
                "dry_hours": comparison.dry_hours if comparison else 0,
            })
    for case in cases.values():
        case["reports"].sort(key=lambda row: (row["filed_at"], row["id"]))
    if day not in DAY_PRESETS:
        attach_daily_readings(cases, day, readings)
    score_watchlist(cases)
    return cases, funnel


def attach_daily_readings(cases, day, readings):
    traffic = defaultdict(list)
    rain = defaultdict(list)
    for (cam, stamp), busy in SIGNAL_TRAFFIC.items():
        if rain_impact.selected_day(stamp, day):
            traffic[cam].append(busy)
    for stamp, gauges in readings.items():
        if rain_impact.selected_day(datetime.fromisoformat(stamp), day):
            for cam, mm in gauges.items():
                if mm is not None:
                    rain[cam].append(mm)
    for key, case in cases.items():
        cameras = case["cameras"]
        camera_rates = [mean(traffic[cam]) for cam in cameras if traffic[cam]]
        case["daily_busy"] = mean(camera_rates) if camera_rates else None
        case["daily_peak_rain"] = max((mm for cam in cameras for mm in rain[cam]), default=None)

# Operational screening thresholds for the seven-day study.
MIN_RAIN_HOURS = 5
MIN_RAIN_DATES = 2


def score_watchlist(cases):
    """Scale each measure against the highest eligible value in this day selection."""
    measures = {}
    for key, case in cases.items():
        stats = case["stats"]
        if case["dry_busy"] is not None and stats["hours"] >= MIN_RAIN_HOURS and stats["dates"] >= MIN_RAIN_DATES:
            measures[key] = (case["dry_busy"], max(0, stats["gap"]), len(case["reports"]))
    if not measures:
        return
    maxima = [max(column) for column in zip(*measures.values())]
    for key, values in measures.items():
        components = [100 * value / maximum if maximum else 0 for value, maximum in zip(values, maxima)]
        cases[key]["watch"] = dict(score=round(mean(components), 1), components=components)


def rank_locations(cases, mode):
    """Return competition ranks; alphabetical order only arranges tied locations."""
    scores = {}
    for key, case in cases.items():
        if mode == "watch":
            if case["watch"] is not None:
                scores[key] = (case["watch"]["score"],)
        elif mode == "rain":
            stats = case["stats"]
            if stats["hours"] >= MIN_RAIN_HOURS and stats["dates"] >= MIN_RAIN_DATES:
                increase = round(stats["gap"], 1)
                if increase > 0:
                    scores[key] = (increase,)
        elif case["reports"]:
            scores[key] = (len(case["reports"]),)

    ordered = sorted(cases, key=lambda key: CASES[key]["name"].casefold())
    ordered.sort(key=lambda key: scores.get(key, ()), reverse=True)
    result = []
    previous = None
    rank = None
    for position, key in enumerate(ordered, 1):
        score = scores.get(key)
        if score != previous:
            rank = position if score else None
        result.append((key, rank, score))
        previous = score
    return result
