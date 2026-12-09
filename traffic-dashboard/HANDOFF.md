# Bangkok CCTV dashboard

[Overview](http://127.0.0.1:8050/) · [Survey ranking](http://127.0.0.1:8050/rankings) · [Camera map](http://127.0.0.1:8050/map) · [Rainfall](http://127.0.0.1:8050/rainfall)

Run `.venv/bin/python traffic-dashboard/app.py` from the project root. The English-language Dash app runs locally. The HTML launchers open the same server.

## Active data

- **data/cameras_matched.csv** contains 100 unique camera IDs (78 valid and 22 invalid by camera_angle_valid). The valid subset supplies camera IDs, locations, coordinates, group assignments and intersection matches. Use camera_group as supplied: 18 adaptive candidates, 51 other signal candidates and 9 neither. The 18 adaptive cameras have 14 distinct matched_intersection_name values. The other 60 have no assigned intersection. The nearest adaptive signal is not an assignment. Internal camera IP addresses are not exposed in the app.
- **data/hourly_traffic_final.csv** contains 10,728 rows from 100 camera IDs during 25–31 August 2026. Join by camera_id. Of these rows, 8,367 belong to valid cameras. Of the joined rows, 65 have missing hourly_traffic_class, leaving 8,302 classified camera-hours, including 7,352 in signal areas. Low is a valid observation. The 22 IDs flagged invalid are counted separately in Overview and excluded from spatial and group analysis.
- **data/rain_by_camera_bma_gauges_2026-08-25_to_31.csv** supplies the retained BMA gauge readings. Match Bangkok hour-start and camera ID to the new inventory and hourly traffic. Gauge readings can be shared across cameras. Optional uploads override the bundled rain data for the current page session.

## Interpretation

The map shows all 78 inventory cameras, with actual camera coordinates. Its time interval includes the start and excludes the end. The street basemap is bundled locally.

The hourly traffic profile weights cameras equally within each signal group. Installation candidates are ranked by individual camera because their intersection match is blank. Adaptive review groups cameras by the supplied intersection match. The rush/off-peak multiplier divides the rush-hour Medium/High rate by the off-peak Medium/High rate using paired cameras, with a zero denominator excluded. Rush intervals are 07:00–10:00 and 16:00–20:00 Bangkok time. The adaptive review threshold is Q3 + 1.5 × IQR. Distance weights are not used in either ranking.

Rainfall comparisons use 69 signal-area cameras. Match rainy camera-hours to dry observations from the same camera, clock hour and weekday/weekend type. Rank only named intersections in the intersection chart. The peak-rainfall card uses gauge observations, and the onset chart uses complete seven-hour camera episodes. Traffic metrics use the frequency of Medium or High hours among classified observations. A separate map layer uses High hours only. Speed, delay and causal effects require additional evidence.

The historical proximity CSVs, review workbook, and old hourly data are not inputs to the current dashboard.

## Citizen complaints

The local /complaints page uses data/traffic_complaints_2026-08-25_to_31.csv and reconciles main categories, all mentions, nonrepeated texts and closed reports against data/category_summary.csv at startup. It defaults to the full week and includes repeated submissions. The repeat filter is shared with the overview and camera map; the complaint page has its own day selector. Timestamps without offsets in the Traffy export are interpreted as local Bangkok time.

Use ticket coordinates for geography. Assign each report to at most one valid camera within 500 m (nearest straight-line distance; lowest numeric camera ID breaks an exact tie). Retain unlinked tickets in citywide totals. The geographic chart aggregates actual report coordinates in 0.012-degree cells and uses simplified Bangkok district outlines. Medians use the provided duration_minutes_total for closed cases with recorded durations. Exact-text deduplication alone cannot identify unique incidents.
