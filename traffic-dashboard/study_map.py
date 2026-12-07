"""Camera-level map filters and hourly interval summaries for the Dash client."""
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean

from dash import dcc, html

from analysis import ADAPT, ALL_ROWS, BANGKOK, INVENTORY, NON, OUTSIDE, RUSH_HOURS, TRAFFIC_CLASSES, selected_day

ALL = "All locations"
TRAFFIC = "Medium + High"
DISTRICTS = "All districts"
RAIN = "Rainfall"
GROUP_LABELS = {ADAPT: "Near adaptive signals", NON: "Other signal locations", OUTSIDE: "Outside signal areas"}
LAYER_LABELS = {TRAFFIC: "Busy hours", RAIN: "Rainfall"}
DAYS = sorted({stamp.date() for _, stamp, _ in ALL_ROWS})
HOURS = sorted({stamp.hour for _, stamp, _ in ALL_ROWS})
ALL_HOURS, RUSH, OFF, CUSTOM = "All hours", "Rush hour", "Off-peak", "Custom interval"


def location_options(group, district=DISTRICTS):
    cams = sorted((c for c in INVENTORY.values() if group in ("All",c["group"]) and district in (DISTRICTS,c["district"])),
                  key=lambda c: (c["name"], int(c["id"])))
    sites = sorted({c["site"] for c in cams if c["site"]})
    return ([{"label": ALL, "value": ALL}] +
            [{"label": f"{s} · intersection", "value": "site/"+s} for s in sites] +
            [{"label": f"{c['name']} · #{c['id']}", "value": c['id']} for c in cams])


def date_range():
    same_month = DAYS[0].strftime("%Y-%m") == DAYS[-1].strftime("%Y-%m")
    tick_format = "%d" if same_month else "%d %b"
    return html.Fieldset([
        html.Legend(f"First and last day · {DAYS[0]:%b %Y}" if same_month else "First and last day"),
        dcc.RangeSlider(id="map-date-window", min=0, max=len(DAYS) - 1, step=1,
                        value=[0, len(DAYS) - 1], marks={i: d.strftime(tick_format) for i, d in enumerate(DAYS)},
                        allowCross=False, allow_direct_input=False, updatemode="mouseup"),
        dcc.Store(id="map-study-dates", data=[d.isoformat() for d in DAYS])
    ], id="map-date-range", className="map-window", hidden=True,
       **{"aria-describedby": "map-date-summary"})


def hour_range():
    marks = {h: f"{h:02d}" for h in HOURS if h in (HOURS[0], HOURS[-1]) or h % 3 == 0}
    bounds = [HOURS[0], HOURS[-1]]
    return html.Fieldset([
        html.Legend(["Selected hours", html.Output(id="map-hour-readout")]),
        dcc.RangeSlider(id="map-hour-window", min=bounds[0], max=bounds[1], step=1, marks=marks,
                        value=bounds, allowCross=False, allow_direct_input=False, updatemode="mouseup"),
        html.Button("Swap start and end", id="map-hour-swap", n_clicks=0, type="button", hidden=True),
        dcc.Store(id="map-selected-hours", data=bounds)
    ], id="map-hour-range", className="map-window", hidden=True)


def filter_popup(label, unit, summary, choices, fields):
    return html.Details([
        html.Summary([html.Span(label, className="map-filter-label"),
                      html.Span([html.Span(summary, id=f"map-{unit}-summary"),
                                 html.I(className="filter-chevron", **{"aria-hidden": "true"})],
                                className="map-filter-value")]),
        html.Div([
            html.Div([html.Strong(f"Choose {label.lower()}"),
                      html.Button("Done", type="button", className="map-filter-done")],
                     className="map-filter-head"),
            choices, fields,
            html.Small(id=f"map-{unit}-hint", className="map-filter-hint")
        ], className="map-filter-popup")
    ], id=f"map-{unit}-filter", className="map-filter")


def layout(reports):
    districts = {c["district"] for c in INVENTORY.values()} | {r["district"] for r in reports}
    return html.Section([
        html.Div([
            html.Div([html.Span("Show"), dcc.RadioItems(
                [{"label": label, "value": key} for key, label in LAYER_LABELS.items()],
                TRAFFIC, id="map-layer", className="segments", inline=True)]),
            filter_popup("Dates", "date", "All days",
                         dcc.RadioItems(["All days", "Weekdays", "Weekends", "Date range"], "All days", id="map-days", className="segments"),
                         date_range()),
            filter_popup("Hours", "hour", "All hours",
                         dcc.RadioItems([ALL_HOURS, RUSH, OFF, CUSTOM], ALL_HOURS, id="map-period", className="segments"),
                         hour_range())
        ], className="map-toolbar"),
        html.Details([
            html.Summary([html.Strong("Location & cameras"), html.Small(id="map-selection")]),
            html.Div([
                html.Div([html.Label("District", htmlFor="map-district"), dcc.Dropdown(
                    [DISTRICTS, *sorted(districts)], DISTRICTS,
                    id="map-district", clearable=False)]),
                html.Div([html.Label("Intersection or camera", htmlFor="map-site"), dcc.Dropdown(
                    location_options("All"), ALL, id="map-site", clearable=False)]),
                html.Div([html.Label("Camera group"), dcc.RadioItems(
                    [{"label": "All cameras", "value": "All"},
                     *[{"label": label, "value": key} for key, label in GROUP_LABELS.items()]],
                    "All", id="map-group", inline=True, className="segments")])
            ], className="camera-filters"),
        ], className="map-location-controls"),
        html.Div([
            dcc.Checklist([{"label":"Show report locations", "value":"Complaint locations"}],
                          [], id="map-complaint-toggle", inline=True),
            html.Div([html.Label("Report topic", htmlFor="map-report-topic"),
                      dcc.Dropdown(["All topics", *sorted({r["group"] for r in reports})], "All topics",
                                   id="map-report-topic", clearable=False, searchable=False)],
                     className="map-topic-filter"),
            html.Small(id="map-complaint-note", role="status")
        ], className="map-report-layer"),
        html.Div(id="map-status", role="status", className="map-status"),
        html.Div(html.Div(id="street-map", **{"aria-label":"Interactive Bangkok camera street map"}),className="street-wrap"),
        html.Div(id="map-legend",className="map-inline-key"),
        html.Details([
            html.Summary("How to read the map"),
            html.P("Busy hours include moderate or heavy traffic. A camera at 40% saw busy traffic in 4 of every 10 rated hours."),
            html.P("Rainfall is the average hourly reading from each camera’s linked gauge. The rain scale runs to the highest camera average citywide for the selected hours. Select a marker for its readings."),
            html.P("Report dots use the filed coordinates. District, date and hour filters apply to reports. Choosing a camera or signal group changes the camera layer.")
        ], className="map-help"),
        dcc.Store(id="map-data"), html.Span(id="map-rendered",hidden=True), html.Div(id="map-detail")
    ], id="map-page", className="panel", hidden=True)


def display(value, hours, unit):
    return "No reading" if value is None else f"{value:.2f}{unit} ({hours} recorded {'hour' if hours == 1 else 'hours'})"


def render(location, group, start_date, start_hour, end_date, end_hour, layer, uploaded, district=DISTRICTS, reports=None, show_reports=False, days="Date range", period=CUSTOM, report_topic="All topics"):
    if days != "Date range":
        start_date, end_date = DAYS[0].isoformat(), DAYS[-1].isoformat()
    if period != CUSTOM:
        start_hour, end_hour = HOURS[0], HOURS[-1]
    start = datetime.fromisoformat(start_date).replace(hour=start_hour,tzinfo=BANGKOK)
    end = datetime.fromisoformat(end_date).replace(hour=end_hour,tzinfo=BANGKOK) + timedelta(hours=1)
    payload = {"points": [], "layer": layer, "focus": location, "group": group, "district": district, "complaints": [], "maxRain": 0}
    if end <= start:
        return payload, "Choose a final date and hour on or after the start.", []
    allowed = set(HOURS)
    if period == RUSH:
        allowed &= RUSH_HOURS
    elif period == OFF:
        allowed -= RUSH_HOURS
    elif period == CUSTOM and days != "Date range":
        if end_hour < start_hour:
            return payload, "Choose a final hour on or after the first hour.", []
        allowed.intersection_update(range(start_hour, end_hour + 1))

    def matches_day(stamp):
        return days == "Date range" or selected_day(stamp, days)

    def includes(stamp):
        return start <= stamp < end and stamp.hour in allowed and matches_day(stamp)

    selected = {k for k,c in INVENTORY.items() if group in ("All", c["group"]) and district in (DISTRICTS,c["district"]) and
                (location == ALL or location == k or location == "site/"+(c["site"] or ""))}
    traffic, rain = defaultdict(list), defaultdict(list)
    for cam, time, val in ALL_ROWS:
        if cam in selected and includes(time):
            traffic[cam].append(val)
    rain_hours = (uploaded or {}).get("readings", {})
    for stamp, values in rain_hours.items():
        if includes(datetime.fromisoformat(stamp)):
            for cam, val in values.items():
                if cam in INVENTORY and val is not None:
                    rain[cam].append(val)
    payload["maxRain"] = max((mean(values) for values in rain.values()), default=0)
    classes = defaultdict(list)
    for (cam,t), label in TRAFFIC_CLASSES.items():
        if cam in selected and includes(t):
            classes[cam].append(label == "High")
    payload["showReports"] = show_reports
    if show_reports:
        last_date = (end - timedelta(hours=1)).date()
        for report in reports or ():
            if district not in (DISTRICTS, report["district"]) or report_topic not in ("All topics", report["group"]):
                continue
            stamp = datetime.fromisoformat(report["time"])
            eligible_time = (start.date() <= stamp.date() <= last_date and matches_day(stamp)
                             if period == ALL_HOURS else includes(stamp))
            if eligible_time:
                payload["complaints"].append({k:report[k] for k in ("id","lat","lon","time","district","group","category","cam")})
    for cam in sorted(selected,key=int):
        t, r = traffic[cam], rain[cam]
        payload["points"].append(dict(INVENTORY[cam], groupLabel=GROUP_LABELS[INVENTORY[cam]["group"]], traffic=mean(t) if t else None, rain=mean(r) if r else None,
                                      trafficHours=len(t), rainHours=len(r), congestion=100*mean(classes[cam]) if classes[cam] else None, congestionHours=len(classes[cam])))
    key = "rain" if layer == RAIN else "traffic"
    points = sorted(payload["points"],key=lambda p:(p[key] is None,-(p[key] or 0),int(p["id"])))
    rows = [(f"#{p['id']}",p["name"],p["groupLabel"],display(p["traffic"],p["trafficHours"],"%"),
             display(p["rain"],p["rainHours"]," mm/h"), display(p["congestion"],p["congestionHours"],"%")) for p in points]
    measured = sum(p[key] is not None for p in points)
    last = end - timedelta(hours=1)
    if period == CUSTOM and days != "Date range":
        interval = f"{start:%d %b} – {last:%d %b} · {start:%H:%M}–{last:%H}:59 daily"
    elif period == CUSTOM:
        interval = f"{start:%d %b %H:%M} through {last:%d %b %H}:59"
    else:
        windows = {ALL_HOURS: "06:00–21:59", RUSH: "07:00–09:59 and 16:00–19:59",
                   OFF: "06:00–06:59, 10:00–15:59 and 20:00–21:59"}
        interval = f"{start:%d %b} – {last:%d %b} · {windows[period]} daily"
    if days in ("Weekdays", "Weekends"):
        interval = f"{days} · {interval}"
    measurement = "rainfall" if layer == RAIN else "traffic"
    if not points:
        status = ("No study cameras match these location filters" if payload["complaints"]
                  else "No cameras match this location and camera group. Choose another district or select All cameras.")
    elif not measured:
        status = f"No {measurement} readings for these cameras. Try more dates or hours."
    else:
        status = f"{measured} of {len(points)} cameras have {measurement} data"
    status += f" · {interval} · Bangkok time"
    return payload, status, rows
