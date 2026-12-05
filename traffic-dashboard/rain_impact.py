"""Descriptive wet/dry comparisons for signal-area cameras, matched by local hour."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import mean

import plotly.graph_objects as go
from dash import dcc, html

from analysis import ADAPT, NON, INVENTORY, SIGNAL_TRAFFIC

GROUPS = (ADAPT, NON)
ALL = "All signal groups"
STEP = timedelta(hours=1)
OFFSETS = tuple(range(-2, 5))


def layout():
    return html.Section([
        html.Div([
            html.Span("Signal locations", className="rv-filter-label"),
            dcc.RadioItems([{"label": label, "value": value} for label, value in [
                ("All", ALL), ("Near adaptive signals", ADAPT), ("Other signals", NON)]],
                ALL, id="rain-group", inline=True, className="segments"),
        ], className="rv-filter"),
        html.Div(id="rain-content"),
    ], id="rain-page", hidden=True)


@dataclass(frozen=True)
class Pair:
    cam: str
    stamp: datetime
    mm: float
    dry: float
    rain: float
    dry_hours: int = 0


def selected_day(t, day):
    return day == "All days" or (day == "Weekends") == (t.weekday() >= 5)


def rush(hour):
    return 7 <= hour < 10 or 16 <= hour < 20


def summarize(pairs):
    # Equal camera weights. Within a camera, each paired rainy hour has equal weight.
    cams = defaultdict(list)
    for p in pairs:
        cams[p.cam].append(p)
    if not cams:
        return dict(dry=None, rain=None, gap=None, count=0, hours=0, dates=0)
    dry = mean(mean(p.dry for p in ps) for ps in cams.values())
    rain = mean(mean(p.rain for p in ps) for ps in cams.values())
    return dict(dry=dry, rain=rain, gap=rain-dry, count=len(cams), hours=len(pairs),
                dates=len({p.stamp.date() for p in pairs}))


def compute(day, readings):
    weather = {}
    dry = defaultdict(dict)
    wet = []
    for stamp, values in readings.items():
        t = datetime.fromisoformat(stamp)
        for cam, mm in values.items():
            if mm is None or cam not in INVENTORY or not INVENTORY[cam]["signal_area"]:
                continue
            weather[cam,t] = mm
            rc = SIGNAL_TRAFFIC.get((cam,t))
            if rc is None:
                continue
            if mm == 0:
                dry[cam,t.weekday()>=5,t.hour][t.date()] = rc
            elif selected_day(t,day):
                wet.append((cam,t,mm,rc))

    def baseline(cam, t):
        vals = [v for date,v in dry.get((cam,t.weekday()>=5,t.hour),{}).items() if date != t.date()]
        return (mean(vals), len(vals)) if vals else (None, 0)

    pairs = []
    for cam,t,mm,rc in wet:
        base, dry_hours = baseline(cam,t)
        if base is not None:
            pairs.append(Pair(cam,t,mm,base,rc,dry_hours))

    events = []
    for (cam,t),mm in weather.items():
        if mm <= 0 or not selected_day(t,day) or any(weather.get((cam,t-i*STEP)) != 0 for i in (1,2)):
            continue
        window = []
        for i in OFFSETS:
            time = t+i*STEP
            rc = SIGNAL_TRAFFIC.get((cam,time))
            mm_i = weather.get((cam,time))
            base, dry_hours = baseline(cam,time)
            if rc is None or base is None or mm_i is None:
                break
            if i > 0 and mm_i > 0 and window[-1].mm == 0:
                break  # A new spell would mix onsets.
            window.append(Pair(cam,time,mm_i,base,rc,dry_hours))
        if len(window) == len(OFFSETS):
            events.append(window)
    return pairs,events


def count_label(number, singular, plural=None):
    return f"{number:,} {singular if number == 1 else plural or singular + 's'}"


def weather_comparison(total):
    if total["gap"] is None:
        return html.Section([
            html.H2("Busy hours in rain and dry weather"),
            html.P("No rainy hours have comparable dry readings for this selection.")
        ], className="panel rv-comparison")
    gap = total["gap"]
    rows = []
    for label, measure in [("Dry", "dry"), ("Rainy", "rain")]:
        value = total[measure]
        rows.append(html.Div([
            html.Span(label),
            html.Div(html.I(style={"width": f"{value}%"}), className=f"rv-track rv-{measure}"),
            html.B(f"{value:.1f}%")
        ], className="rv-weather-row"))
    if abs(gap) < .05:
        difference = "Similar in both conditions"
    else:
        difference = f"{abs(gap):.1f} percentage points {'higher' if gap > 0 else 'lower'} in rain"
    return html.Section([
        html.H2("How often is traffic busy?"),
        html.P("Busy = moderate or heavy traffic at the camera.", className="rv-caption"),
        html.Div(rows, className="rv-bars"),
        html.Strong(difference, className="rv-difference"),
        html.Small(f"{count_label(total['hours'], 'rainy camera-hour')} · "
                   f"{count_label(total['count'], 'camera')} · {count_label(total['dates'], 'rainy day')}",
                   className="rv-sample")
    ], className="panel rv-comparison")


def location_panel(pairs):
    by_site = defaultdict(list)
    for pair in pairs:
        site = INVENTORY[pair.cam]["site"]
        if site:
            by_site[site].append(pair)
    stats = [(name, summarize(site_pairs)) for name, site_pairs in by_site.items()]
    increases = sorted(((name, site) for name, site in stats if site["gap"] > 0),
                       key=lambda row: (-row[1]["gap"], row[0]))[:5]
    if increases:
        entries = []
        max_gap = increases[0][1]["gap"]
        for name, site in increases:
            entries.append(html.Details([
                html.Summary([
                    html.Div([html.Span(name), html.B(f"+{site['gap']:.1f}")], className="rv-site-head"),
                    html.Div(html.I(style={"width": f"{100*site['gap']/max_gap}%"}), className="rv-site-bar"),
                    html.Small(f"{count_label(site['hours'], 'rainy camera-hour')} · {count_label(site['dates'], 'day')}")
                ]),
                html.P(f"Dry {site['dry']:.1f}% · Rainy {site['rain']:.1f}% · {count_label(site['count'], 'camera')}")
            ], className="rv-site"))
        body = html.Div(entries)
    elif by_site:
        body = html.P("No named intersection had a higher busy-hour rate in rain.")
    else:
        body = html.P("No named intersections have matched readings for this selection.")
    return html.Section([html.H2("Largest increases by intersection"),
                         html.P("Rainy minus dry, in percentage points.", className="rv-caption"), body],
                        className="panel rv-sites")


def event_panel(events):
    title = html.H2("Traffic around the start of rain")
    if not events:
        return html.Section([title, html.P("No complete seven-hour rain spells for this selection.")],
                            className="panel rv-event")
    stats = [summarize([event[j] for event in events]) for j in range(len(OFFSETS))]
    labels = ["2 h before", "1 h before", "Rain starts", "1 h after", "2 h after", "3 h after", "4 h after"]
    fig = go.Figure(go.Scatter(
        x=OFFSETS, y=[s["gap"] for s in stats], mode="lines+markers",
        customdata=[[label, s["rain"], s["dry"]] for label, s in zip(labels, stats)],
        line=dict(color="#427da1", width=2.8), marker=dict(size=7),
        hovertemplate="%{customdata[0]}<br>Observed busy hours %{customdata[1]:.1f}%"
                      "<br>Dry comparison %{customdata[2]:.1f}%<br>Difference %{y:+.1f} points<extra></extra>"
    ))
    fig.add_vline(x=0,line_dash="dot",line_color="#81948e")
    fig.add_hline(y=0,line_color="#758780",line_width=1)
    fig.update_layout(template="plotly_white", margin=dict(l=8,r=14,t=14,b=8),
                      font=dict(family="Inter, Arial",color="#54645d",size=11),
                      xaxis=dict(tickmode="array",tickvals=OFFSETS,ticktext=["−2h","−1h","Start","+1h","+2h","+3h","+4h"],
                                 automargin=True,showgrid=False,fixedrange=True),
                      yaxis=dict(automargin=True,gridcolor="#e5ece8",rangemode="tozero",fixedrange=True))
    peak = max(range(2,len(OFFSETS)), key=lambda j:stats[j]["gap"])
    lag = OFFSETS[peak]
    moment = "at the start of rain" if lag == 0 else f"{count_label(lag, 'hour')} after rain started"
    peak_note = (f"Largest rise: +{stats[peak]['gap']:.1f} points {moment}." if stats[peak]["gap"] > 0
                 else "Busy hours stayed at or below the dry rate after rain started.")
    dates = len({event[2].stamp.date() for event in events})
    support = (f"{count_label(len(events), 'rain spell')} at {count_label(stats[2]['count'], 'camera')} "
               f"across {count_label(dates, 'day')}.")
    return html.Section([
        title, html.P("Difference from a dry hour, in percentage points.", className="rv-caption"),
        dcc.Graph(figure=fig, style={"height":"240px"}, config={"displayModeBar":False,"responsive":True}),
        html.Strong(peak_note, className="rv-event-result"), html.Small(support, className="rv-sample")
    ], className="panel rv-event")


GAUGE_LABELS = {
    "บ่อสูบศาลอาญารัชดา": "Ratchada Criminal Court pump station",
    "ส.ดาวคะนอง": "Dao Khanong", "ส.คลองเจ้าคุณสิงห์": "Khlong Chao Khun Sing",
    "สนข.สาทร": "Sathon district office", "สนข.บางรัก": "Bang Rak district office",
}


def rainfall_peak(upload, day, groups):
    """Maximum hourly accumulation, counted once per gauge and hour within the selection."""
    peak = None
    hits = {}
    for stamp, values in upload.get("readings", {}).items():
        t = datetime.fromisoformat(stamp)
        if not selected_day(t, day):
            continue
        stations = upload.get("gauge_at", {}).get(stamp, {})
        for cam, mm in values.items():
            info = INVENTORY[cam]
            if not info["signal_area"] or info["group"] not in groups or mm is None:
                continue
            if peak is None or mm > peak:
                peak, hits = mm, {}
            if mm == peak:
                station = stations.get(cam)
                key = (stamp, station or f"Camera #{cam}")
                hits.setdefault(key, set()).add(info["name"])
    return peak, hits


def peak_card(upload, day, groups):
    mm, hits = rainfall_peak(upload, day, groups)
    if mm is None:
        caption = html.P("No gauge readings for this selection.")
    elif mm == 0:
        caption = html.P("All observed hours were dry.")
    else:
        readings = []
        for (stamp, station), locations in sorted(hits.items()):
            name = upload.get("gauge_names", {}).get(station, station)
            label = GAUGE_LABELS.get(name, station)
            location = min(locations, key=lambda value: (len(value), value))
            start = datetime.fromisoformat(stamp)
            readings.append(html.Div([
                html.Strong(f"{label} · {start:%d %b, %H:%M}–{start+STEP:%H:%M}"),
                html.Small(f"Near {location}")
            ], className="rv-gauge"))
        caption = [readings[0]]
        if len(readings) > 1:
            caption.append(html.Details([html.Summary(f"{len(readings)-1} more at this level"),*readings[1:]]))
    return html.Section([
        html.H2("Wettest hour"),
        html.Div([html.B("—" if mm is None else f"{mm:g}"),html.Span("mm of rain")],className="rv-peak-value"),
        html.Div(caption)
    ],className="panel rv-peak")


def render(result, groups, upload, day):
    all_pairs, all_events = result
    pairs = [p for p in all_pairs if INVENTORY[p.cam]["group"] in groups]
    events = [e for e in all_events if INVENTORY[e[2].cam]["group"] in groups]
    total = summarize(pairs)
    method = [
        html.Summary("How the comparisons work"),
        html.P("One camera-hour is one hour of traffic readings from one camera. Busy means the camera rated traffic moderate or heavy. A dry hour has 0 mm of rain at its gauge. A rainy hour has more than 0 mm."),
        html.P("Each rainy hour is compared with dry hours at the same camera and clock hour. Weekdays are matched to weekdays, and weekends to weekends. Each camera counts equally. A rise from 20% to 30% is 10 percentage points."),
        html.P("The timeline includes rain starting after two dry hours, with readings from two hours before through four hours after. A storm observed at several cameras counts once per camera. Other changes during the week may also affect traffic.")
    ]
    if total["dry"] and total["gap"] is not None:
        change = 100 * total["gap"] / total["dry"]
        method.insert(2, html.P(f"For this selection the dry rate is {total['dry']:.2f}% and the rainy rate is "
                                f"{total['rain']:.2f}% ({change:+.1f}% relative to the dry rate)."))
    return [
        html.Div([weather_comparison(total), peak_card(upload or {}, day, groups)], className="rv-summary-grid"),
        html.Div([event_panel(events), location_panel(pairs)], className="rv-charts-grid"),
        html.Details(method, className="panel rv-method")
    ]
