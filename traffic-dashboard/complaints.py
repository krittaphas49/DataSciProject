"""Citizen report classification, camera proximity and Bangkok study-week summaries."""
import csv
import io
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from statistics import median

import plotly.graph_objects as go
from dash import dcc, html
from analysis import BANGKOK, INVENTORY, ROOT, STUDY_START, STUDY_END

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


def layout():
    return html.Section([
        html.Div([
            dcc.RadioItems([ALL, "Weekdays", "Weekends"], ALL, id="report-days",
                           inline=True, className="segments"),
            dcc.Checklist([{"label": "Hide repeated text", "value": "Exclude repeated text"}],
                          [], id="report-repeat"),
        ], className="report-filters"),
        content_layout()
    ], id="citizen-page", hidden=True)


def plot(fig, height=255):
    fig.update_layout(template="plotly_white", height=height,
                      margin=dict(l=8, r=10, t=8, b=8), font=dict(color="#56675e", size=11),
                      legend=dict(orientation="h", x=0, y=-.18, yanchor="top"))
    return dcc.Graph(figure=fig, config={"displayModeBar":False,"responsive":True},
                     style={"height": f"{height}px"})


def chart_card(title, *children):
    return html.Section([html.H2(title), *children], className="panel report-chart")


def ranked_bars(items):
    """Ranked counts share one zero baseline within each chart."""
    if not items:
        return html.P("No reports for these days.")
    maximum = max(count for _, count in items)
    return html.Ol([
        html.Li([
            html.Div([html.Span(label), html.Strong(f"{count:,}")], className="report-bar-caption"),
            html.Div(html.I(style={"width": f"{100 * count / maximum:.2f}%"}),
                     className="report-bar-track", **{"aria-hidden":"true"}),
        ]) for label, count in items
    ], className="report-bars")


def geography(rows):
    cells=defaultdict(list)
    for r in rows:
        cells[math.floor(r["lon"]/.012),math.floor(r["lat"]/.012)].append(r)
    fig=go.Figure()
    xs,ys=[],[]
    for _,_,polygons in BOUNDARIES:
        for ring in polygons:
            xs.extend([xy[0] for xy in ring]+[None]);ys.extend([xy[1] for xy in ring]+[None])
    fig.add_scatter(x=xs,y=ys,mode="lines",line=dict(color="#c7d5dc",width=.7),hoverinfo="skip",showlegend=False)
    for group,color in COLORS.items():
        pts=[]
        for (x,y),reports in cells.items():
            if Counter(r["group"] for r in reports).most_common(1)[0][0]==group:
                pts.append(((x+.5)*.012,(y+.5)*.012,len(reports)))
        if pts:
            fig.add_scatter(name=group,x=[p[0] for p in pts],y=[p[1] for p in pts],mode="markers",
                            marker=dict(size=[5+4*math.sqrt(p[2]) for p in pts],color=color,opacity=.76),
                            customdata=[p[2] for p in pts],hovertemplate="%{customdata} reports<extra>%{fullData.name}</extra>")
    fig.update_xaxes(visible=False);fig.update_yaxes(visible=False,scaleanchor="x",scaleratio=1.03)
    return plot(fig,365)


def render(rows, day, mode, hour_category, status_filter, table):
    rows=[r for r in rows if day==ALL or (day=="Weekends")==(datetime.fromisoformat(r["time"]).weekday()>=5)]
    signals=[r for r in rows if r["category"] in SIGNALS]
    progress=sum(r["status"]=="In progress" for r in rows)
    durations=[r["days"] for r in rows if r["days"] is not None]
    linked=sum(r["cam"] is not None for r in rows)
    kpis = [
        ("Resident reports", f"{len(rows):,}", "Citywide"),
        ("Traffic-light issues", f"{len(signals):,}", "As the main issue"),
        ("Still in progress", f"{progress:,}", "At last update"),
        ("Typical time to close", f"{median(durations):.1f} days" if durations else "—",
         f"Median of {len(durations):,} closed reports"),
    ]
    cards = html.Div([
        html.Article([html.Span(label), html.Strong(value), html.Small(note)], className="report-kpi")
        for label, value, note in kpis
    ], className="report-kpis")
    by_dist=defaultdict(list)
    for r in rows:by_dist[r["district"]].append(r)
    districts=[]
    for name,rs in sorted(by_dist.items(),key=lambda x:(-len(x[1]),x[0]))[:5]:
        cat,n=counts(rs).most_common(1)[0];districts.append([name,len(rs),CATEGORY_LABELS.get(cat, cat),f"{n/len(rs):.0%}"])
    mention_mode=mode=="All mentions"
    tally=counts(rows,mention_mode)
    cats=sorted(tally,key=lambda c:(-tally[c],c))
    district_chart = html.Div([
        ranked_bars([(district, count) for district, count, _, _ in districts]),
        html.Details([html.Summary("Leading issue by district"),
                      table(["District","Reports","Main issue","Share of district reports"], districts)],
                     className="report-inline-details"),
    ])
    issue_chart = ranked_bars([(CATEGORY_LABELS.get(c, c), tally[c]) for c in cats])
    fig = go.Figure()
    series = [("All reports", rows, "#6a7780")]
    if hour_category:
        subset = [r for r in rows if (hour_category in r["mentions"] if mention_mode else r["category"]==hour_category)]
        series.append((CATEGORY_LABELS.get(hour_category,hour_category), subset, "#28805f"))
    for name, subset, color in series:
        h = Counter(datetime.fromisoformat(r["time"]).hour for r in subset)
        fig.add_scatter(name=name, x=list(range(24)), y=[h[i] for i in range(24)],
                        mode="lines+markers", line=dict(color=color, width=2),
                        marker=dict(size=4), hovertemplate="%{x:02d}:00 · %{y} reports<extra>%{fullData.name}</extra>")
    fig.update_xaxes(tickvals=[0,4,8,12,16,20,23], ticktext=["00h","04h","08h","12h","16h","20h","23h"],
                     gridcolor="#edf0ec")
    fig.update_yaxes(rangemode="tozero", gridcolor="#edf0ec", title="Reports")
    for a,b in [(7,10),(16,20)]:
        fig.add_vrect(x0=a-.5,x1=b-.5,fillcolor="#d4e7d9",opacity=.35,line_width=0,layer="below")
    statuses=[]
    for c in CATEGORIES:
        rs=[r for r in rows if r["category"]==c]
        if not rs:continue
        finished=sum(r["status"]=="Closed" for r in rs)
        ds=[r["days"] for r in rs if r["days"] is not None]
        statuses.append([CATEGORY_LABELS[c],len(rs),finished,f"{finished/len(rs):.1%}",f"{median(ds):.1f} days" if ds else "—"])
    selected=[r for r in signals if status_filter=="All" or r["status"]==status_filter or r["category"]==status_filter]
    tickets=[[r["id"],r["time"][:16].replace("T"," "),r["district"],CATEGORY_LABELS[r["category"]],r["status"],
              f"#{r['cam']} · {r['distance']} m" if r["distance"] is not None else "—"]
             for r in sorted(selected,key=lambda x:x["time"],reverse=True)]
    if rows and all(r["status"]=="Unknown" for r in rows):
        cards.children[2].children[1].children = "—"
    return (cards, district_chart, plot(fig, 250), geography(rows), issue_chart,
            table(["Main issue","Reports","Closed","% closed","Typical time to close"],statuses),
            table(["Report ID","Time reported","District","Main issue","Status","Nearest camera"],tickets) if tickets else html.P("No traffic-light reports match this filter."),
            f"{linked:,} of {len(rows):,} reports within 500 m of a study camera")


def content_layout():
    issue_options = [{"label": CATEGORY_LABELS[c], "value": c} for c in CATEGORIES]
    status_options = [
        {"label": "All traffic-light reports" if c=="All" else CATEGORY_LABELS.get(c,c), "value": c}
        for c in ["All", *CATEGORIES[:3], "In progress", "Closed"]
    ]
    return html.Div([
        html.Div(id="citizen-kpis"),
        html.Div([
            chart_card("Most reported districts", html.Small("Top five by report count"),
                       html.Div(id="district-reports")),
            chart_card("Reports by time of day",
                       html.Div([html.Label("Compare topic", htmlFor="report-hour-cat"),
                                 dcc.Dropdown(issue_options, CATEGORIES[3], id="report-hour-cat", clearable=True)],
                                className="report-topic-picker"),
                       html.Div(id="report-hours"), html.Small("Bangkok time · shading marks rush hours")),
        ], className="report-chart-pair"),
        html.Div([
            chart_card("Reported issues",
                       dcc.RadioItems([{"label":"Main issue","value":"Main category"},
                                       {"label":"All mentions","value":"All mentions"}],
                                      "Main category", id="report-mode", inline=True, className="segments"),
                       html.Div(id="report-types")),
            chart_card("Report locations", html.Small("Larger circles = more reports · color = leading topic"),
                       html.Div(id="report-geo"),html.Small(id="report-links")),
        ], className="report-chart-pair"),
        html.Details([html.Summary("Traffic-light case records"),
                      html.Div([dcc.Dropdown(status_options, "All", id="report-case-filter", clearable=False),
                                html.Div(id="report-tickets")])], className="panel report-disclosure"),
        html.Details([html.Summary("Closure rates by issue"),html.Div(id="report-states")],
                     className="panel report-disclosure"),
        html.Details([html.Summary("How reports are counted"),
                      html.Ul([
                          html.Li("One report counts once under its main issue. All mentions counts it once in each topic it covers. A jam blamed on signal timing counts under timing in the main-issue view."),
                          html.Li("Hide repeated text removes later word-for-word copies, including from the Overview and Camera map. Several reports can describe one incident."),
                          html.Li("Each map circle covers about 1.3 km. Citywide totals include every selected report. The nearest camera within 500 m provides a location reference. A dash means no camera matched."),
                          html.Li("Typical time to close is the middle recorded duration among closed reports."),
                      ])], className="panel report-disclosure")
    ])
