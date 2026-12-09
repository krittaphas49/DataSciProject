"""Draw Camera 88 obstacle polygons without changing the road ROI or source images.

Left click: add point. Right click: finish polygon (then draw another if needed).
U: undo last point. D: delete last finished polygon. S: save. Q/Esc: cancel.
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

from pipeline.road_coverage import camera_id_for, load_rois, save_camera_roi
from preprocessing.select_road_roi import draw_preview, pixels_from_saved
from src.classification.traffic_classifier import parse_image_path


ROOT = Path(__file__).resolve().parents[1]
MASK_FILE = ROOT / "config/obstacle_masks.json"
DEFAULT_IMAGE = ROOT / "cctv_images/88/88_แยกจันทน์-สาธุประดิษฐ์-ด้านถ_รถมุ่งหน้าไปแยกจันทน์-นราธิ_20260828_122040.jpg"
DISPLAY_SCALE = 2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE,
                        help="Optional alternate original Camera 88 frame")
    parser.add_argument("--check", action="store_true",
                        help="Check image, saved polygons, and OpenCV installation without opening a window")
    args = parser.parse_args()

    image_path = args.image.resolve()
    if camera_id_for(image_path) != "88" or parse_image_path(image_path)[0] != "88":
        parser.error("The image must be an original Camera 88 file in cctv_images/88")
    with Image.open(image_path) as source:
        image = cv2.cvtColor(np.asarray(ImageOps.exif_transpose(source).convert("RGB")),
                             cv2.COLOR_RGB2BGR)
    height, width = image.shape[:2]
    saved = load_rois(MASK_FILE).get("88")
    polygons = pixels_from_saved(saved, width, height) if saved else []
    current: list[tuple[int, int]] = []
    print(f"Image: {image_path} ({width} x {height})")
    print(f"Existing obstacle polygons: {len(polygons)}")
    print(f"Save location: {MASK_FILE}")
    if args.check:
        print("Image and polygon configuration loaded; OpenCV", cv2.__version__)
        return

    window = "Camera 88 obstacle mask"

    def on_mouse(event: int, x: int, y: int, flags: int, userdata: object) -> None:
        point = (x // DISPLAY_SCALE, y // DISPLAY_SCALE)
        if event == cv2.EVENT_LBUTTONDOWN and 0 <= point[0] < width and 0 <= point[1] < height:
            current.append(point)
        elif event == cv2.EVENT_RBUTTONDOWN:
            if len(current) >= 3:
                polygons.append(current.copy())
                current.clear()
            elif current:
                print("A polygon needs at least three points.")

    cv2.namedWindow(window, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(window, on_mouse)
    print(__doc__)
    print("The display is enlarged 2x; saved points use the original image coordinates.")
    try:
        while True:
            preview = draw_preview(image, polygons, current)
            cv2.imshow(window, cv2.resize(preview, (width * DISPLAY_SCALE,
                                                    height * DISPLAY_SCALE),
                                          interpolation=cv2.INTER_NEAREST))
            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27):
                print("Canceled; no obstacle mask was saved.")
                break
            if key == ord("u"):
                if current:
                    current.pop()
                elif polygons:
                    current.extend(polygons.pop())
                    current.pop()
            elif key == ord("d") and polygons:
                polygons.pop()
            elif key == ord("s"):
                if current:
                    if len(current) < 3:
                        print("Add at least three points, or press U to remove unfinished points.")
                        continue
                    polygons.append(current.copy())
                    current.clear()
                if not polygons:
                    print("Draw at least one obstacle polygon before saving.")
                    continue
                save_camera_roi("88", polygons, width, height, MASK_FILE)
                print(f"Saved {len(polygons)} obstacle polygon(s) to {MASK_FILE}")
                break
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
