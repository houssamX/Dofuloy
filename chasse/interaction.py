import json, math, random
from pathlib import Path
from PIL import Image


def saved_points(path, window_size):
    """Saved calibration for exactly this window size, as (points, chat_dropped).

    Returns None when there is nothing usable. An invalid chat zone is dropped
    so the user sets it again instead of failing on every later key press.
    """
    try:
        config = json.loads(Path(path).read_text())
        if config["window_size"] != list(window_size):
            return None
        points = {k: tuple(v) for k, v in config["points"].items()}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    dropped = False
    if {"chat_tl", "chat_br"} <= set(points):
        try:
            chat_target(points)
        except (ValueError, TypeError):
            del points["chat_tl"], points["chat_br"]
            dropped = True
    return points, dropped


def chat_target(points, rng=random):
    """Random point between two marks the user placed inside the chat input.

    The marks may be given in either order and at any heights: every point
    between two points inside the input is itself inside the input.
    """
    (ax, ay), (bx, by) = points["chat_tl"], points["chat_br"]
    x1, x2 = sorted((ax, bx))
    y1, y2 = sorted((ay, by))
    if x2 - x1 < 12:
        raise ValueError(
            "Chat zone too narrow: F9 and F10 must be at least 12 px apart "
            f"horizontally, but they are {x2 - x1} px apart"
        )
    margin = min(2, (y2 - y1) // 2)
    return rng.randint(x1 + 4, x2 - 4), rng.randint(y1 + margin, y2 - margin)


def curved_path(start, end, rng=random):
    x, y = start
    ex, ey = end
    dx, dy = ex - x, ey - y
    dist = math.hypot(dx, dy)
    duration = rng.uniform(0.22, 0.48) + min(dist / 6000, 0.22)
    bend = rng.uniform(-1, 1) * min(55, dist * 0.15)
    nx, ny = (-dy / max(dist, 1), dx / max(dist, 1))
    c1 = (x + dx * 0.3 + nx * bend, y + dy * 0.3 + ny * bend)
    c2 = (x + dx * 0.7 + nx * bend, y + dy * 0.7 + ny * bend)
    steps = max(12, round(duration * 70))
    result = []
    for i in range(1, steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)
        u = 1 - t
        result.append(
            (
                round(
                    u**3 * x + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * ex
                ),
                round(
                    u**3 * y + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * ey
                ),
                duration / steps,
            )
        )
    return result


def _validated_blue(r, g, b):
    """Pin of a flag the game marked VALIDÉ, measured as (121, 196, 228)."""
    return b > 170 and g > 140 and r < 175 and b - r > 50


def pin_mask(image, validated=False):
    return {
        (x, y)
        for y in range(image.height)
        for x in range(image.width)
        if (
            lambda r, g, b: (min(r, g, b) > 175 and max(r, g, b) - min(r, g, b) < 65)
            or (r > 185 and g > 135 and b < 135)
            or (validated and _validated_blue(r, g, b))
        )(*image.getpixel((x, y))[:3])
    }


def _silhouette(reference, w, h):
    """Template foreground, trimmed to its own bounds and resized to w x h."""
    ref = pin_mask(reference)
    box = (
        min(x for x, y in ref),
        min(y for x, y in ref),
        max(x for x, y in ref) + 1,
        max(y for x, y in ref) + 1,
    )
    return pin_mask(reference.crop(box).resize((w, h), Image.Resampling.NEAREST))


def _on_dark_panel(image, x1, y1, x2, y2):
    """True when the 2 px ring around a box is the hunt panel's dark background."""
    ring = [
        image.getpixel((x, y))
        for x in range(max(0, x1 - 2), min(image.width, x2 + 2))
        for y in range(max(0, y1 - 2), min(image.height, y2 + 2))
        if not (x1 <= x < x2 and y1 <= y < y2)
    ]
    return bool(ring) and sum(max(c[:3]) < 95 for c in ring) >= 0.85 * len(ring)


def _components(mask):
    while mask:
        seed = mask.pop()
        todo = [seed]
        comp = [seed]
        while todo:
            x, y = todo.pop()
            for n in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if n in mask:
                    mask.remove(n)
                    todo.append(n)
                    comp.append(n)
        yield comp


def _dim_white_pin(image, placed, reference):
    """Find one low-contrast white pin in the next row of a known flag column."""
    x, y = placed[-1][:2]
    step_min, step_max = 16, 45
    if len(placed) > 1:
        step = y - placed[-2][1]
        step_min, step_max = max(step_min, step - 6), min(step_max, step + 6)
    left, right = max(0, x - 12), min(image.width, x + 13)
    top, bottom = max(0, y + step_min - 12), min(image.height, y + step_max + 13)
    region = image.crop((left, top, right, bottom))
    mask = set()
    for dy in range(region.height):
        for dx in range(region.width):
            color = region.getpixel((dx, dy))
            if min(color) >= 145 and max(color) - min(color) <= 32:
                mask.add((dx, dy))

    candidates = []
    for comp in _components(mask):
        if len(comp) < 20:
            continue
        x1, x2 = min(a for a, _ in comp), max(a for a, _ in comp) + 1
        y1, y2 = min(b for _, b in comp), max(b for _, b in comp) + 1
        w, h = x2 - x1, y2 - y1
        cx, cy = left + round((x1 + x2 - 1) / 2), top + round((y1 + y2 - 1) / 2)
        if abs(cx - x) > 4 or not step_min <= cy - y <= step_max:
            continue
        if not (6 <= w <= 20 and 8 <= h <= 26 and 0.45 < w / h < 0.95):
            continue
        if not _on_dark_panel(image, left + x1, top + y1, left + x2, top + y2):
            continue
        actual = {(a - x1, b - y1) for a, b in comp}
        template = _silhouette(reference, w, h)
        score = len(actual & template) / len(actual | template)
        if score >= 0.86:
            candidates.append((cx, cy, False, score))
    return candidates


def detect_flags(image, confirmed):
    """Find the white pin to click: `confirmed` placed pins, then exactly one white.

    A placed pin is yellow, or blue once the game has marked the flag VALIDÉ.
    """
    template = Image.open(Path(__file__).parent / "assets/flag.png").convert("RGB")
    yellow_template = Image.open(
        Path(__file__).parent / "assets/flag_yellow.png"
    ).convert("RGB")
    image = image.convert("RGB")
    mask = pin_mask(image, validated=True)
    found = []
    for comp in _components(mask):
        if len(comp) < 20:
            continue
        x1 = min(x for x, y in comp)
        x2 = max(x for x, y in comp) + 1
        y1 = min(y for x, y in comp)
        y2 = max(y for x, y in comp) + 1
        w, h = x2 - x1, y2 - y1
        # On a small game window (about 1366 px wide) a pin is only 6 x 8 px.
        small = h == 8
        if not (6 <= w <= 20 and 8 <= h <= 26 and 0.45 < w / h < 0.95):
            continue
        pixels = [image.getpixel(p) for p in comp]
        blue = sum(_validated_blue(*c) for c in pixels) > len(comp) * 0.5
        yellow = not blue and sum(c[2] < 135 for c in pixels) > len(comp) * 0.5
        actual = {(x - x1, y - y1) for x, y in comp}

        def match(reference):
            target = _silhouette(reference, w, h)
            return len(actual & target) / len(actual | target)

        if blue or small:
            # No dedicated template: a blue pin, and any pin at the small size,
            # may match either reference silhouette.
            score = max(match(template), match(yellow_template))
        else:
            score = match(yellow_template if yellow else template)
        # Yellow pins can lose a rim pixel at the current game UI scale.
        # Keep count, spacing, alignment and color-order checks below.
        threshold = 0.74 if small or not (yellow or blue) else 0.72
        if score < threshold:
            continue
        # So few pixels say little about shape: also require the panel background.
        if small and not _on_dark_panel(image, x1, y1, x2, y2):
            continue
        found.append(
            (round((x1 + x2 - 1) / 2), round((y1 + y2 - 1) / 2), yellow or blue, score)
        )
    groups = []
    for item in sorted(found, key=lambda f: f[1]):
        group = next((g for g in groups if abs(g[0][0] - item[0]) <= 4), None)
        if group is None:
            groups.append([item])
        else:
            group.append(item)
    valid = []
    for g in groups:
        if len(g) != confirmed + 1:
            continue
        if not all(16 <= b[1] - a[1] <= 45 for a, b in zip(g, g[1:])):
            continue
        if not all(p[2] for p in g[:-1]) or g[-1][2]:
            continue
        valid.append(g)
    if not valid and confirmed:
        dim_matches = []
        for g in groups:
            if len(g) != confirmed or not all(p[2] for p in g):
                continue
            if not all(16 <= b[1] - a[1] <= 45 for a, b in zip(g, g[1:])):
                continue
            candidates = _dim_white_pin(image, g, template)
            found.extend(candidates)
            dim_matches.extend(g + [candidate] for candidate in candidates)
        if len(dim_matches) == 1:
            valid = dim_matches

    # Ignore a weaker UI lookalike only with a clear confidence margin.
    if len(valid) > 1:
        ranked = sorted(valid, key=lambda g: min(p[3] for p in g), reverse=True)
        best = min(p[3] for p in ranked[0])
        runner_up = min(p[3] for p in ranked[1])
        if best >= 0.90 and best - runner_up >= 0.12:
            valid = [ranked[0]]
    if len(valid) != 1:
        raise ValueError(
            f"Flags ambiguous/missing: expected {confirmed} placed (yellow or blue) + 1 white; candidates={found}"
        )
    return valid[0][-1][:2], valid[0]
