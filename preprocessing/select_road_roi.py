"""Click a reusable road polygon for one CCTV camera.

Left click: add a point. Right click: close the polygon. Multiple polygons are
allowed. S: save, U: undo point, D: delete last polygon, C: clear, Q: quit.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageOps

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.road_coverage import ROI_FILE, camera_id_for, load_rois, roi_mask, save_camera_roi


def pixels_from_saved(entry: dict, width: int, height: int) -> list[list[tuple[int, int]]]:
    # Validate dimensions and coordinates with the same function used at inference.
    roi_mask(entry, width, height)
    return [
        [(round(x * (width - 1)), round(y * (height - 1))) for x, y in polygon]
        for polygon in entry["polygons"]
    ]


def draw_preview(image: np.ndarray, polygons: list, current: list) -> np.ndarray:
    frame = image.copy()
    fill = image.copy()
    for polygon in polygons:
        cv2.fillPoly(fill, [np.asarray(polygon, np.int32)], (70, 180, 255))
    frame = cv2.addWeighted(frame, 0.65, fill, 0.35, 0)
    for polygon in polygons:
        cv2.polylines(frame, [np.asarray(polygon, np.int32)], True, (0, 210, 255), 2)
    if current:
        for point in current:
            cv2.circle(frame, point, 4, (0, 255, 0), -1)
        if len(current) > 1:
            cv2.polylines(frame, [np.asarray(current, np.int32)], False, (0, 255, 0), 2)
    return frame


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--roi-file", type=Path, default=ROI_FILE)
    parser.add_argument("--preview-out", type=Path, help="Save a preview of an existing ROI without opening the picker")
    args = parser.parse_args()
    image_path = args.image.resolve()
    camera_id = camera_id_for(image_path)
    with Image.open(image_path) as source:
        image = cv2.cvtColor(np.asarray(ImageOps.exif_transpose(source).convert("RGB")), cv2.COLOR_RGB2BGR)
    height, width = image.shape[:2]
    saved = load_rois(args.roi_file).get(camera_id)
    polygons = pixels_from_saved(saved, width, height) if saved else []
    current: list[tuple[int, int]] = []
    window = f"Road ROI: camera {camera_id}"

    if args.preview_out:
        if not polygons:
            parser.error(f"No saved ROI for camera {camera_id}")
        args.preview_out.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(args.preview_out), draw_preview(image, polygons, current)):
            raise OSError(f"Could not save ROI preview: {args.preview_out}")
        print(f"Saved ROI preview to {args.preview_out}")
        return

    def on_mouse(event: int, x: int, y: int, flags: int, userdata: object) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            current.append((x, y))
        elif event == cv2.EVENT_RBUTTONDOWN and len(current) >= 3:
            polygons.append(current.copy())
            current.clear()

    cv2.namedWindow(window, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(window, on_mouse)
    print(__doc__)
    print("Outline the relevant roadway, including spaces that vehicles may temporarily cover.")
    try:
        while True:
            cv2.imshow(window, draw_preview(image, polygons, current))
            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("u") and current:
                current.pop()
            if key == ord("d") and polygons:
                polygons.pop()
            if key == ord("c"):
                current.clear()
                polygons.clear()
            if key == ord("s"):
                if current:
                    print("Right click to close the current polygon before saving.")
                elif not polygons:
                    print("Select at least one road polygon before saving.")
                else:
                    save_camera_roi(camera_id, polygons, width, height, args.roi_file)
                    print(f"Saved {len(polygons)} road polygon(s) for camera {camera_id} to {args.roi_file}")
                    break
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
