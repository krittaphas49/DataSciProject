"""Join traffic, gauge readings and citizen reports for the field-review examples."""
from datetime import datetime

from analysis import BANGKOK, INVENTORY, SIGNAL_TRAFFIC, TRAFFIC_CLASSES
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
REVIEW_TOPICS = {"1 Faulty traffic light", "2 Traffic light timing", "4 Traffic jam"}
JAM = "4 Traffic jam"


def dates(day, camera):
    """Selectable dates with traffic ratings at this camera, in Bangkok time."""
    return sorted({stamp.date().isoformat() for cam, stamp in SIGNAL_TRAFFIC
                   if cam == camera and rain_impact.selected_day(stamp, day)})


def build(day, weather, reports):
    """Summarize selected locations and count the coverage of distinct jam reports.

    A ticket can mention several topics but contributes only one report. Nearby
    reports use the existing single nearest-camera assignment, including its
    500 m limit. A filing-hour match does not establish the incident time.
    """
    readings = (weather or {}).get("readings", {})
    pairs, _ = rain_impact.compute(day, readings)
    baselines = {(pair.cam, pair.stamp): pair for pair in pairs}
    cases = {}
    case_by_camera = {}
    for key, location in CASES.items():
        cameras = location["cameras"]
        stats = rain_impact.summarize([pair for pair in pairs if pair.cam in cameras])
        cases[key] = dict(stats=stats, reports=[], busy_rain=0, dry_reports=0,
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
        signal_camera = cam in INVENTORY and INVENTORY[cam]["signal_area"]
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
    return cases, funnel
