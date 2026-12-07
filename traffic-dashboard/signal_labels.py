"""Labels for the mapped signal groups of cameras contributing to a result."""
from dash import html

from analysis import ADAPT, INVENTORY, NON, OUTSIDE

SIGNAL_BADGES = {
    ADAPT: ("Adaptive signal nearby", "adaptive", "Camera assigned to an intersection classified as adaptive in the signal inventory."),
    NON: ("Other signal nearby", "other", "Within 500 m of a mapped signal with no assigned adaptive intersection."),
    OUTSIDE: ("No mapped signal within 500 m", "outside", "Outside the mapped signal areas in the camera inventory."),
}


def signal_badge(camera_ids):
    groups = {INVENTORY[camera]["group"] for camera in camera_ids}
    badges = [html.Span(label, className=f"signal-badge signal-{style}", title=description)
              for group, (label, style, description) in SIGNAL_BADGES.items() if group in groups]
    return html.Span(badges, className="signal-badges")
