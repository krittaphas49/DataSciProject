"""Traffic classes by hour, with a day/hour drill-down to observed locations."""
from collections import Counter, defaultdict
from bisect import bisect_right
from datetime import date, datetime
from functools import lru_cache
from statistics import mean
from urllib.parse import urlencode

import plotly.graph_objects as go
from dash import dcc, html

from analysis import ADAPT, INVENTORY, NON, SIGNAL_TRAFFIC, selected_day
from study_map import DAYS, HOURS
from signal_labels import signal_badge

ALL = "All"
CLASSES = [("Busy", "Busy traffic", "#bb5737"), ("Light", "Light traffic", "#a9cdbb")]
# Fixed bins also let the key distinguish an observed zero from a missing rating.
HEAT_KEY = [("0%", "#eef3ef"), ("1–9%", "#fbe7cc"), ("10–19%", "#f4c28b"),
            ("20–29%", "#e78a60"), ("30–49%", "#b94d3a"), ("50–100%", "#852e35")]
SITES = {k: c for k, c in INVENTORY.items() if c["signal_area"]}


def location_id(cam):
    site = SITES[cam]["site"]
    return "site/" + site if site else cam


def location_name(key):
    return key[5:] if key.startswith("site/") else f"{SITES[key]['name']} · #{key}"


def locations(group, camera_ids=None):
    keys = {location_id(cam) for cam, c in SITES.items() if group in (ALL, c["group"]) and (camera_ids is None or cam in camera_ids)}
    return [{"label": "All locations", "value": ALL}] + [
        {"label": location_name(key), "value": key}
        for key in sorted(keys, key=lambda k: (not k.startswith("site/"), location_name(k)))]


@lru_cache(maxsize=20)
def observations(day, group, location, camera_ids=None):
    return [(cam, t, "Busy" if value else "Light") for (cam, t), value in SIGNAL_TRAFFIC.items()
            if (camera_ids is None or cam in camera_ids) and group in (ALL, SITES[cam]["group"])
            and (location == ALL or location_id(cam) == location) and selected_day(t, day)]


def layout():
    return html.Div([
        html.Section([
            html.Div([html.Label("Signal group", htmlFor="tp-group"),
                      dcc.Dropdown([{"label": "All signal-area cameras", "value": ALL},
                                    {"label": "Near adaptive signals", "value": ADAPT},
                                    {"label": "Other signal locations", "value": NON}], ALL,
                                   id="tp-group", clearable=False, searchable=False)]),
            html.Div([html.Label("Intersection or camera", htmlFor="tp-site"),
                      dcc.Dropdown(locations(ALL), ALL, id="tp-site", clearable=False)]),
            html.Div([html.Small(id="tp-sample"), html.A("Rush-hour ranking ↓", href="#rank-page")],
                     className="tp-filter-summary")
        ], className="tp-filters panel", **{"aria-label": "Traffic filters"}),
        html.Section([
            html.Div([html.Div([html.H2("Traffic by hour"), html.P("Share of rated hours, averaged across cameras. Busy includes moderate and heavy traffic.")]),
                      html.Div([html.Span([html.I(style={"background": color}), label]) for _, label, color in CLASSES],
                               className="tp-series-key")], className="tp-head"),
            dcc.Graph(id="tp-hourly", config={"displayModeBar": False, "responsive": True}, responsive=True,
                      style={"height": "245px"}),
            html.P(id="tp-peak", className="tp-peak")
        ], className="panel tp-profile"),
        html.Div([
            html.Section([html.H2("Busy traffic by day and hour"),
                          html.P("Select a cell to see which locations were busy at that time. Each cell shows the percentage of rated cameras with busy traffic."),
                          html.Div(id="tp-heat", className="tp-heat-scroll", tabIndex=0, role="region",
                                   **{"aria-label": "Traffic by date and hour"}),
                          html.Div([html.Span([html.I(style={"background": color}), label])
                                    for label, color in HEAT_KEY] + [html.Span([html.I(className="tp-no-data"), "No reading"])],
                                   className="tp-heat-key"),
                          html.Div([html.Small("Scroll across for more hours"), html.A("View ranked locations ↓", href="#tp-ranked-locations")],
                                   className="tp-heat-actions")], className="panel"),
            html.Section([
                html.H2(id="tp-ranking-title", children="Where is traffic busy most often?"),
                html.Div([html.Span(id="tp-ranking-period", role="status"),
                          html.Button("Clear selection", id="tp-clear", n_clicks_timestamp=-1, hidden=True)],
                         className="tp-rank-toolbar"),
                html.Div(id="tp-ranking")
            ], id="tp-ranked-locations", className="panel", tabIndex=-1)
        ], className="tp-lower"),
        html.Section([
            html.H2("Rush-hour location ranking"),
            html.P("Locations with the largest increase in busy hours relative to off-peak hours."),
            html.Div([html.Span(id="rank-caption"),
                      html.Div([html.Span("Rush hour", className="period-key rush"),
                                html.Span("Off-peak", className="period-key off")], className="legend")],
                     className="rank-toolbar"),
            html.Details([html.Summary("How to read the ranking"),
                          html.P("A rise from 20% busy off-peak to 40% at rush hour gives 2×. Rush hours are 07:00–09:59 and 16:00–19:59.")],
                         className="compact-help"),
            html.Div(id="ranking"), dcc.Checklist(["Show all rows"], [], id="show-all")
        ], id="rank-page", className="panel"),
        dcc.Store(id="tp-scope")
    ], id="traffic-page", hidden=True)


def hourly_chart(rows):
    by_hour = defaultdict(lambda: defaultdict(Counter))
    for cam, t, level in rows:
        by_hour[t.hour][cam][level] += 1
    fig = go.Figure()
    shares = {}
    for level, label, color in CLASSES:
        values = [100 * mean(c[level] / c.total() for c in by_hour[h].values()) if by_hour[h] else None
                  for h in HOURS]
        shares[level] = values
        fig.add_bar(name=label, x=HOURS, y=values, marker_color=color,
                    customdata=[len(by_hour[h]) for h in HOURS],
                    hovertemplate="%{x:02d}:00 · " + label + "<br>%{y:.1f}% · %{customdata} cameras<extra></extra>")
    fig.update_layout(template="none", barmode="stack", bargap=.24, showlegend=False,
                      paper_bgcolor="white", plot_bgcolor="white", font=dict(color="#56645c", family="Inter, Arial"),
                      margin=dict(l=43, r=8, t=12, b=45),
                      xaxis=dict(range=[HOURS[0]-.55, HOURS[-1]+.55], tickmode="array", tickvals=HOURS,
                                 ticktext=[f"{h:02d}" for h in HOURS], fixedrange=True,
                                 title=dict(text="Hour of day · Bangkok time", font=dict(size=11))),
                      yaxis=dict(range=[0,100], ticksuffix="%", dtick=25, gridcolor="#e6ece7", fixedrange=True))
    if not rows:
        fig.add_annotation(text="No rated hours for this selection", x=.5, y=.5, xref="paper", yref="paper", showarrow=False)
        return fig, ""
    busy_shares = shares["Busy"]
    peak = max(v for v in busy_shares if v is not None)
    peak_hours = [h for h, v in zip(HOURS, busy_shares) if v is not None and abs(v-peak)<1e-8]
    if peak == 0:
        return fig, "No busy hours were recorded in this selection."
    if len(peak_hours) > 3:
        return fig, f"Peak busy traffic share of {peak:.1f}% at {len(peak_hours)} times of day."
    times = " and ".join(f"{h:02d}:00" for h in peak_hours)
    return fig, f"Busy traffic was most frequent at {times} ({peak:.1f}% of rated hours)."


def heatmap(rows, day, scope):
    cells = defaultdict(Counter)
    for _, t, level in rows:
        cells[(t.date(), t.hour)][level] += 1
    head = html.Thead(html.Tr([html.Th("Date", scope="col")] +
                              [html.Th(f"{h:02d}", scope="col") for h in HOURS]))
    body = []
    for d in DAYS:
        if not selected_day(datetime.combine(d, datetime.min.time()), day):
            continue
        row = [html.Th(d.strftime("%a %d"), scope="row")]
        for h in HOURS:
            counts = cells[d, h]
            total = counts.total()
            if total:
                busy = counts["Busy"]
                pct = busy * 100 / total
                band = 0 if not busy else 1 + bisect_right((10, 20, 30, 50), round(pct))
                stamp = f"{d.isoformat()}T{h:02d}"
                title = f"{d:%a %d %b}, {h:02d}:00 · {busy} of {total} rated cameras recorded busy traffic ({pct:.1f}%)"
                cell = html.Button(f"{pct:.0f}", id={"type":"tp-slot", "stamp":stamp}, title=title,
                                   n_clicks_timestamp=-1, className="tp-cell" + (" dark" if band>=4 else ""),
                                   style={"background":HEAT_KEY[band][1]}, **{"aria-label":title, "aria-pressed":"false"})
            else:
                cell = html.Span("–", className="tp-cell tp-no-data", title="No rated cameras")
            row.append(html.Td(cell))
        body.append(html.Tr(row))
    return html.Table([head, html.Tbody(body)], key=str(scope), className="tp-grid",
                      **{"aria-label":"Percentage of rated cameras with busy traffic, by Bangkok date and hour"})


def ranking(rows, stamp, day, named):
    by_location = defaultdict(lambda: defaultdict(Counter))
    for cam, t, level in rows:
        if stamp and (t.date() != stamp.date() or t.hour != stamp.hour):
            continue
        key = location_id(cam)
        if not named or key.startswith("site/"):
            by_location[key][cam][level] += 1
    records = []
    for key, cameras in by_location.items():
        busy = sum(c["Busy"] for c in cameras.values())
        if busy:
            share = 100 * mean(c["Busy"]/c.total() for c in cameras.values())
            records.append((key, share, busy, sum(c.total() for c in cameras.values()), len(cameras)))
    records.sort(key=lambda row: (-row[1], -row[3], location_name(row[0])))
    noun = "intersections" if named else "camera locations"
    title = noun.capitalize() + " with the highest share of busy hours"
    period = stamp.strftime("%a %d %b · %H:00–%H:59") if stamp else (
        date.fromisoformat(day).strftime("%a %d %b") if day not in ("All days", "Weekdays", "Weekends") else day)
    if not records:
        return title, period, html.P(f"No busy hours at {noun} in this selection." if by_location else
                                     f"No rated {noun} in this selection.", className="tp-empty")
    bars = []
    for key, share, busy, total, cameras in records[:5]:
        query = {"location":key, "view":"busy"}
        if stamp:
            query.update(date=stamp.date().isoformat(), hour=stamp.hour)
        elif day not in ("All days", "Weekdays", "Weekends"):
            query["date"] = day
        label = location_name(key)
        bars.append(html.Li(dcc.Link([
            html.Div([html.Span([html.Strong(label), signal_badge(by_location[key])], className="signal-location"),
                      html.B(f"{share:.1f}%")], className="tp-rank-line"),
            html.Span(html.I(style={"width":f"{share:.3f}%"}), className="tp-track", **{"aria-hidden":"true"}),
            html.Small(f"{busy} of {total:,} camera-hours busy · {cameras} camera" + ("s" if cameras!=1 else "")),
            html.Span("Map →", className="tp-map-link")
        ], href="/map?" + urlencode(query), title=f"View {label} on the camera map")))
    note = "Named intersections · each camera has equal weight." if named else "Individual cameras without an assigned intersection."
    if stamp is None and day in ("Weekdays", "Weekends"):
        note += " Map links open the full study week."
    if len(records)>5 and records[4][1]==records[5][1]:
        note += " Ties use more rated hours, then name."
    return title, period, [html.Ol(bars, className="tp-bars"), html.Small(note, className="tp-rank-note")]
