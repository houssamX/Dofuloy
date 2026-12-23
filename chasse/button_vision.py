"""Locate green button candidates; text verification remains mandatory."""

from PIL import ImageOps, ImageEnhance


def green_buttons(image):
    im = image.convert("RGB")
    w, h = im.size
    pixels = im.load()
    mask = set()
    for y in range(h):
        for x in range(w):
            r, g, b = pixels[x, y]
            if (
                g > 100
                and r > 50
                and g > b * 1.45
                and r > b * 1.35
                and 0.55 < r / max(g, 1) < 1.35
            ):
                mask.add((x, y))
    boxes = []
    while mask:
        seed = mask.pop()
        stack = [seed]
        component = [seed]
        while stack:
            x, y = stack.pop()
            for pt in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if pt in mask:
                    mask.remove(pt)
                    stack.append(pt)
                    component.append(pt)
        if len(component) < 450:
            continue
        x1 = min(x for x, y in component)
        x2 = max(x for x, y in component) + 1
        y1 = min(y for x, y in component)
        y2 = max(y for x, y in component) + 1
        if 45 <= x2 - x1 <= 180 and 15 <= y2 - y1 <= 65:
            boxes.append((x1, y1, x2, y2))
    return sorted(boxes)


def validate_hits(image, read_text):
    hits = []
    observations = []
    for box in green_buttons(image):
        crop = image.crop(box)
        crop = ImageEnhance.Contrast(ImageOps.grayscale(crop)).enhance(2)
        crop = crop.resize((crop.width * 4, crop.height * 4))
        text = read_text(crop).strip().upper()
        observations.append({"box": box, "text": text})
        if text == "VALIDER":
            hits.append(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2))
    return hits, observations
