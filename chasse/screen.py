"""Capture absolute Windows virtual-desktop coordinates, including other monitors."""

from PIL import ImageGrab, ImageStat


def capture_region(region):
    x, y, w, h = map(int, region)
    if w <= 0 or h <= 0:
        raise ValueError("Invalid screenshot dimensions")
    # PIL Windows adjusts the bbox for the virtual desktop's negative origin.
    return ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)


def require_visible(image):
    rgb = image.convert("RGB")
    if max(ImageStat.Stat(rgb).mean) < 2:
        raise ValueError(
            "Screenshot is black: cannot read VALIDER. Check game visibility/display capture; see validate_search.png in logs."
        )
