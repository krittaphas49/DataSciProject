"""Overview links and site-level evidence for field investigations."""
from collections import Counter
from datetime import date, datetime
from urllib.parse import parse_qs

from dash import dcc, html

from analysis import ADAPT, INVENTORY, TRAFFIC_CLASSES
from investigation_data import CASES, dates


def quantity(number, unit):
    return f"{number} {unit if number == 1 else unit + 's'}"


def selected_case(search):
    key = parse_qs((search or "").lstrip("?")).get("site", [None])[0]
    return key if key in CASES else None


def case_link(key):
    return f"/investigate?site={key}"


def rates(case):
    stats = case["stats"]
    if stats["dry"] is None:
        return "No comparable rainy hours"
    return f"{stats['dry']:.0f}% busy when dry · {stats['rain']:.0f}% in rain"


def reason(key, case):
    n = case["busy_rain"]
    if key == "ratchapruek" and any(r["busy_rain"] and "9 Parked vehicle or object blocking the road" in r["mentions"] for r in case["reports"]):
        return "A road blockage was reported in a rainy, busy hour"
    if n:
        return f"{quantity(n, 'report')} filed during rain and busy traffic"
    return rates(case)


def shortlist(cases):
    return html.Ul([html.Li(dcc.Link([
        html.Div([html.Strong(location["name"]), html.Span("→", **{"aria-hidden": "true"})], className="case-link-title"),
        html.Small(reason(key, cases[key])),
        html.Span(location["action"], className="case-link-action"),
    ], href=case_link(key), className="case-link")) for key, location in CASES.items()], className="case-shortlist")


def layout():
    return html.Section([
        dcc.Link("← Overview", href="/", className="case-back"),
        html.Div(id="case-evidence"),
        html.Section([
            html.Div([
                html.H2("Camera timeline"),
                html.Div([
                    html.Div([html.Label("Camera", htmlFor="case-camera"),
                              dcc.Dropdown(id="case-camera", options=[], clearable=False, searchable=False)]),
                    html.Div([html.Label("Date · Bangkok time", htmlFor="case-date"),
                              dcc.Dropdown(id="case-date", options=[], clearable=False, searchable=False)]),
                ], className="case-controls")
            ], className="case-timeline-head"),
            html.Div(id="case-timeline")
        ], id="case-hour-panel", className="panel", hidden=True),
        html.Div(id="case-scope")
    ], id="investigation-page", hidden=True)


def busy_bars(stats):
    if stats["dry"] is None:
        return [html.P("No rainy hours have comparable dry readings.")]
    rows = []
    for label, key in (("Dry", "dry"), ("Rainy", "rain")):
        value = stats[key]
        rows.append(html.Div([
            html.Span(label), html.Span(html.I(style={"width": f"{value:.2f}%"}), className="case-rate-track"),
            html.B(f"{value:.1f}%")
        ], className="case-rate " + key))
    return [*rows, html.Small(f"{quantity(stats['hours'], 'matched rainy camera-hour')} across {quantity(stats['dates'], 'date')}")]


def evidence(key, case, day):
    location = CASES[key]
    cams = location["cameras"]
    group = "Near adaptive signals" if cams and INVENTORY[cams[0]]["group"] == ADAPT else "Other signal location"
    n = len(case["reports"])
    if n and n == case["dry_reports"]:
        timing = f"All {n} filed during dry hours." if n > 1 else "Filed during a dry hour."
    elif n:
        timing = f"{case['busy_rain']} of {n} filed during rainy, busy hours."
    else:
        timing = "No related reports on the selected days."
    return html.Article([
        html.Div([
            html.Div([html.H2(location["name"]), html.Small(f"{group} · {quantity(len(cams), 'camera')} · {day}")]),
            html.Div([html.Small("Suggested field check"), html.Strong(location["action"])], className="case-next")
        ], className="case-evidence-head"),
        html.Div([
            html.Div([html.H3("Share of hours with busy traffic"), *busy_bars(case["stats"])], className="case-evidence-stat"),
            html.Div([html.H3("Nearby reports"), html.Strong(str(n), className="case-report-count"),
                      html.Span(timing), html.Small("Mentions of congestion, signal timing or signal faults. Repeated text excluded.")],
                     className="case-evidence-stat")
        ], className="case-evidence-grid"),
        html.Details([html.Summary("How to read this comparison"),
                      html.P("Busy means moderate or heavy traffic. Each rainy hour is compared with dry readings from the same camera, clock hour and day type. Each camera counts equally."),
                      html.P("Reports are linked to the nearest usable camera within 500 m. Their time is when the report was filed. The incident may have happened earlier or on a nearby road.")],
                     className="compact-help case-help")
    ], className="panel case-evidence")


def scope(funnel, day):
    stages = [("unique", "Citywide jam reports"), ("joined", "Near a signal camera with traffic and rain readings"),
              ("rainy", "Filed in a rainy hour"), ("busy_rain", "Also busy on camera")]
    return html.Details([
        html.Summary(f"How many citywide jam reports can we compare? · {day}"),
        html.Ol([html.Li([html.Strong(f"{funnel[key]:,}"), html.Span(label)]) for key, label in stages]),
        html.P("Counts include any mention of a jam. Each report is counted once after removing repeated text. The last three steps use measurements from the hour it was filed.")
    ], className="panel case-scope")


def date_options(key, camera, day, reports, readings):
    choices = dates(day, camera)
    if not choices:
        return [], None
    filing_counts = Counter()
    overlap_counts = Counter()
    for report in reports:
        if report["cam"] == camera:
            day_iso = report["filed_at"].date().isoformat()
            filing_counts[day_iso] += 1
            overlap_counts[day_iso] += int(report["busy_rain"])
    wet_counts = Counter()
    for stamp, values in readings.items():
        if (values.get(camera) or 0) > 0 and (camera, datetime.fromisoformat(stamp)) in TRAFFIC_CLASSES:
            wet_counts[stamp[:10]] += 1
    options = []
    for day_iso in choices:
        label = date.fromisoformat(day_iso).strftime("%a %d %b")
        if filing_counts[day_iso]:
            label += " · " + quantity(filing_counts[day_iso], "report")
        options.append({"label": label, "value": day_iso})
    # Open on a day with a rainy, busy filing when available. At Asok the
    # investigation concerns observed wet traffic and dry-day reports.
    def priority(day_iso):
        wet, reports = wet_counts[day_iso], filing_counts[day_iso]
        if key == "asok":
            return overlap_counts[day_iso], wet, reports
        return overlap_counts[day_iso], reports, wet
    return options, max(choices, key=priority)

