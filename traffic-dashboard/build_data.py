"""Refresh the optional static snapshot using the dashboard's active input files."""
import json
from collections import defaultdict
from pathlib import Path

from analysis import ALL_ROWS, CAMERAS, INVENTORY

hours = sorted({stamp.isoformat() for _, stamp, _ in ALL_ROWS})
index = {stamp: i for i, stamp in enumerate(hours)}
values = defaultdict(list)
for cam, stamp, indicator in ALL_ROWS:
    if cam in CAMERAS:
        values[cam].append([index[stamp.isoformat()], indicator])

snapshot = dict(hours=hours, cameras=[
    dict(id=cam, site=site, adaptive=group=="Near adaptive", values=values[cam])
    for cam, (site, group) in CAMERAS.items() if values[cam]
], total=len(ALL_ROWS), totalCameras=len(INVENTORY))
target = Path(__file__).parent / "dist/data.js"
target.write_text("const DATA=" + json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + ";\n")
