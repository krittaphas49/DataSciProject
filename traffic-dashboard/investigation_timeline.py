"""A camera-day view of traffic ratings, gauge readings and complaint filing times."""
from datetime import date, datetime, time

import plotly.graph_objects as go
from dash import dcc, html

from analysis import BANGKOK, INVENTORY, TRAFFIC_CLASSES
from complaints import CATEGORY_LABELS

# Display labels and trace colours are shared by the chart, report list and key.
RATINGS = {
    "Low": ("Light", "#78af8c"), "Medium": ("Moderate", "#e2ae43"),
    "High": ("Heavy", "#b65b4a"), None: ("No rating", "#e1e5e2"),
}
RAIN_COLOR = "#387ea2"
REPORT_COLOR = "#80548b"

# English summaries of the specific reports behind the field checks.
REPORT_SUMMARIES = {
    "2026-NZMXKM": "The resident described a long pedestrian wait in the rain.",
    "2026-ZKJPTJ": "The resident reported a van stopping to pick up passengers in the rain.",
    "2026-MY8TV2": "The resident described taxis blocking bus access to the stop throughout the day.",
}


def rainfall_text(mm):
    if mm is None:
        return "No gauge reading"
    return "Dry (0 mm)" if mm == 0 else f"{mm:g} mm of rain"


def report_topics(report):
    return " · ".join(CATEGORY_LABELS.get(c, c) for c in report["mentions"])


def plot_day(readings, filed):
    hours = sorted(readings)
    centers = [hour + .5 for hour in hours]
    intervals = [f"{hour:02d}:00–{hour:02d}:59" for hour in hours]
    ratings = [readings[hour][0] for hour in hours]
    rain = [readings[hour][1] for hour in hours]
    fig = go.Figure()

    # Bars occupy their observation interval. Filed reports retain their actual minute.
    fig.add_bar(name="Traffic", x=centers, y=[1] * len(hours), width=.96,
                marker_color=[RATINGS[r][1] for r in ratings], yaxis="y2",
                customdata=[[interval, RATINGS[r][0]] for interval, r in zip(intervals, ratings)],
                hovertemplate="%{customdata[0]}<br>Traffic · %{customdata[1]}<extra></extra>")
    fig.add_bar(name="Gauge rainfall", x=centers, y=rain, width=.64, marker_color=RAIN_COLOR,
                customdata=intervals, hovertemplate="%{customdata}<br>Rain · %{y:g} mm<extra></extra>")
    # Zero-height bars otherwise have no distinct mark or hover target.
    for selection, name, symbol, color in [(0, "Dry (0 mm)", "line-ew", RAIN_COLOR),
                                           (None, "No gauge reading", "x", "#59665d")]:
        indexes = [i for i, value in enumerate(rain) if value == selection]
        if indexes:
            fig.add_scatter(name=name, x=[centers[i] for i in indexes], y=[0] * len(indexes),
                            mode="markers", marker=dict(symbol=symbol, size=8, color=color,
                                                        line=dict(width=2, color=color)),
                            customdata=[intervals[i] for i in indexes],
                            cliponaxis=False, hovertemplate="%{customdata}<br>" + name + "<extra></extra>")

    # Close reports get separate lanes without shifting their time on the axis.
    lane_ends = []
    report_x, report_y, report_hover = [], [], []
    for stamp, report in filed:
        x = stamp.hour + stamp.minute / 60 + stamp.second / 3600
        lane = next((i for i, end in enumerate(lane_ends) if x - end >= .7), len(lane_ends))
        if lane == len(lane_ends):
            lane_ends.append(x)
        else:
            lane_ends[lane] = x
        report_x.append(x)
        report_y.append(lane)
        report_hover.append([stamp.strftime("%H:%M"), report_topics(report)])
    fig.add_scatter(name="Filed reports", x=report_x, y=report_y, yaxis="y3", mode="markers",
                    marker=dict(size=11, color=REPORT_COLOR, symbol="circle",
                                line=dict(width=1.5, color="#fff")), customdata=report_hover,
                    cliponaxis=False, hovertemplate="Filed at %{customdata[0]}<br>%{customdata[1]}<extra></extra>")

    tick_hours = list(range(hours[0] + hours[0] % 2, hours[-1] + 2, 2))
    max_rain = max((v for v in rain if v is not None), default=0)
    ceiling = max(1, max_rain)
    fig.update_layout(template="none", height=268, margin=dict(l=27, r=14, t=10, b=34),
                      showlegend=False, barmode="overlay", paper_bgcolor="#fff", plot_bgcolor="#fff",
                      font=dict(family="Inter, Arial, sans-serif", color="#536257", size=11),
                      hoverlabel=dict(bgcolor="white", font_size=12, namelength=-1),
                      xaxis=dict(range=[hours[0], hours[-1] + 1], anchor="free", position=0,
                                 fixedrange=True, tickmode="array", tickvals=tick_hours,
                                 ticktext=[f"{h:02d}" for h in tick_hours], showgrid=True,
                                 gridcolor="#edf0ee", zeroline=False),
                      yaxis=dict(domain=[.55, .89], range=[-.10 * ceiling, 1.1 * ceiling],
                                 tickmode="array", tickvals=[0, ceiling], gridcolor="#e6ede8",
                                 zeroline=False, fixedrange=True),
                      yaxis2=dict(domain=[.30, .40], range=[0, 1], visible=False, fixedrange=True),
                      yaxis3=dict(domain=[.02, .16], range=[-.55, max(.55, len(lane_ends) - .45)],
                                  visible=False, fixedrange=True))
    for txt, y in [("Rainfall (mm)", .93), ("Traffic rating", .42), ("Reports filed", .18)]:
        fig.add_annotation(x=0, y=y, xref="paper", yref="paper", text=txt, showarrow=False,
                           xanchor="left", yanchor="bottom", font=dict(size=12, color="#374b40"))
    if not filed:
        fig.add_annotation(x=0, y=.06, xref="paper", yref="paper", text="No matching reports",
                           showarrow=False, xanchor="left", font=dict(size=11, color="#627468"))
    return fig


def render(camera_id, date_iso, rain_readings, reports):
    if camera_id not in INVENTORY or not date_iso:
        return html.P("Select a camera and date to see the readings.")

    selected = date.fromisoformat(date_iso)
    filed = []
    for report in reports:
        if report["cam"] == camera_id:
            stamp = datetime.fromisoformat(report["time"]).astimezone(BANGKOK)
            if stamp.date() == selected:
                filed.append((stamp, report))
    filed.sort(key=lambda item: item[0])

    # Keep the normal study window and extend it if a report was filed outside it.
    first = min([6] + [stamp.hour for stamp, _ in filed])
    last = max([21] + [stamp.hour for stamp, _ in filed])
    readings = {}
    for hour in range(first, last + 1):
        stamp = datetime.combine(selected, time(hour), BANGKOK)
        readings[hour] = (TRAFFIC_CLASSES.get((camera_id, stamp)),
                          rain_readings.get(stamp.isoformat(), {}).get(camera_id))

    report_items = []
    for stamp, report in filed:
        rating, mm = readings[stamp.hour]
        distance = report.get("distance")
        distance_note = f" · {distance:g} m from camera" if distance is not None else ""
        traffic_note = f"{RATINGS[rating][0]} traffic" if rating else "No traffic rating"
        matched_dry = report.get("matched_dry")
        sample = report.get("dry_hours", 0)
        sample_label = f" ({sample} dry {'hour' if sample == 1 else 'hours'})" if sample else ""
        summary = REPORT_SUMMARIES.get(report["id"])
        dry_note = (html.Small(f"Busy in {matched_dry:.0f}% of comparable dry hours{sample_label}.")
                    if matched_dry is not None and rating in ("Medium", "High") and mm is not None and mm > 0
                    else None)
        report_items.append(html.Li([
            html.Time(stamp.strftime("%H:%M"), dateTime=stamp.isoformat()),
            html.Div([html.Strong(report_topics(report)), html.Small(summary) if summary else None, html.Small(
                f"{traffic_note} · {rainfall_text(mm)}{distance_note}"), dry_note]),
        ]))

    legend = [html.Span([html.I(style={"backgroundColor": color}), label])
              for key, (label, color) in RATINGS.items()
              if key is not None or any(rating is None for rating, _ in readings.values())]
    rain_marks = "Blue dash = dry"
    if any(mm is None for _, mm in readings.values()):
        rain_marks += " · × = no rain reading"

    return html.Section([
        html.Div([html.H3("Rain, traffic and reports by hour"),
                  html.Small(f"Camera #{camera_id} · {selected:%d %b %Y} · Bangkok time")],
                 className="case-time-heading"),
        dcc.Graph(figure=plot_day(readings, filed), config={"displayModeBar": False, "responsive": True},
                  className="case-time-graph", style={"height": "268px"}),
        html.Div([*legend, html.Small(rain_marks)], className="case-time-key"),
        html.H4("Reports filed nearby"),
        html.P("Times show when residents sent each report. Traffic and rain are hourly readings."
               if filed else "No matching reports were filed near this camera on this date.",
               className="case-time-note"),
        html.Ul(report_items, className="case-time-reports") if filed else None,
        html.Details([html.Summary("Hourly readings"), html.Table([
            html.Thead(html.Tr([html.Th(title, scope="col") for title in ["Hour", "Traffic", "Gauge rainfall"]])),
            html.Tbody([html.Tr([html.Th(f"{h:02d}:00–{h:02d}:59", scope="row"),
                                 html.Td(RATINGS[rating][0]), html.Td(rainfall_text(mm))])
                        for h, (rating, mm) in readings.items()]),
        ])], className="case-time-data"),
    ], className="case-time")
