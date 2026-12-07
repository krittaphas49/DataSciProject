"""Citizen report classification, camera proximity and Bangkok study-week summaries."""
import csv
import io
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from statistics import median

import plotly.graph_objects as go
from dash import ALL as ALL_COMPONENTS, MATCH, Input, Output, State, clientside_callback, dcc, html
from analysis import BANGKOK, INVENTORY, ROOT, STUDY_START, STUDY_END, selected_day

RADIUS_M = 500
TRAFFY_PATH = ROOT / "data/traffic_complaints_2026-08-25_to_31.csv"
BOUNDARIES = json.loads((ROOT/"data/complaint_district_boundaries.json").read_text())
DISTRICTS = {thai: en for thai, en, _ in BOUNDARIES}
DISTRICTS["ราษฎร์บูรณะ"] = "Rat Burana"
with (ROOT/"data/category_summary.csv").open(encoding="utf-8-sig") as stream:
    SUMMARY = list(csv.DictReader(stream))
CATEGORIES = [r["category"] for r in SUMMARY]
CATEGORY_LABELS = {c: c.split(" ", 1)[1] for c in CATEGORIES}
SIGNALS = set(CATEGORIES[:3])
FLAGS = ("is_signal_fault","is_signal_timing","is_signal_request","is_traffic_jam","is_roadworks",
         "is_intersection","is_crossing","is_red_light","is_obstruction","is_signs_markings")
ALL = "All week"
UNCLASSIFIED = "Unclassified"
COLORS = {"Traffic signal":"#2469ae","Congestion":"#ce811b","Intersection and crossing":"#0f8178",
          "Blocked road":"#a75270","Signs and markings":"#7a67a3",UNCLASSIFIED:"#758394"}
ALL_TOPICS = "All topics"
HOUR_COLORS = dict(zip(CATEGORIES, ("#235f9e", "#8b4b87", "#258563", "#b65424", "#7a6333",
                                    "#0e7981", "#5d55a3", "#ae465b", "#526c38", "#806044")))


def nearby_camera(lat, lon):
    a = math.radians(lat)
    def distance(cam):
        b = math.radians(cam["lat"])
        h = math.sin((a-b)/2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(lon-cam["lon"])/2)**2
        return 12742017.6*math.asin(min(1,math.sqrt(h)))
    meters, _, cam = min((distance(c),int(k),k) for k,c in INVENTORY.items())
    return (cam,round(meters)) if meters <= RADIUS_M else (None,None)


def parse(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")),strict=True)
    headers = set(reader.fieldnames or [])
    native = {"ticket_id","timestamp","category_group","category","all_categories","repeat_of_same_text","lat","lon"} <= headers
    if not native and not {"complaint_id","camera_id","reported_at","latitude","longitude"} <= headers:
        raise ValueError("Supply the categorized Traffy export or the linked-camera CSV format.")
    reports, seen = [], set()
    for row in reader:
        try:
            report_id = row["ticket_id" if native else "complaint_id"].strip()
            stamp = row["timestamp" if native else "reported_at"].strip()
            t = datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if native and t.tzinfo is None:
                t = t.replace(tzinfo=BANGKOK)
            lat = float(row["lat" if native else "latitude"])
            lon = float(row["lon" if native else "longitude"])
            if not report_id or t.tzinfo is None or not (-90<=lat<=90 and -180<=lon<=180):
                raise ValueError
            t=t.astimezone(BANGKOK)
            if report_id in seen:
                raise ValueError("Duplicate ticket ID")
            seen.add(report_id)
            if not STUDY_START.date()<=t.date()<=STUDY_END.date():
                continue
            if native:
                cam,dist = nearby_camera(lat,lon)
                category = row["category"].strip()
                mentions = sorted(set(v.strip() for v in row["all_categories"].split(";") if v.strip()),
                                  key=lambda v:int(v.split()[0]))
                if not mentions or category!=mentions[0] or row["repeat_of_same_text"] not in ("0","1"):
                    raise ValueError("Inconsistent main category or repeat flag")
                if set(FLAGS)<=headers and {v for f,v in zip(FLAGS,CATEGORIES) if row[f]=="1"}!=set(mentions):
                    raise ValueError("Inconsistent category flags")
                state = {"เสร็จสิ้น":"Closed","กำลังดำเนินการ":"In progress"}.get(row.get("state"),"Unknown")
                duration=row.get("duration_minutes_total","")
                days=float(duration)/1440 if state=="Closed" and duration else None
                district=row.get("district","").strip()
                extra=dict(category=category, mentions=mentions, group=row["category_group"], repeat=row["repeat_of_same_text"]=="1",
                           district=DISTRICTS.get(district,district or "Unknown"),status=state,days=days)
            else:
                cam=row["camera_id"].strip()
                if cam not in INVENTORY:
                    continue
                dist=None
                extra=dict(category=UNCLASSIFIED,mentions=[UNCLASSIFIED],group=UNCLASSIFIED,repeat=False,
                           district=INVENTORY[cam]["district"],status="Unknown",days=None)
            reports.append(dict(id=report_id,cam=cam,time=t.isoformat(),lat=lat,lon=lon,distance=dist,**extra))
        except (ValueError,TypeError,AttributeError) as exc:
            raise ValueError(f"Check complaint row {reader.line_num}. {exc}") from exc
    if not reports:
        raise ValueError("No usable reports in the study dates.")
    linked=sum(r["cam"] is not None for r in reports)
    return reports, f"{len(reports):,} reports in scope · {linked:,} linked to cameras."


def counts(rows, mentions=False):
    return Counter(c for r in rows for c in (r["mentions"] if mentions else [r["category"]]))


def load():
    reports,_=parse(TRAFFY_PATH.read_text(encoding="utf-8-sig"))
    main,unique,closed,mentions=(counts(reports),counts([r for r in reports if not r["repeat"]]),
            counts([r for r in reports if r["status"]=="Closed"]),counts(reports,True))
    for row in SUMMARY:
        if any(tally[row["category"]]!=int(row[key]) for tally,key in
               ((main,"reports"),(unique,"unique_texts"),(closed,"finished"),(mentions,"all_mentions"))):
            raise ValueError(f"Category summary mismatch for {row['category']}")
    return reports


def filters():
    return html.Div(dcc.Checklist([{"label": "Hide repeated text", "value": "Exclude repeated text"}],
                                  [], id="report-repeat"), id="report-filters", hidden=True)


def plot(fig, height=255):
    fig.update_layout(template="plotly_white", height=height,
                      margin=dict(l=8, r=10, t=8, b=8), font=dict(color="#56675e", size=11),
                      legend=dict(orientation="h", x=0, y=-.18, yanchor="top"))
    return dcc.Graph(figure=fig, config={"displayModeBar":False,"responsive":True},
                     style={"height": f"{height}px"})


def chart_card(title, *children):
    return html.Section([html.H2(title), *children], className="panel report-chart")


def main_issue_breakdown(rows):
    items = sorted(counts(rows).items(), key=lambda item: (-item[1], item[0]))
    if not items:
        return html.P("No reports for this selection.")

    labels = [CATEGORY_LABELS.get(topic, topic) for topic, _ in items]
    values = [count for _, count in items]
    colors = [HOUR_COLORS.get(topic, "#63736a") for topic, _ in items]
    total = sum(values)
    fig = go.Figure(go.Pie(
        labels=labels, values=values, sort=False, direction="clockwise", showlegend=False,
        marker=dict(colors=colors, line=dict(color="white", width=1)),
        text=[f"{n/total:.0%}" if n/total >= .05 else "" for n in values],
        textinfo="text", textposition="inside", insidetextorientation="horizontal",
        textfont=dict(color="white", size=14),
        hovertemplate="%{label}<br>%{value:,} reports · %{percent:.1%}<extra></extra>"
    ))
    ranking = html.Ol([
        html.Li([
            html.Div([html.Span(label), html.Strong(f"{count:,}")], className="report-bar-caption"),
            html.Div(html.I(style={"width": f"{100 * count / values[0]:.2f}%", "backgroundColor": color}),
                     className="report-bar-track", **{"aria-hidden": "true"})
        ]) for label, count, color in zip(labels, values, colors)
    ], className="report-bars")
    return html.Div([plot(fig, 305), ranking], className="report-issue-breakdown")


def reports_on_day(rows, day):
    return [r for r in rows if day == ALL or selected_day(datetime.fromisoformat(r["time"]), day)]


def hourly_chart(rows, day, topics):
    selected = [c for c in [ALL_TOPICS, *CATEGORIES] if c in (topics or [])]
    if not selected:
        return html.P("Open Choose topics and select a line to see reports by hour.", className="hour-empty"), "None selected"
    totals = {c: Counter() for c in selected}
    for r in reports_on_day(rows, day):
        hour = datetime.fromisoformat(r["time"]).hour
        if ALL_TOPICS in totals:
            totals[ALL_TOPICS][hour] += 1
        category = r["category"]
        if category in totals:
            totals[category][hour] += 1
    fig = go.Figure()
    key = []
    for c, hourly in totals.items():
        label = "All reports" if c == ALL_TOPICS else CATEGORY_LABELS[c]
        color = HOUR_COLORS.get(c, "#46545c")
        fig.add_scatter(name=label, x=list(range(24)), y=[hourly[h] for h in range(24)],
                        mode="lines+markers", line=dict(color=color, width=2), marker=dict(size=4),
                        hovertemplate="%{x:02d}:00 · %{y} reports<extra>%{fullData.name}</extra>")
        key.append(html.Span([html.I(style={"background":color}), label]))
    fig.update_layout(showlegend=False)
    fig.update_xaxes(tickvals=[0,4,8,12,16,20,23], ticktext=["00h","04h","08h","12h","16h","20h","23h"],
                     gridcolor="#edf0ec")
    fig.update_yaxes(rangemode="tozero", gridcolor="#edf0ec", title="Reports")
    for a,b in [(7,10),(16,20)]:
        fig.add_vrect(x0=a-.5,x1=b-.5,fillcolor="#d4e7d9",opacity=.35,line_width=0,layer="below")
    count = len(selected) - (ALL_TOPICS in totals)
    summary = f"{count} topic{'s' if count != 1 else ''}"
    if ALL_TOPICS in totals:
        summary = "Total only" if not count else f"Total + {summary}"
    return [plot(fig, 300), html.Div(key, className="hour-legend")], summary


def report_card(label, value, denominator, secondary, highlight=False):
    return html.Article([
        html.Span(label), html.Strong(value),
        html.Div([html.Small(denominator), html.B(secondary, className="report-share")],
                 className="report-kpi-foot")
    ], className="report-kpi report-kpi-share" if highlight else "report-kpi")


def district_ranking(rows):
    districts = defaultdict(list)
    for row in rows:
        districts[row["district"]].append(row)
    result = []
    for name, reports in sorted(districts.items(), key=lambda item: (-len(item[1]), item[0]))[:5]:
        topics = counts(reports)
        n = max(topics.values())
        leaders = sorted(CATEGORY_LABELS.get(c, c) for c in topics if topics[c] == n)
        share = f"{n/len(reports):.0%}" + (" each" if len(leaders) > 1 else "")
        result.append(html.Tr([html.Th(name, scope="row"), html.Td(f"{len(reports):,}"),
                               html.Td([" / ".join(leaders), html.Small(share)])]))
    if not result:
        return html.P("No district reports on the selected dates.")
    return html.Table([html.Thead(html.Tr([html.Th(h, scope="col") for h in
                                           ("District", "Reports", "Leading main issue")])),
                       html.Tbody(result)], className="report-districts")


def issue_summary(label, reports, row_class, **row_props):
    closed = sum(r["status"] == "Closed" for r in reports)
    progress = sum(r["status"] == "In progress" for r in reports)
    durations = [r["days"] for r in reports if r["days"] is not None]
    return html.Tr([html.Th(label, scope="row"), html.Td(f"{len(reports):,}"), html.Td(f"{progress:,}"),
                    html.Td(f"{closed:,}"), html.Td(f"{closed/len(reports):.1%}" if reports else "—"),
                    html.Td(f"{median(durations):.1f} days" if durations else "—")],
                   className=row_class, **row_props)


def render(rows, day, status_filter, topic_filter, page):
    rows = reports_on_day(rows, day)
    signals = [r for r in rows if r["category"] in SIGNALS]
    progress = sum(r["status"] == "In progress" for r in rows)
    durations = [r["days"] for r in rows if r["days"] is not None]
    known_status = any(r["status"] != "Unknown" for r in rows)
    total = len(rows)
    denominator = f"{total:,} {'report' if total == 1 else 'reports'}"
    cards = html.Div([
        report_card("Traffic-light issues", f"{len(signals):,}", f"of {denominator}",
                    f"{len(signals)/total:.1%}" if total else "—", highlight=True),
        report_card("Still in progress", f"{progress/total:.1%}" if known_status and total else "—",
                    f"{denominator} in total",
                    f"{progress:,} {'case' if progress == 1 else 'cases'}" if known_status or not rows else "Status unknown"),
        html.Article([html.Span("Typical time to close"),
                      html.Strong(f"{median(durations):.1f} days" if durations else "—"),
                      html.Small(f"Median of {len(durations):,} closed reports")], className="report-kpi")
    ], className="report-kpis")
    by_topic = defaultdict(list)
    by_group = defaultdict(list)
    for row in rows:
        by_topic[row["category"]].append(row)
        by_group[row["group"]].append(row)

    def closure_order(item):
        label, reports = item
        closed = sum(r["status"] == "Closed" for r in reports)
        return closed / len(reports), -len(reports), label

    summaries = []
    for group, reports in sorted(by_group.items(), key=closure_order):
        button = html.Button(group, type="button", n_clicks=0, className="report-topic-toggle",
                             id={"type": "closure-group", "group": group}, **{"aria-expanded": "false"})
        summaries.append(issue_summary(button, reports, "report-group", key=group))
        for topic in sorted({r["category"] for r in reports}, key=lambda c: closure_order((c, by_topic[c]))):
            summaries.append(issue_summary(
                CATEGORY_LABELS.get(topic, topic), by_topic[topic], "report-subissue",
                id={"type": "closure-issue", "group": group, "topic": topic}, hidden=True, key=topic
            ))
    summaries.append(issue_summary("All reports", rows, "report-total"))
    issue_chart = main_issue_breakdown(rows)

    topic_cases = rows if topic_filter == "All" else by_group.get(topic_filter, by_topic.get(topic_filter, []))
    cases = sorted((r for r in topic_cases if status_filter in ("All", r["status"])),
                   key=lambda r: (r["time"], r["id"]), reverse=True)
    size = 15
    pages = [{"label": f"{i+1}–{min(i+size,len(cases))}", "value": i//size+1}
             for i in range(0,len(cases),size)] or [{"label":"0", "value":1}]
    page = min(max(1, page or 1), len(pages))
    case_rows = [html.Tr([
        html.Th(r["id"], scope="row"), html.Td(r["time"][:16].replace("T"," ")),
        html.Td(r["district"]), html.Td(CATEGORY_LABELS.get(r["category"], r["category"])), html.Td(r["status"]),
        html.Td(f"#{r['cam']} · {r['distance']} m" if r["distance"] is not None else "—")
    ], className="case-in-progress" if r["status"]=="In progress" else None)
                 for r in cases[(page-1)*size:page*size]]
    if not case_rows:
        case_rows = [html.Tr(html.Td("No records match these case filters.", colSpan=6))]
    return (cards, district_ranking(rows), issue_chart, summaries, case_rows, f"{len(cases):,} matching reports",
            pages, page)


def report_table(title, columns, body_id):
    return html.Div(html.Table([
        html.Thead(html.Tr([html.Th(label, scope="col") for label in columns], className="report-column-headings")),
        html.Tbody(id=body_id)
    ], className="report-register", **{"aria-label": title}), className="report-register-scroll",
        role="region", tabIndex=0, **{"aria-label": title})


def closure_rates():
    return chart_card("Closure rates",
        html.Small("Closed reports as a share of reports in each group, lowest first."),
        report_table("Closure rates", ["Topic", "Reports", "In progress", "Closed", "Closure rate", "Median to close"],
                     "report-topic-rows"))


def case_records():
    groups = sorted({r["category_group"] for r in SUMMARY})
    topics = [{"label":"All topics", "value":"All"},
              *[{"label":f"{group} · all issues", "value":group} for group in groups],
              *[{"label":CATEGORY_LABELS[c], "value":c} for c in CATEGORIES]]
    statuses = [{"label":"All statuses", "value":"All"}, *[{"label":v, "value":v} for v in ("In progress", "Closed", "Unknown")]]

    return chart_card("Case records",
        html.Div([
            html.Div([html.Label("Topic", htmlFor="report-case-topic"),
                      dcc.Dropdown(topics, "All", id="report-case-topic", clearable=False)]),
            html.Div([html.Label("Case status", htmlFor="report-case-filter"),
                      dcc.Dropdown(statuses, "All", id="report-case-filter", clearable=False, searchable=False)]),
            html.Div([html.Label("Rows", htmlFor="report-case-page"),
                      dcc.Dropdown([{"label":"1", "value":1}], 1, id="report-case-page",
                                   clearable=False, searchable=False)]),
            html.Small(id="report-case-count", role="status")
        ], className="report-record-tools"),
        report_table("Case records", ["Report ID", "Reported (Bangkok)", "District", "Main issue", "Status", "Nearest camera"],
                     "report-case-rows"))


clientside_callback(
    """function(clicks, issues) {
        const expanded = clicks % 2 === 1;
        return [String(expanded), issues.map(() => !expanded)];
    }""",
    Output({"type": "closure-group", "group": MATCH}, "aria-expanded"),
    Output({"type": "closure-issue", "group": MATCH, "topic": ALL_COMPONENTS}, "hidden"),
    Input({"type": "closure-group", "group": MATCH}, "n_clicks"),
    State({"type": "closure-issue", "group": MATCH, "topic": ALL_COMPONENTS}, "id")
)


clientside_callback(
    """function(allClicks, totalClicks, options) {
        const all = dash_clientside.callback_context.triggered_id === "report-select-all";
        return (all ? options : options.slice(0, 1)).map(option => option.value);
    }""",
    Output("report-hour-cat", "value"), Input("report-select-all", "n_clicks"),
    Input("report-total-only", "n_clicks"), State("report-hour-cat", "options"), prevent_initial_call=True
)


def layout():
    issue_options = [{"label": CATEGORY_LABELS[c], "value": c} for c in CATEGORIES]
    return html.Section([
        html.Div(id="citizen-kpis"),
        html.Div([
            chart_card("Main issues reported", html.Div(id="report-types")),
            chart_card("Most reported districts",
                       html.Div([html.Small("Top five by report count"),
                                 dcc.Link("View report locations →", href="/map?reports=1")], className="district-chart-tools"),
                       html.Div(id="district-reports")),
            closure_rates(),
            chart_card("Reports by time of day",
                       html.Details([
                           html.Summary(["Choose topics", html.Strong(f"Total + {len(CATEGORIES)} topics", id="report-hour-summary")]),
                           html.Div([html.Button("Show all lines", id="report-select-all", type="button"),
                                     html.Button("Total only", id="report-total-only", type="button")],
                                    className="report-line-actions"),
                           dcc.Checklist([{"label":"All reports (total)", "value":ALL_TOPICS}, *issue_options],
                                         [ALL_TOPICS, *CATEGORIES], id="report-hour-cat")
                       ], className="report-topic-picker"),
                       html.Div(id="report-hours"), html.Small("Bangkok time · shading marks rush hours")),
            case_records()
        ], className="report-chart-stack")
    ], id="citizen-page", hidden=True)
