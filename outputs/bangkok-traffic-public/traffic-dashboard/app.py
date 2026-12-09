"""Run the local Bangkok traffic dashboard with Python Dash."""
import csv
import io
from functools import lru_cache
from collections import Counter, defaultdict
from datetime import datetime
from statistics import correlation, median
from urllib.parse import parse_qs
from flask import Response, redirect

import plotly.graph_objects as go
from dash import ALL, Dash, Input, Output, State, ClientsideFunction, ctx, dcc, html, no_update, set_props

import complaints
import investigation_data
import investigation_view
import investigation_timeline
import rain_impact
import study_map
import traffic_patterns as patterns
from analysis import ADAPT, CAMERAS, DAY_PRESETS, INVENTORY, INVALID_CAMERAS, NON, ROOT, ROWS, SIGNAL_TRAFFIC, TRAFFIC_IDS, MISSING_CLASS, parse_rain, read_rows, selected_day, summarize

app = Dash(__name__, title="Intersection review | Bangkok traffic", update_title=None)
app.index_string = app.index_string.replace("<html>", '<html lang="en">')
server = app.server
COLOURS = {ADAPT: "#399b7a", NON: "#d7ab33"}
SIGNAL_NAMES = {ADAPT: "Near adaptive signals", NON: "Other signal locations"}
study_dates = sorted({time.date() for _, time, _ in ROWS})
study_period = f"{study_dates[0]:%d %b} – {study_dates[-1]:%d %b %Y}"
dates_by_preset = {preset: [d for d in study_dates if selected_day(d, preset)] for preset in DAY_PRESETS}
overview = lru_cache(maxsize=3)(summarize)
rain_file = ROOT / "data/rain_by_camera_bma_gauges_2026-08-25_to_31.csv"
default_reports = complaints.load()
default_rain, _ = parse_rain(rain_file.read_text(encoding="utf-8-sig"))


@lru_cache(maxsize=3)
def investigation_results(day, districts):
    cameras = district_cameras(districts)
    return investigation_data.build(day, district_rain(districts), active_reports(False, districts), cameras)


CAMERA_DISTRICTS = {row["camera_id"]: row["district"] for row in read_rows("camera_districts.csv")}
DISTRICT_NAMES = sorted(set(complaints.DISTRICTS.values()) |
                        {r["district"] for r in default_reports} |
                        set(CAMERA_DISTRICTS.values()))


def district_cameras(districts):
    return frozenset(c for c in INVENTORY if not districts or INVENTORY[c]["district"] in districts)


@lru_cache(maxsize=6)
def district_rain(districts):
    if not districts:
        return default_rain
    cameras = district_cameras(districts)
    readings = {stamp: {c: mm for c, mm in values.items() if c in cameras}
                for stamp, values in default_rain["readings"].items()}
    return dict(default_rain, readings=readings)


def weekly_reference(day, mode, districts):
    if day not in DAY_PRESETS and mode in {"watch", "rain"}:
        return investigation_results("All days", districts)[0]
    return None


def ratio(v):
    return "—" if v is None else f"{v:.2f}×"


def percent(v):
    return "—" if v is None else f"{v:.1f}%"


def table(headers, rows):
    return html.Div(html.Table([
        html.Thead(html.Tr([html.Th(h, scope="col") for h in headers])),
        html.Tbody([html.Tr([html.Td(value) for value in row]) for row in rows])
    ]), className="table-scroll")


def icon(name):
    return html.I(className=f"icon icon-{name}", **{"aria-hidden": "true"})


def card(label, main, note, symbol, style=""):
    return html.Article([html.Div([icon(symbol), label], className="card-label"), html.H2(main), html.P(note)],
                        className=f"card {style}")


def line_chart(groups):
    fig = go.Figure()
    for group in (ADAPT, NON):
        hourly = groups[group]["hourly"]
        hours = sorted(hourly)
        fig.add_scatter(name=SIGNAL_NAMES[group], x=hours, y=[hourly[h] for h in hours], mode="lines+markers",
                        line=dict(color=COLOURS[group], width=2.5, dash="solid" if group == ADAPT else "dash"),
                        marker=dict(size=6, symbol="circle" if group == ADAPT else "diamond"),
                        hovertemplate="%{y:.1f}% of hours were busy<extra>%{fullData.name}</extra>")
    for start, end in [(7, 10), (16, 20)]:
        fig.add_vrect(x0=start-.5, x1=end-.5, fillcolor="#eff4ef", opacity=.6, line_width=0, layer="below")
    fig.update_layout(template="none", paper_bgcolor="#ffffff", plot_bgcolor="#ffffff",
                      font=dict(color="#747b78", family="Inter, Arial"), margin=dict(l=42, r=16, t=12, b=33),
                      height=275, hovermode="x unified", showlegend=False,
                      xaxis=dict(dtick=1, tickformat="02d", title=None, fixedrange=True),
                      yaxis=dict(rangemode="tozero", gridcolor="#eef0ee", ticksuffix="%", fixedrange=True))
    return fig


def ranked_units(g, cohort):
    if cohort != "All":
        return g[cohort]["ranked"]
    return sorted(g[NON]["ranked"]+g[ADAPT]["ranked"],key=lambda s:(-s["ratio"],-s["peak"],s["name"]))


def bar(value, maximum, color):
    """Draw a zero-based bar. The adjacent text carries the accessible value."""
    return html.Span(html.I(style={"width": f"{100 * value / maximum:.3f}%", "background": color}),
                     className="value-track", **{"aria-hidden": "true"})


def ranking(sites, show_all):
    if not sites:
        return html.P("No locations have comparable rush and off-peak readings.")
    rows = []
    for number, site in enumerate(sites if show_all else sites[:5], 1):
        group = site["group"]
        label = "Adaptive signals" if group == ADAPT else "Survey candidate"
        ids = ", ".join(sorted(site["ids"], key=int))
        rows.append(html.Li([
            html.Span(str(number), className="rank-number"),
            html.Div([
                html.Details([html.Summary(site["name"]),
                              html.Small(f"Camera IDs {ids} · {site['count']:,} hourly readings")]),
                html.Span(label, className="group-tag " + ("group-adaptive" if group == ADAPT else "group-other"))
            ], className="rank-location"),
            html.Div([
                html.Div([bar(site[key], 100, color), html.Span(percent(site[key]), title=period)],
                         **{"aria-label": f"{period}: {percent(site[key])}"})
                for key, period, color in [("peak", "Rush hour", "#336e9b"), ("off", "Off-peak", "#bdcbd3")]
            ], className="rank-bars"),
            html.Strong(ratio(site["ratio"]), className="rank-ratio", title="Rush-hour share divided by off-peak share")
        ]))
    return html.Div([
        html.Div([html.Span("Location"), html.Span("Share of hours busy"), html.Span("Rush ÷ off-peak")], className="rank-columns"),
        html.Ol(rows, className="rank-visual")], className="rank-board")


def guide_topic(title, *parts):
    return html.Details([html.Summary(title), *[html.P(part) for part in parts]], className="guide-topic")


method = html.Section([
    html.P(id="method-district-scope"),
    html.H2("Two numbers used throughout the dashboard"),
    html.Div([
        html.Article([html.H3("Busy hours"), html.Strong("4 in 10"),
            html.Div([html.I(className="busy" if i < 4 else "") for i in range(10)],
                     className="guide-hours", **{"aria-hidden": "true"}),
            html.P("Example: 4 moderate or heavy hours out of 10 rated hours = 40% busy.")]),
        html.Article([html.H3("Rush-to-off-peak ratio"),html.Strong("2×"),
            html.P("Example: 40% busy at rush hour ÷ 20% busy off-peak."),
            html.Small("Rush hour in Bangkok: 07:00–09:59 and 16:00–19:59.")])
    ], className="guide-examples"),
    guide_topic("Which cameras and signals are included?",
        f"Of {len(INVENTORY) + len(INVALID_CAMERAS)} cameras, {len(INVENTORY)} have usable views. The map shows these cameras. Signal comparisons use cameras within 500 m of a mapped traffic light.",
        "Adaptive lights adjust their timing to traffic. Cameras assigned to these intersections form one group. The other group contains cameras near signals with no assigned adaptive intersection."),
    guide_topic("Which locations should be investigated first?",
        "Where to investigate gives equal weight to three measurements: how often traffic is busy in dry weather, how much the busy share rises in rain, and the number of nearby reports about jams or traffic-light faults or timing.",
        f"A location needs dry readings and at least {investigation_data.MIN_RAIN_HOURS} matched rainy camera-hours on {investigation_data.MIN_RAIN_DATES} dates. Each measurement is scaled against the highest eligible value. Selecting a single date shows that day’s evidence alongside the full-week priority score."),
    guide_topic("How are rush-hour ratios ranked in Traffic patterns?",
        "Each location’s rush-hour busy share is divided by its off-peak busy share. A small off-peak share can produce a large ratio. The bars show both percentages on the same 0–100% scale.",
        "A camera needs readings in both periods. When an intersection has several eligible cameras, each has equal weight. Cameras without a named intersection are ranked individually. Locations with a zero off-peak share have no defined ratio."),
    guide_topic("How are signal groups compared?",
        "For each time of day, the hourly chart averages each camera’s busy share with equal weight. The group comparison uses the middle camera ratio (the median). The percentage difference is relative to other signal locations."),
    guide_topic("How is rain compared with dry weather?",
        "Each rainy hour is compared with the same camera and clock hour on dry weekdays or dry weekends, matching the rainy day type. Each camera has equal weight.",
        "The Overview’s rainfall score is Pearson’s correlation between hourly rain and the busy-hour indicator. Positive values mean busier hours tended to be wetter, negative values mean drier. Values near zero indicate little linear relationship. Each group shows its middle camera score, using cameras with at least three paired readings and variation in both measures."),
    guide_topic("How are complaints matched?",
        "Each report is linked to the nearest usable camera within 500 m. Citywide totals also include reports beyond this distance. The repeated-text filter removes later word-for-word copies."),
    guide_topic("Data sources and limits",
        f"The traffic file supplies Low, Medium and High ratings. {MISSING_CLASS:,} hourly records for usable cameras lack a valid rating. {len(TRAFFIC_IDS - INVENTORY.keys() - INVALID_CAMERAS.keys())} traffic camera IDs have no inventory record. Blank ratings are excluded.",
        ["Districts use ",html.A("Bangkok district boundaries",href="https://github.com/pcrete/gsvloader-demo/blob/master/geojson/Bangkok-districts.geojson"),". Rain is measured at the gauge linked to each camera. One week of observations can guide a field visit. Establishing the cause of a change requires further evidence."])
], id="method-page", className="panel method", hidden=True)

PAGES = [
    ("/", "Overview", "overview"), ("/traffic", "Traffic patterns", "pulse"), ("/map", "Camera map", "map"),
    ("/rainfall", "Rainfall analysis", "rain"),
    ("/complaints", "Citizen complaints", "flag"), ("/methodology", "Methodology", "book")
]
PAGE_TITLES = {url: title for url, title, _ in PAGES}


def dashboard_path(path):
    path = (path or "/").rstrip("/") or "/"
    return path if path in PAGE_TITLES or path == "/investigate" else "/"


def camera_coverage(districts=()):
    cameras = district_cameras(districts)
    invalid = sum(not districts or CAMERA_DISTRICTS.get(cam, "Unassigned") in districts for cam in INVALID_CAMERAS)
    total = len(cameras) + invalid
    near = sum(INVENTORY[c]["signal_area"] for c in cameras)
    matched = len(cameras & CAMERAS.keys())
    sites = len({CAMERAS[c][0] for c in cameras & CAMERAS.keys()})
    groups = [
        ("matched", matched, "At adaptive signals"),
        ("pending", near - matched, "Near other signals"),
        ("outside", len(cameras) - near, "Outside signal areas"),
        ("invalid", invalid, "Unsuitable view")
    ]
    return html.Section([
        html.Div([html.H2("Camera coverage"),
                  html.Div([html.Strong(near),html.Span(f"of {total} cameras")],className="scope-number"),
                  html.P("Usable cameras within 500 m of a traffic signal"),
                  html.Small(f"{sites} named adaptive intersections"),
                  dcc.Link("Explore camera map →", href="/map", className="overview-action")],className="scope-main"),
        html.Button(["Camera breakdown", html.Span(className="menu-chevron", **{"aria-hidden": "true"})],
                    id="coverage-toggle", type="button",
                    **{"aria-expanded": "false", "aria-controls": "camera-breakdown"}),
        html.Figure([
            html.Div([html.Div([html.I(className=key) for key,n,_ in groups for _ in range(n)],
                               className="camera-matrix",**{"aria-hidden":"true"}),
                      html.Small("1 square = 1 camera")], className="coverage-grid-key"),
            html.Figcaption(html.Ul([html.Li([html.I(className=key),html.B(n),html.Span(label)])
                                     for key,n,label in groups]))
        ], id="camera-breakdown", className="camera-figure")
    ],className="coverage-hero")


def overview_layout():
    return html.Div([
        html.Div(camera_coverage(), id="overview-coverage"),
        html.Section([
            html.Article([html.H3("Where to investigate"), html.Div(id="summary")],className="panel survey-mini"),
            html.Article([html.H3("Rush hour vs. off-peak"),html.Div(id="ratio-compare"),
                          html.Div(id="rain-result")],className="panel comparison-mini"),
            html.Article([html.H3("Cameras with the most reports"),html.P("Assigned to the nearest camera within 500 m."),html.Div(id="complaint-rank"),
                          dcc.Link("View complaints →", href="/complaints", className="overview-action")],className="panel complaint-mini")
        ],className="sketch-overview"),
        html.Section([
            html.Div([html.Div([html.H2("When is traffic busiest?"),
                               html.P("Share of hours with moderate or heavy traffic. Each camera counts equally.")]),
                      html.Div([html.Span(SIGNAL_NAMES[g],className="key "+("mint" if g==ADAPT else "gold")) for g in (ADAPT,NON)],className="legend")],className="panelhead"),
            dcc.Graph(id="profile",config={"displayModeBar":False,"responsive":True},style={"height":"275px"}),
            html.Div([html.Span("Bangkok time · shaded areas mark rush hours"),
                      dcc.Link("Explore traffic patterns →", href="/traffic", className="overview-action")],
                     className="chartfoot"),
            html.Details([html.Summary("View hourly percentages"), html.Div(id="overview-hour-table")],
                         className="overview-hour-values")
        ],className="chart")
    ],id="overview-page")


app.clientside_callback("function() { return []; }", Output("districts", "value"),
                        Input("all-districts", "n_clicks"), prevent_initial_call=True)


@app.callback(Output("overview-coverage","children"), Output("method-district-scope","children"),
              Input("districts","value"), Input("day","data"))
def location_coverage(districts, day):
    scope = (f"Current selection · {len(district_cameras(districts))} usable cameras · "
             f"{len(complaints.reports_on_day(active_reports(False, districts), day)):,} reports · {day}.")
    return camera_coverage(districts), scope


def study_date_marks(dates):
    tick_format = "%d" if len({(d.year, d.month) for d in dates}) <= 1 else "%d %b"
    return {0: "All", **{i: d.strftime(tick_format) for i, d in enumerate(dates, 1)}}


def study_date_filter():
    return html.Div([
        dcc.Store(id="day", data="All days"),
        html.Fieldset([
            html.Legend([html.Span("Day type"), html.Button("Reset", id="study-reset", type="button",
                                                           disabled=True, title="Show all study dates",
                                                           **{"aria-label": "Reset both date filters"})]),
            dcc.RadioItems(list(DAY_PRESETS), "All days", id="study-day-type", className="segments",
                           inline=True)
        ], className="study-day-types"),
        html.Fieldset([
            html.Legend([html.Span("Study date"), html.Output(study_period, id="study-date-readout",
                                                              **{"aria-live": "polite"})]),
            dcc.Slider(id="study-date-slider", min=0, max=len(study_dates), step=1, value=0,
                       marks=study_date_marks(study_dates), included=False,
                       allow_direct_input=False, updatemode="mouseup")
        ], className="study-date-track")
    ], id="day-filter", className="study-date-picker")


app.layout = html.Div([
    dcc.Location(id="location-url", refresh=False),
    html.A("Skip to content", href="#page-title", className="skip-content"),
    html.Aside([
        html.Div([html.Span([html.I(), html.I(), html.I()], className="signal"),
                  html.Div([html.Strong("Bangkok Traffic"), html.Small("Traffic, rain & reports")])], className="brand"),
        html.Button(["Pages", html.Span(className="menu-chevron", **{"aria-hidden": "true"})],
                    id="mobile-pages", type="button", **{"aria-controls": "dashboard-nav", "aria-expanded": "false"}),
        html.Small("Analytics",className="nav-heading"),
        html.Nav([dcc.Link([icon(symbol), title], href=path, id="nav-"+symbol, className="nav-link")
                  for path, title, symbol in PAGES], id="dashboard-nav", **{"aria-label": "Dashboard navigation"})
    ], className="sidebar"),
    html.Main([
        html.Header([
            html.H1(id="page-title", children="Overview", tabIndex=-1),
            html.Div([
                study_date_filter(),
                html.Div(study_map.date_filter(), id="map-header-days", hidden=True),
                html.Div([
                    html.Div([html.Label("Districts", htmlFor="districts"),
                              html.Button("All districts", id="all-districts", type="button",
                                          title="Show data from every district")], className="district-label"),
                    dcc.Dropdown(DISTRICT_NAMES, [], id="districts", multi=True,
                                 placeholder="All districts", persistence=True, persistence_type="session")
                ], className="district-picker")
            ], className="header-controls")
        ], className="topbar"),
        html.Div([
        overview_layout(),
        patterns.layout(),
        complaints.filters(),
        study_map.layout(default_reports),
        rain_impact.layout(),
        complaints.layout(), investigation_view.layout(), method, html.Footer(id="coverage")
        ], className="workspace")
    ], className="main-column")
])


@app.callback(Output("study-date-slider", "max"), Output("study-date-slider", "marks"),
              Output("study-date-slider", "value"), Input("study-day-type", "value"),
              prevent_initial_call=True)
def reset_study_date(preset):
    dates = dates_by_preset[preset]
    return len(dates), study_date_marks(dates), 0


@app.callback(Output("day", "data"), Output("study-date-readout", "children"), Output("study-reset", "disabled"),
              Input("study-day-type", "value"), Input("study-date-slider", "value"))
def select_study_date(preset, index):
    dates = dates_by_preset[preset]
    if index and 1 <= index <= len(dates):
        chosen = dates[index - 1]
        return chosen.isoformat(), chosen.strftime("%a, %d %b %Y"), False
    if preset == "All days":
        return preset, study_period, True
    if dates and (dates[0].year, dates[0].month) == (dates[-1].year, dates[-1].month):
        return preset, f"{len(dates)} dates · {dates[0]:%b %Y}", False
    return preset, f"{len(dates)} dates", False


app.clientside_callback(
    ClientsideFunction(namespace="dashboardNavigation", function_name="resetDates"),
    Input("study-reset", "n_clicks"), State("study-day-type", "value"), prevent_initial_call=True)

app.clientside_callback(
    ClientsideFunction(namespace="dashboardNavigation", function_name="markPage"),
    Input("page-title", "children"))


@app.callback(Output("overview-page", "hidden"), Output("map-page", "hidden"),
              Output("report-filters", "hidden"),
              Output("traffic-page", "hidden"),
              Output("rain-page", "hidden"), Output("method-page", "hidden"),
              Output("citizen-page","hidden"), Output("investigation-page", "hidden"), Output("day-filter", "hidden"), Output("map-header-days", "hidden"), Output("coverage", "hidden"), Output("page-title", "children"),
              *[Output("nav-"+symbol, "className") for _, _, symbol in PAGES],
              Input("location-url", "pathname"))
def navigate(path):
    path = dashboard_path(path)
    titles = PAGE_TITLES
    detail = path == "/investigate"
    on_map = path == "/map"
    active_page = path
    return (path != "/", not on_map, path not in ("/complaints", "/map"),
            path != "/traffic", path != "/rainfall",
            path != "/methodology", path != "/complaints", not detail, on_map, not on_map,
            detail or on_map or path in ("/methodology", "/rainfall", "/complaints", "/traffic"),
            "Field investigations" if detail else titles[active_page],
            *["nav-link current" if active_page == url or (detail and url == "/") else "nav-link" for url in titles])


@app.callback(Output("map-site", "options"), Output("map-site", "value"),
              Input("map-group", "value"), Input("districts", "value"), Input("location-url", "search"),
              Input("location-url", "pathname"), State("map-site", "value"), State("day","data"))
def available_locations(group, district, search, path, location, study_day):
    options = study_map.location_options(group,district)
    if path == "/map" and search and ctx.triggered_id in (None, "location-url"):
        query = parse_qs(search.lstrip("?"))
        target = query.get("location", [None])[0]
        reports_link = query.get("reports") == ["1"]
        if reports_link:
            set_props("map-complaint-toggle", {"value":["Complaint locations"]})
            set_props("map-report-topic", {"value":"All topics"})
            if not target:
                target = study_map.ALL
                options = study_map.location_options("All", district)
                set_props("map-group", {"value":"All"})
        if target and target not in {o["value"] for o in options}:
            all_options = study_map.location_options("All", district)
            if target in {o["value"] for o in all_options}:
                set_props("map-group", {"value": "All"})
                options = all_options
        if target in {o["value"] for o in options}:
            location = target
            set_props("map-layer", {"value": study_map.TRAFFIC})
            dates = [d.isoformat() for d in study_map.DAYS]
            day = query.get("date", [study_day if reports_link else None])[0]
            hour = query.get("hour", [""])[0]
            preset = day if day in DAY_PRESETS else "All days"
            set_props("map-days", {"value": "Date range" if day in dates else preset})
            custom_hour = day in dates and hour in {str(h) for h in study_map.HOURS}
            set_props("map-period", {"value": study_map.CUSTOM if custom_hour else study_map.ALL_HOURS})
            if day in dates:
                idx = dates.index(day)
                set_props("map-date-window", {"value": [idx, idx]})
            if custom_hour:
                set_props("map-hour-window", {"value": [int(hour), int(hour)]})
    return options, location if any(o["value"] == location for o in options) else study_map.ALL


@app.callback(Output("tp-site", "options"), Output("tp-site", "value"),
              Input("tp-group", "value"), Input("districts","value"), State("tp-site", "value"))
def traffic_locations(group, districts, location):
    options = patterns.locations(group, district_cameras(districts))
    return options, location if any(o["value"] == location for o in options) else patterns.ALL


@app.callback(Output("tp-hourly", "figure"), Output("tp-peak", "children"), Output("tp-heat", "children"),
              Output("tp-sample", "children"), Output("tp-scope", "data"),
              Input("location-url", "pathname"), Input("day", "data"), Input("tp-group", "value"),
              Input("tp-site", "value"), Input("districts", "value"))
def traffic_charts(path, day, group, location, districts):
    if (path or "").rstrip("/") != "/traffic":
        return (no_update,) * 5
    scope = [day, group, location, sorted(districts or [])]
    rows = patterns.observations(day, group, location, district_cameras(districts))
    fig, peak = patterns.hourly_chart(rows)
    cameras = len({cam for cam, _, _ in rows})
    sample = f"{cameras} rated camera{'s' if cameras != 1 else ''} · {len(rows):,} camera-hours"
    return fig, peak, patterns.heatmap(rows, day, scope), sample, scope


slot_ids = {"type":"tp-slot", "stamp":ALL}


@app.callback(Output("tp-ranking-title", "children"), Output("tp-ranking-period", "children"),
              Output("tp-ranking", "children"), Output("tp-clear", "hidden"), Output(slot_ids, "aria-pressed"),
              Input("tp-scope", "data"), Input(slot_ids, "n_clicks_timestamp"), Input("tp-clear", "n_clicks_timestamp"),
              State(slot_ids, "id"))
def traffic_ranking(scope, times, cleared, ids):
    if not scope:
        return no_update, no_update, no_update, True, ["false"] * len(ids)
    day, group, location, districts = scope
    latest, stamp = max(((ts or -1, item["stamp"]) for ts, item in zip(times, ids)), default=(-1, None))
    selected = stamp if latest > (cleared or -1) else None
    cameras = district_cameras(districts)
    rows = patterns.observations(day, group, location, cameras)
    named = any(cam in cameras and c["site"] and group in (patterns.ALL, c["group"]) and location in (patterns.ALL, "site/" + c["site"])
                for cam,c in patterns.SITES.items())
    title, period, bars = patterns.ranking(rows, datetime.fromisoformat(selected) if selected else None, day, named)
    return title, period, bars, selected is None, ["true" if item["stamp"] == selected else "false" for item in ids]


app.clientside_callback(
    ClientsideFunction(namespace="mapFilters", function_name="summarize"),
    Output("map-date-range", "hidden"), Output("map-hour-range", "hidden"),
    Output("map-date-summary", "children"), Output("map-hour-summary", "children"),
    Output("map-date-hint", "children"), Output("map-hour-hint", "children"),
    Output("map-hour-swap", "hidden"), Output("map-selected-hours", "data"),
    Input("map-days", "value"), Input("map-period", "value"),
    Input("map-date-window", "value"), Input("map-hour-window", "value"), Input("map-hour-swap", "n_clicks"),
    State("map-study-dates", "data"), State("map-hour-window", "min"), State("map-hour-window", "max"))

app.clientside_callback(
    ClientsideFunction(namespace="mapFilters", function_name="hourReadout"),
    Output("map-hour-readout", "children"),
    Input("map-hour-window", "drag_value"), Input("map-hour-window", "value"),
    Input("map-days", "value"), Input("map-date-window", "value"), Input("map-hour-swap", "n_clicks"))


@app.callback(Output("map-data", "data"), Output("map-status", "children"), Output("map-detail", "children"), Output("map-complaint-note","children"),
              Input("map-site", "value"), Input("map-group", "value"), Input("map-date-window", "value"),
              Input("map-selected-hours", "data"),
              Input("map-layer", "value"), Input("location-url", "pathname"),
              Input("districts","value"), Input("report-repeat","value"), Input("map-complaint-toggle","value"),
              Input("map-days","value"), Input("map-period","value"), Input("map-report-topic","value"))
def refresh_map(location, group, date_window, hours, layer, view, district, exclude_repeats, toggle, days, period, report_topic):
    if (view or "/").rstrip("/") != "/map":
        return no_update, no_update, no_update, no_update
    reports = active_reports(exclude_repeats)
    start_date, end_date = (study_map.DAYS[i].isoformat() for i in date_window)
    start_hour, end_hour = hours
    payload, status, rows = study_map.render(location, group, start_date, start_hour, end_date, end_hour, layer, default_rain, district, reports, bool(toggle), days, period, report_topic)
    detail = html.Details([html.Summary(f"Readings by camera ({len(rows)})"),
                           table(["Camera", "Location", "Nearby signals", "Busy hours (%)", "Average hourly rain", "Heavy traffic hours (%)"], rows)],
                          open=location != study_map.ALL)
    count = len(payload["complaints"])
    report_hours = "24 hours per day" if period == study_map.ALL_HOURS else "selected camera hours"
    note = f"{count:,} {'report' if count == 1 else 'reports'} · {report_hours}" if toggle else ""
    if toggle:
        payload["topicColors"] = complaints.COLORS
    return payload, status, detail, note


app.clientside_callback(ClientsideFunction(namespace="cameraMap", function_name="draw"),
                        Output("map-rendered", "children"), Input("map-data", "data"))


def active_reports(exclude, districts=()):
    return [r for r in default_reports if not (exclude and r["repeat"]) and
            (not districts or r["district"] in districts)]


@app.callback(Output("report-hours","children"), Output("report-hour-summary","children"),
              Input("report-repeat","value"), Input("day","data"),
              Input("report-hour-cat","value"), Input("location-url","pathname"), Input("districts", "value"))
def complaint_hours(exclude_repeats, day, topics, path, districts):
    if (path or "/").rstrip("/") != "/complaints":
        return no_update, no_update
    return complaints.hourly_chart(active_reports(exclude_repeats, districts), day, topics)


@app.callback(*[Output(k, "children") for k in ("citizen-kpis", "district-reports", "report-types", "report-topic-rows",
                                                "report-case-rows", "report-case-count")],
              Output("report-case-page", "options"), Output("report-case-page", "value"),
              Input("report-repeat", "value"), Input("day", "data"),
              Input("report-case-filter", "value"), Input("report-case-topic", "value"),
              Input("report-case-page", "value"), Input("location-url", "pathname"), Input("districts", "value"))
def citizen_reports(exclude_repeats, day, status_filter, topic_filter, page, path, districts):
    if (path or "/").rstrip("/") != "/complaints":
        return (no_update,) * 8
    page = page if ctx.triggered_id == "report-case-page" else 1
    result = complaints.render(active_reports(exclude_repeats, districts), day, status_filter, topic_filter, page)
    if ctx.triggered_id in ("report-case-page", "report-case-topic", "report-case-filter"):
        return (no_update,) * 4 + result[4:]
    return result


@app.callback(Output("summary", "children"), Input("day", "data"), Input("location-url", "search"),
              Input("location-url", "pathname"), Input("districts", "value"))
def review_priorities(day, search, path, districts):
    if dashboard_path(path) != "/":
        return no_update
    mode = investigation_view.ranking_mode(search)
    return investigation_view.shortlist(investigation_results(day, tuple(sorted(districts or [])))[0], mode, day, weekly_reference(day, mode, tuple(sorted(districts or []))))


@app.callback(Output("profile", "figure"), Output("coverage", "children"),
              Output("complaint-rank","children"),Output("ratio-compare","children"),
              Output("overview-hour-table", "children"),
              Input("day", "data"), Input("report-repeat", "value"), Input("location-url", "pathname"), Input("districts", "value"))
def refresh(day, exclude_repeats, path, districts):
    if dashboard_path(path) != "/":
        return (no_update,) * 5
    cameras = district_cameras(districts)
    reports = active_reports(exclude_repeats, districts)
    g = overview(day, cameras)
    counts=Counter(r["cam"] for r in (reports or []) if r["cam"] in cameras and selected_day(datetime.fromisoformat(r["time"]),day))
    reported = sorted(counts.items(), key=lambda item: (-item[1],int(item[0])))[:3]
    report_list = html.Ol([html.Li([
        html.Div([html.Strong(INVENTORY[cam]["name"]),html.B(str(n), title="Reports within 500 m")], className="overview-row-head"),
        bar(n, reported[0][1], "#5580a1"),
        html.Small(f"Camera #{cam}")
    ]) for cam,n in reported]) if reported else html.P("No nearby reports on these days.")
    adaptive = g[ADAPT]["camera_median"]
    other = g[NON]["camera_median"]
    if adaptive is None or other is None:
        difference = "Too few comparable camera readings."
    elif other == 0:
        difference = "The comparison group has a zero median ratio."
    else:
        delta = 100 * (adaptive / other - 1)
        direction = "lower" if delta < 0 else "higher"
        difference = (f"The ratio is {abs(delta):.1f}% {direction} near adaptive signals."
                      if abs(delta) >= 0.05 else "The two median ratios differ by less than 0.1%.")
    compare = html.Div([
        html.Small("Median camera ratio · 1× means no difference."),
        html.Div([html.Div([html.Span(SIGNAL_NAMES[group]), html.Strong(ratio(value))])
                  for group, value in [(ADAPT, adaptive), (NON, other)]], className="ratio-pair"),
        html.Span(difference, className="ratio-change")
    ])
    hours = sorted(set(g[ADAPT]["hourly"]) | set(g[NON]["hourly"]))
    hourly_values = table(["Hour", SIGNAL_NAMES[ADAPT], SIGNAL_NAMES[NON]],
                         [[f"{h:02d}:00", percent(g[ADAPT]["hourly"].get(h)),
                           percent(g[NON]["hourly"].get(h))] for h in hours])
    count=sum(c["count"] for c in g.values())
    footer=f"{len(cameras)} usable cameras · {count:,} hourly traffic ratings near signals on the selected days"
    return line_chart(g),footer,report_list,compare,hourly_values


@app.callback(Output("case-evidence", "children"), Output("case-scope", "children"),
              Output("case-hour-panel", "hidden"), Output("case-camera", "options"), Output("case-camera", "value"),
              Input("location-url", "pathname"), Input("location-url", "search"), Input("day", "data"),
              Input("districts", "value"), State("case-camera", "value"))
def investigation_page(path, search, day, districts, camera):
    if (path or "").rstrip("/") != "/investigate":
        return (no_update,) * 5
    key = investigation_view.selected_case(search)
    districts = tuple(sorted(districts or []))
    cases, funnel = investigation_results(day, districts)
    mode = investigation_view.ranking_mode(search)
    week = weekly_reference(day, mode, districts)
    if key and key not in cases:
        return html.Div([html.P("This location is outside the selected districts."), dcc.Link("Browse locations in these districts →", href="/investigate")]), None, True, [], None
    if not key:
        return investigation_view.directory(cases, mode, day, week), None, True, [], None
    cameras = cases[key]["cameras"]
    options = [{"label": f"#{cam}", "value": cam} for cam in cameras]
    if camera not in cameras:
        preferred = investigation_data.CASES[key]["preferred_camera"]
        camera = preferred if preferred in cameras else next(iter(cameras), None)
    return (investigation_view.evidence(key, cases[key], day, mode, week[key] if week is not None else None), investigation_view.scope(funnel, day),
            False, options, camera)


@app.callback(Output("case-date", "options"), Output("case-date", "value"),
              Input("case-camera", "value"), Input("day", "data"), Input("location-url", "search"),
              Input("location-url", "pathname"), Input("districts", "value"))
def investigation_dates(camera, day, search, path, districts):
    if (path or "").rstrip("/") != "/investigate":
        return no_update, no_update
    key = investigation_view.selected_case(search)
    if not key or camera not in district_cameras(districts) or camera not in investigation_data.CASES[key]["cameras"]:
        return [], None
    records = investigation_results(day, tuple(sorted(districts or [])))[0][key]["reports"]
    return investigation_view.date_options(key, camera, day, records, default_rain["readings"])


@app.callback(Output("case-timeline", "children"), Input("case-camera", "value"),
              Input("case-date", "value"), Input("day", "data"),
              Input("location-url", "search"), Input("location-url", "pathname"), Input("districts", "value"))
def investigation_chart(camera, date_iso, day, search, path, districts):
    if (path or "").rstrip("/") != "/investigate":
        return no_update
    key = investigation_view.selected_case(search)
    if not key or camera not in district_cameras(districts) or camera not in investigation_data.CASES[key]["cameras"]:
        return None
    if date_iso not in investigation_data.dates(day, camera):
        return html.P("No camera date selected for these days.")
    records = investigation_results(day, tuple(sorted(districts or [])))[0][key]["reports"]
    return investigation_timeline.render(camera, date_iso, default_rain["readings"], records)


@app.callback(Output("ranking", "children"), Output("rank-caption", "children"),
              Input("tp-scope", "data"), Input("show-all", "value"))
def refresh_ranking(scope, show_all):
    if not scope:
        return no_update, no_update
    day, group, location, districts = scope
    sites = ranked_units(overview(day, district_cameras(districts)), group)
    if location != patterns.ALL:
        sites = [s for s in sites if patterns.location_id(s["ids"][0]) == location]
    count = len(sites)
    shown = count if show_all else min(5, count)
    caption = f"{shown} of {count} locations · highest ratio first"
    return ranking(sites, show_all), caption


@server.get("/map/reports", strict_slashes=False)
def old_report_map():
    return redirect("/map?reports=1")


@server.get("/rankings", strict_slashes=False)
def old_ranking_page():
    return redirect("/traffic#rank-page")


@server.get("/rain-template.csv")
def rain_template():
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["camera_id", "hour_start", "rainfall_mm"])
    for cam, stamp in sorted(SIGNAL_TRAFFIC, key=lambda key: (int(key[0]), key[1])):
        writer.writerow([cam, stamp.isoformat(), ""])
    return Response(stream.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="rainfall-template.csv"'})


@app.callback(Output("rain-summary", "children"), Output("rain-details", "children"), Output("rain-method", "children"),
              Input("day", "data"), Input("rain-group", "value"), Input("location-url", "pathname"), Input("districts", "value"))
def rainfall(day, selected_group, path, districts):
    if dashboard_path(path) != "/rainfall":
        return no_update, no_update, no_update
    upload = district_rain(tuple(sorted(districts or [])))
    groups = rain_impact.GROUPS if selected_group == rain_impact.ALL else (selected_group,)
    results = rain_impact.compute(day, (upload or {}).get("readings", {}))
    return rain_impact.render(results, groups, upload, day)


@app.callback(Output("rain-trend", "figure"), Input("day", "data"), Input("rain-group", "value"),
              Input("rain-interval", "value"), Input("location-url", "pathname"), Input("districts", "value"))
def rainfall_trend(day, selected_group, interval, path, districts):
    if dashboard_path(path) != "/rainfall":
        return no_update
    groups = rain_impact.GROUPS if selected_group == rain_impact.ALL else (selected_group,)
    return rain_impact.trend_figure(day, groups, district_rain(tuple(sorted(districts or []))), interval, district_cameras(districts))


@app.callback(Output("rain-result", "children"), Input("day", "data"), Input("location-url", "pathname"), Input("districts", "value"))
def rainfall_preview(day, path, districts):
    if dashboard_path(path) != "/":
        return no_update
    upload = district_rain(tuple(sorted(districts or [])))
    samples = defaultdict(list)
    for stamp, values in (upload or {}).get("readings", {}).items():
        t=datetime.fromisoformat(stamp)
        if selected_day(t,day):
            for cam,mm in values.items():
                rc=SIGNAL_TRAFFIC.get((cam,t))
                if rc is not None:
                    samples[cam].append((mm,rc))
    coefficients=defaultdict(list)
    for cam, observations in samples.items():
        rain,indicator=zip(*observations)
        if len(rain)>=3 and len(set(rain))>1 and len(set(indicator))>1:
            coefficients[INVENTORY[cam]["group"]].append(correlation(rain,indicator))
    scores = []
    for group in rain_impact.GROUPS:
        vals = coefficients[group]
        value = f"{median(vals):+.2f} · {len(vals)} cameras" if vals else "Insufficient data"
        scores.append(html.Div([html.Span(SIGNAL_NAMES[group]),html.Strong(value)],className="weather-preview"))
    preview = [html.Details([html.Summary("Rainfall correlation"), *scores,
                            html.Small("Near zero = little link. Positive = busier when wetter. Negative = busier when drier.")],
                           className="compact-help"), dcc.Link("Compare rain and dry hours →",href="/rainfall")]
    return preview


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8050, debug=False)
