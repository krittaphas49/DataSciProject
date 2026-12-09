"""
Scrape Bangkok Traffy Fondue complaints for one week.

Source: the public API behind https://bangkok.traffy.in.th (the BMA x Traffy
complaint map). Open the site, press F12 > Network, and you will see the page
calling the same address used below.

Output: traffy_bangkok_2026-08-25_to_31.csv   (every complaint that week)
        traffy_traffic_2026-08-25_to_31.csv   (only traffic-related ones)

Run:  pip install requests pandas
      python data_collection/scrape_traffy.py
"""
import time
from pathlib import Path

import pandas as pd
import requests

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
URL = "https://api.traffy.in.th/postgrest/rpc/get_bkk_geojson_feed"
START = "2026-08-25 00:00:00"
END = "2026-08-31 23:59:59"
PAGE = 1000                     # rows per request

s = requests.Session()
s.headers["User-Agent"] = "Mozilla/5.0 (course project, DS-ICE Chulalongkorn)"


# ---------------------------------------------------------------------------
# STEP 1  Download every complaint in the date range, 1,000 at a time
# p_limit = how many rows, p_offset = how many to skip (paging)
# ---------------------------------------------------------------------------
rows, offset = [], 0
while True:
    params = {"start": START, "end": END, "p_limit": PAGE, "p_offset": offset}
    r = s.get(URL, params=params, timeout=120)
    r.raise_for_status()
    data = r.json() or {}
    feats = data.get("features") or []
    if offset == 0:
        print("total complaints in range:", data.get("total"))
    if not feats:
        break
    for f in feats:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        rows.append({
            "ticket_id": p.get("ticket_id"),
            "timestamp": p.get("timestamp"),
            "type": p.get("type"),                   # main problem type
            "problem_type": p.get("problem_type_fondue"),
            "description": p.get("description"),
            "district": p.get("district"),
            "subdistrict": p.get("subdistrict"),
            "address": p.get("address"),
            "lat": lat, "lon": lon,
            "state": p.get("state"),                 # e.g. เสร็จสิ้น, กำลังดำเนินการ
            "timestamp_finished": p.get("timestamp_finished"),
            "duration_minutes_finished": p.get("duration_minutes_finished"),
            "count_reopen": p.get("count_reopen"),
        })
    print(f"  got {len(rows)} rows")
    offset += PAGE
    time.sleep(1)                                    # be polite to the server

df = pd.DataFrame(rows).drop_duplicates("ticket_id")
df.to_csv(DATA_DIR / "traffy_bangkok_2026-08-25_to_31.csv", index=False, encoding="utf-8-sig")
print("saved all complaints:", len(df))


# ---------------------------------------------------------------------------
# STEP 2  Keep only traffic-related complaints
# Traffy's own categories ถนน (road), จราจร (traffic) and ทางเท้า (footpath)
# are a starting point. Your team's cleaning rules then sort them into the
# 10 dashboard topics (jam, light timing, faulty light, ...).
# ---------------------------------------------------------------------------
traffic_types = ["จราจร", "ถนน", "ทางเท้า", "กีดขวาง", "ป้าย"]
mask = df["type"].fillna("").str.contains("|".join(traffic_types)) | \
       df["problem_type"].astype(str).str.contains("จราจร")
traffic = df[mask]
traffic.to_csv(DATA_DIR / "traffy_traffic_2026-08-25_to_31.csv", index=False, encoding="utf-8-sig")
print("saved traffic complaints:", len(traffic))
