"""Overview links and site-level evidence for field investigations."""
from collections import Counter
from datetime import date, datetime
from urllib.parse import parse_qs, urlencode

from dash import dcc, html

from analysis import ADAPT, DAY_PRESETS, INVENTORY, TRAFFIC_CLASSES
from investigation_data import CASES, MIN_RAIN_DATES, MIN_RAIN_HOURS, dates, rank_locations


def quantity(number, unit):
    return f"{number} {unit if number == 1 else unit + 's'}"


def selected_case(search):
    key = parse_qs((search or "").lstrip("?")).get("site", [None])[0]
    return key if key in CASES else None


def ranking_mode(search):
    mode = parse_qs((search or "").lstrip("?")).get("rank", ["watch"])[0]
    return mode if mode in {"reports", "rain"} else "watch"


def ranking_criteria(mode, day, weekly=False):
    if mode == "watch":
        explanation = "Overall priority gives equal weight to dry-weather traffic, the rise in rain and nearby reports."
        detail = html.Ul([
            html.Li("Traffic uses the share of observed dry hours with moderate or heavy traffic. Each camera counts equally."),
            html.Li("Rain uses the increase in busy hours compared with dry readings at the same camera, clock hour and day type. A flat or falling share contributes zero."),
            html.Li("Reports count nearby complaints mentioning a jam, signal timing or a signal fault in any weather. Each report is linked to its nearest usable camera within 500 m. Repeated text is excluded."),
            html.Li(f"To score, a location needs dry traffic readings and at least {MIN_RAIN_HOURS} matched rainy camera-hours across {MIN_RAIN_DATES} dates."),
            html.Li("For each input, divide the location’s value by the highest value among eligible locations in the ranking period, then multiply by 100. An all-zero input contributes zero everywhere. Average the three scores and round to one decimal."),
        ])
    elif mode == "reports":
        explanation = "Locations with the most nearby traffic or signal complaints come first, in any weather."
        detail = ("Count each report once if it mentions a traffic jam, signal timing or a faulty signal "
                  "and its nearest usable camera is within 500 m and belongs to this location. "
                  "Skip repeated text. Reports count even when traffic or rain readings are missing. "
                  "At least one report is needed to rank.")
    else:
        explanation = "Largest rise in the share of busy hours from dry to rainy conditions first."
        detail = (f"Busy means moderate or heavy traffic. Compare the same camera and clock hour, matching weekdays with weekdays and weekends with weekends. Cameras count equally. "
                  f"Rank positive differences in percentage points, rounded to one decimal. "
                  f"At least {MIN_RAIN_HOURS} matched rainy camera-hours across {MIN_RAIN_DATES} dates are required. This study-week cutoff screens out sparse observations.")
    if weekly:
        explanation = (f"Ranked over the full study week because scoring needs {MIN_RAIN_DATES} rainy dates. "
                       f"Local readings below are for {date.fromisoformat(day):%a %d %b}.")
    return [html.P(explanation, className="case-rule"),
            html.Details([html.Summary("Ranking criteria"), html.P(detail) if isinstance(detail, str) else detail,
                          html.P("Equal results share a rank. Tied locations are listed alphabetically.")],
                         className="compact-help")]


def watch_values(case):
    return (f"{case['dry_busy']:.1f}% busy in dry hours",
            f"{case['stats']['gap']:+.1f} percentage points in rain",
            quantity(len(case['reports']), "report"))


def watch_sample(case):
    stats = case["stats"]
    return (f"{quantity(stats['hours'], 'matched rainy camera-hour')} across {quantity(stats['dates'], 'date')}"
            f" · {quantity(case['dry_hours'], 'observed dry camera-hour')}")


def daily_readings(case):
    busy = case["daily_busy"]
    rain = case["daily_peak_rain"]
    return " · ".join((
        f"{busy:.1f}% of hours busy" if busy is not None else "No traffic readings",
        f"Peak rain {rain:g} mm/h" if rain is not None else "No rain readings",
        quantity(len(case["reports"]), "report")
    ))


def ranked_list(cases, mode, compact=False, week=None):
    rows, unranked = [], []
    ranking_cases = week if week is not None else cases
    for key, rank, score in rank_locations(ranking_cases, mode):
        if compact and (rank is None or rank > 3):
            break
        case = ranking_cases[key]
        stats = case["stats"]
        if mode == "watch":
            note = " · ".join(watch_values(case)) if score else f"Insufficient data · {watch_sample(case)}"
        elif mode == "reports":
            reporting_days = len({report["filed_at"].date() for report in case["reports"]})
            note = (f"{quantity(score[0], 'report')} across {quantity(reporting_days, 'day')}" if score
                    else "No nearby reports on these topics")
        elif stats["hours"] < MIN_RAIN_HOURS or stats["dates"] < MIN_RAIN_DATES:
            note = "Limited sample"
        elif not score:
            note = "No increase in busy hours"
        else:
            note = f"+{score[0]:.1f} percentage points · {stats['dry']:.1f}% dry → {stats['rain']:.1f}% rainy"
        if mode == "rain":
            note += f" · {quantity(stats['hours'], 'matched camera-hour')} / {quantity(stats['dates'], 'date')}"
        position = f"#{rank}" if rank else "Unranked"
        score_label = "Weekly " if week is not None else ""
        content = [html.Div([html.Strong(f"{position} · {CASES[key]['name']}"),
                             html.B(f"{score_label}{score[0]:.1f}/100", className="watch-score") if mode == "watch" and score else None,
                             html.Span("Open case →", className="case-open")], className="case-link-title"),
                   html.Small(note) if week is None else html.Small(daily_readings(cases[key]))]
        if week is not None and mode == "rain":
            content.append(html.Small(f"Full week · {note}"))
        row = html.Li(dcc.Link(content, href=f"/investigate?site={key}&rank={mode}", className="case-link"))
        (rows if rank is not None else unranked).append(row)
    if unranked:
        return html.Div([
            html.Ul(rows, className="case-shortlist field-ranks") if rows else None,
            html.Details([html.Summary(f"Unranked locations ({len(unranked)})"),
                          html.Ul(unranked, className="case-shortlist field-ranks")],
                         className="unranked-cases", open=not rows)
        ])
    if not rows:
        return html.P("No locations meet this rule for the full study week." if week is not None
                      else "No locations meet this rule on the selected days.")
    return html.Ul(rows, className="case-shortlist" if compact else "case-shortlist field-ranks")


def priority_table(cases, week=None):
    source = week if week is not None else cases
    rows = []
    for key, rank, score in rank_locations(source, "watch"):
        if rank is None or rank > 3:
            break
        case = source[key]
        name = CASES[key]["name"]
        rows.append(html.Tr([
            html.Td(rank), html.Th(dcc.Link(name + " →", href=f"/investigate?site={key}&rank=watch",
                                           title=f"Open field investigation for {name}"), scope="row"),
            html.Td(f"{case['dry_busy']:.1f}%"),
            html.Td(f"{case['stats']['gap']:+.1f} pp"),
            html.Td(len(case["reports"])),
            html.Td(html.Strong(f"{score[0]:.1f}"))
        ]))
    if not rows:
        return html.P("No locations have enough matched observations to rank in this period.")
    return html.Div(html.Table([
        html.Caption("Full-week scores and inputs" if week is not None else "Priority scores and inputs"),
        html.Thead(html.Tr([html.Th(label, scope="col") for label in
                            ("Rank", "Location", "Busy in dry hours", "Change in rain",
                             "Nearby reports", "Score / 100")])),
        html.Tbody(rows)
    ]), className="priority-table-wrap", role="region", tabIndex=0,
        **{"aria-label": "Field priorities and their three criteria"})


def shortlist(cases, mode, day, week=None):
    criteria = ranking_criteria(mode, day, week is not None)
    if mode == "watch":
        if week is not None:
            criteria[0] = html.P("The score and its three inputs use the full study week. Open a location for readings on the selected date.", className="case-rule")
        result = [priority_table(cases, week), html.Small("pp = percentage points. Change in rain compares busy hours in rainy and matched dry conditions.")]
    else:
        result = [ranked_list(cases, mode, compact=True, week=week)]
    return [*criteria, *result,
            dcc.Link(f"Browse all {len(cases)} locations →", href=f"/investigate?rank={mode}")]


def directory(cases, mode, day, week=None):
    ranked = sum(rank is not None for _, rank, _ in rank_locations(week if week is not None else cases, mode))
    period = "across the full study week" if week is not None else "on the selected days"
    return html.Article([html.H2("Field review priorities"),
                         html.P(f"{ranked} of {len(cases)} locations meet this rule {period}."),
                         *ranking_criteria(mode, day, week is not None), ranked_list(cases, mode, week=week)], className="panel")


def related_links():
    return html.Nav([
        dcc.Link("Citizen complaints →", href="/complaints"),
        dcc.Link("Rainfall analysis →", href="/rainfall"),
    ], className="case-related", **{"aria-label": "Related dashboard pages"})


def layout():
    return html.Section([
        html.Div([dcc.Link("← Overview", href="/", className="case-back"), related_links()],
                 className="case-page-nav"),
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


def watch_breakdown(case, weekly=False):
    watch = case["watch"]
    label = "Full-week priority" if weekly else "Overall priority"
    if watch is None:
        return html.Div([html.H3(f"{label} · insufficient data"), html.Small(watch_sample(case))],
                        className="watch-breakdown")
    rows = []
    for measure, component in zip(watch_values(case), watch["components"]):
        rows.append(html.Div([html.Span(measure),
                              html.Span(html.I(style={"width": f"{component}%"}), className="case-rate-track"),
                              html.B(f"{component:.1f}/100")], className="watch-row"))
    return html.Section([html.H3(f"{label} · {watch['score']:.1f}/100"),
                         html.Small("Average of the three scores below. Each is scaled to the highest value in the ranking period."),
                         *rows, html.Small(watch_sample(case))], className="watch-breakdown")


def evidence(key, case, day, mode, weekly_case=None):
    location = CASES[key]
    cams = location["cameras"]
    group = "Near adaptive signals" if cams and INVENTORY[cams[0]]["group"] == ADAPT else "Other signal location"
    target = location["preferred_camera"]
    if cams and INVENTORY[cams[0]]["site"]:
        target = "site/" + INVENTORY[cams[0]]["site"]
    query = {"location": target, "view": "busy"}
    if day not in DAY_PRESETS:
        query["date"] = day
    map_label = "Find on camera map · full week →" if day in ("Weekdays", "Weekends") else "Find on camera map →"
    n = len(case["reports"])
    if n:
        timing = f"{case['busy_rain']} of {n} filed in hours with both recorded rain and busy traffic."
    else:
        timing = "No related reports on the selected days."
    return html.Article([
        dcc.Link("← Back to ranked locations", href=f"/investigate?rank={mode}", className="case-back"),
        html.Div([
            html.Div([html.H2(location["name"]), html.Small(f"{group} · {quantity(len(cams), 'camera')} · {day}"),
                      dcc.Link(map_label, href="/map?" + urlencode(query),
                             className="case-map-link") if cams else None]),
            html.Div([html.Small("Suggested field check"), html.Strong(location["action"])], className="case-next") if location["action"] else None
        ], className="case-evidence-head"),
        watch_breakdown(weekly_case if weekly_case is not None else case, weekly_case is not None) if mode == "watch" else None,
        html.Div([html.H3(f"Observations for {date.fromisoformat(day):%a %d %b}"),
                  html.P(daily_readings(case))]) if weekly_case is not None else None,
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

