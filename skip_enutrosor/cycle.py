# Dofus cycle. F12 stops immediately; only run with the game visible.
# In Dofus_templates/, use distinct cropped PNGs named <step>_context.png and <step>_target.png.
# Context identifies the screen; target identifies the button or NPC to click.
# Steps: level, result, exit_npc, sortir, door, entry_npc, key, yes, inside.
# The level popup and key confirmation can be skipped. Inside needs only context.
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import time, math, random
from threading import Lock

from chasse.interaction import curved_path

import win32con
import win32gui
import win32ui
try:
    import cv2, numpy as np
    from PIL import ImageGrab
except ImportError:
    raise SystemExit("Dependencies missing: opencv-python, numpy and Pillow")
try: C.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass
u = C.windll.user32
u.GetForegroundWindow.restype = W.HWND
u.IsWindow.argtypes = [W.HWND]
u.IsWindow.restype = W.BOOL
u.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]
u.PrintWindow.restype = W.BOOL
u.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
u.GetCursorPos.argtypes = [C.POINTER(W.POINT)]
u.SetCursorPos.argtypes = [C.c_int, C.c_int]
u.GetAsyncKeyState.argtypes = [C.c_int]
u.GetAsyncKeyState.restype = C.c_short
ROOT = Path(__file__).resolve().parent / "Dofus_templates"
NAMES = ["level", "result", "exit_npc", "sortir", "door", "entry_npc", "key", "yes", "inside"]
THRESHOLD = 0.91
POLL_INTERVAL = 0.03
CLICK_HOLD = 0.02
GAME = None
STOP = None
RUN_LOCK = Lock()
def load_templates():
    data = {}
    for name in NAMES:
        kinds = ("context",) if name == "inside" else ("context", "target")
        paths = [ROOT / (name + "_" + kind + ".png") for kind in kinds]
        if name == "level" and not any(p.exists() for p in paths): continue
        for kind, path in zip(kinds, paths):
            if not path.is_file(): raise SystemExit("Missing image: " + str(path))
            image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if image is None or min(image.shape) < 8 or image.std() < 5:
                raise SystemExit("Invalid or uninformative image: " + str(path))
            data[(name, kind)] = image
    for kind in ("context", "target"):
        path = ROOT / f"result_{kind}_alt.png"
        image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if image is None or min(image.shape) < 8 or image.std() < 5:
            raise SystemExit("Invalid or missing result template: " + str(path))
        data[("result", kind, "alt")] = image
    return data


def check():
    if (STOP is not None and STOP.is_set()) or u.GetAsyncKeyState(0x7B) & 0x8000:
        raise InterruptedError("Cycle stopped")
    if GAME and not u.IsWindow(GAME):
        raise RuntimeError("Game window closed")


class FocusLost(Exception):
    """Abort a foreground mouse movement if the user switches windows."""


class PointerBusy(Exception):
    """A drag or movement interrupted the approach. Reacquire before clicking."""


class BackgroundUnavailable(Exception):
    """Windows could not supply a usable frame of the selected window."""


def require_foreground():
    check()
    if u.GetForegroundWindow() != GAME:
        raise FocusLost


def capture_background(width, height):
    if win32gui.IsIconic(GAME):
        raise BackgroundUnavailable
    window_dc = win32gui.GetWindowDC(GAME)
    if not window_dc:
        raise BackgroundUnavailable
    source = memory = bitmap = old_bitmap = None
    try:
        source = win32ui.CreateDCFromHandle(window_dc)
        memory = source.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(source, width, height)
        old_bitmap = memory.SelectObject(bitmap)
        if not u.PrintWindow(GAME, memory.GetSafeHdc(), 2):
            raise BackgroundUnavailable
        pixels = np.frombuffer(bitmap.GetBitmapBits(True), dtype=np.uint8)
        if pixels.size != width * height * 4:
            raise BackgroundUnavailable
        frame = cv2.cvtColor(pixels.reshape(height, width, 4), cv2.COLOR_BGRA2GRAY)
        if frame.max() - frame.min() < 5:
            raise BackgroundUnavailable
        return frame
    finally:
        if memory is not None:
            if old_bitmap is not None:
                memory.SelectObject(old_bitmap)
            memory.DeleteDC()
        if bitmap is not None and bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())
        win32gui.ReleaseDC(GAME, window_dc)


def screenshot():
    check()
    r = W.RECT()
    if not u.GetWindowRect(GAME, C.byref(r)):
        raise RuntimeError("Game window not found")
    width, height = r.right - r.left, r.bottom - r.top
    if width <= 0 or height <= 0:
        raise RuntimeError("Invalid game window")
    if u.GetForegroundWindow() == GAME and not win32gui.IsIconic(GAME):
        image = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
        check()
        if u.GetForegroundWindow() == GAME:
            frame = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2GRAY)
            return frame, (r.left, r.top)
    try:
        frame = capture_background(width, height)
    except win32ui.error as error:
        raise BackgroundUnavailable from error
    check()
    return frame, (r.left, r.top)


# Search a small preview first. Only a candidate verified at native resolution
# may be clicked. Text and world sprites can have different scaling.
COARSE_SCALES = tuple(range(65, 156, 5)) + (111,)


def _candidates(preview, pattern, reduction):
    h, w = pattern.shape
    peaks = []
    sizes = set()
    for percent in COARSE_SCALES:
        check()
        scale = percent / (100 * reduction)
        size = round(w * scale), round(h * scale)
        sw, sh = size
        if size in sizes or sw > preview.shape[1] or sh > preview.shape[0] or min(size) < 3:
            continue
        sizes.add(size)
        small = cv2.resize(pattern, size, interpolation=cv2.INTER_AREA)
        heat = cv2.matchTemplate(preview, small, cv2.TM_CCOEFF_NORMED)
        for _ in range(2):
            _, score, _, (x, y) = cv2.minMaxLoc(heat)
            if score < 0.40 or not math.isfinite(score):
                break
            peaks.append((score, percent, (x + sw / 2) * reduction, (y + sh / 2) * reduction))
            cv2.rectangle(heat, (x - sw // 2, y - sh // 2), (x + sw // 2, y + sh // 2), -1, -1)

    # Nearby scales typically give many matches for the same object.
    centers = []
    for score, percent, cx, cy in sorted(peaks, reverse=True):
        if any(abs(cx - x) < w * 0.25 and abs(cy - y) < h * 0.25
               and abs(percent - size) <= 5 for x, y, size in centers):
            continue
        yield percent, cx, cy
        centers.append((cx, cy, percent))
        if len(centers) >= 8:
            break


def _refine(frame, pattern, percent, cx, cy):
    h, w = pattern.shape
    best = None
    for offset in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5):
        check()
        scale = (percent + offset) / 100
        sw, sh = round(w * scale), round(h * scale)
        x1, y1 = max(0, round(cx - sw / 2) - 8), max(0, round(cy - sh / 2) - 8)
        local = frame[y1:round(cy + sh / 2) + 8, x1:round(cx + sw / 2) + 8]
        if local.shape[0] < sh or local.shape[1] < sw:
            continue
        method = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
        part = cv2.resize(pattern, (sw, sh), interpolation=method)
        heat = cv2.matchTemplate(local, part, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(heat)
        if score >= THRESHOLD and (best is None or score > best[0]):
            best = score, x1 + x, y1 + y, sw, sh
            if score > 0.99:
                break
    return best


def _preview(frame):
    h, w = frame.shape
    reduction = 3 if w <= 1280 else 4
    size = (max(1, round(w / reduction)), max(1, round(h / reduction)))
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA), reduction


def locate(frame, *patterns, preview=None):
    if preview is None:
        preview = _preview(frame)
    small, reduction = preview
    best = None
    for pattern in patterns:
        for candidate in _candidates(small, pattern, reduction):
            if best is not None:
                _, bx, by, bw, bh = best
                _, cx, cy = candidate
                if abs(cx - bx - bw / 2) < bw / 4 and abs(cy - by - bh / 2) < bh / 4:
                    continue
            hit = _refine(frame, pattern, *candidate)
            if hit is None:
                continue
            if best is not None:
                _, bx, by, bw, bh = best
                _, x, y, w, h = hit
                if (abs(x + w / 2 - bx - bw / 2) > max(w, bw) / 2
                        or abs(y + h / 2 - by - bh / 2) > max(h, bh) / 2):
                    return None
            if best is None or hit[0] > best[0]:
                best = hit
    return best[1:] if best else None


def absolute(box, origin):
    if box is None: return None
    x, y, w, h = box
    return x + origin[0], y + origin[1], w, h


# Use the actual answer text, not the width or hover colour of a dialogue row.
DIALOGS = {
    "sortir": ("sortir", ("mercipour", "koffrerie", "peutetresortir")),
    "key": ("donnerlaclefetentrer", ("bonjourbonjour", "fabriquedemallefisk")),
    "yes": ("oui", ("vraimentutiliseruneclef", "utiliseruneclefpourentrer")),
}


def _letters(image):
    return cv2.boundingRect(cv2.threshold(image, 148, 255, cv2.THRESH_BINARY)[1])


def _text_rows(frame):
    # Join letters and words on the same line, keeping separate choices apart.
    white = cv2.threshold(frame, 148, 255, cv2.THRESH_BINARY)[1]
    rows = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3, 13), np.uint8))
    # The white outlines around the question and answers enclose the text.
    # Include nested contours or the outlines hide every label inside them.
    contours, _ = cv2.findContours(rows, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if 5 <= h <= 30 and w >= 10 and x >= 3 and y >= 3:
            patch = frame[y-3:y+h+3, x-3:x+w+3]
            if cv2.countNonZero(cv2.inRange(patch, 0, 144)) > patch.size * 0.45:
                yield x, y, w, h


def _answer_scale(frame, row, pattern, bounds):
    # Compare only the label. Its final dot may disappear when downscaled.
    x, y, w, h = row
    px, py, pw, ph = bounds
    left, top = max(0, x - 10), max(0, y - 10)
    local = frame[top:y+h+10, left:x+w+18]
    ref = pattern[:, :px+pw+4]
    best = (0, None)
    for percent in range(max(55, round(w / pw * 100) - 9), min(181, round(w / pw * 100) + 25)):
        scale = percent / 100
        scaled = cv2.resize(ref, None, fx=scale, fy=scale)
        part = scaled[round((py-3)*scale):round((py+ph+3)*scale), round((px-3)*scale):]
        if part.shape[0] > local.shape[0] or part.shape[1] > local.shape[1]:
            continue
        score = cv2.matchTemplate(local, part, cv2.TM_CCOEFF_NORMED).max()
        if score > best[0]:
            best = score, scale
            if score > 0.98:
                break
    return best[1] if best[0] >= 0.81 else None


def _above(line, target):
    x, y, w, h = line
    tx, ty, _, th = target
    return (w >= 100 and abs(x - tx) <= max(60, 5 * th)
            and 2 * th <= ty - y <= max(340, 34 * th) and h < th * 2.5)


def _dialog_context(frame, rows, target, pattern, scale):
    # Match just the start of the first line, independent of paragraph wrapping.
    anchor = pattern[:22, :195]
    for x, y, w, h in sorted(rows, key=lambda row: row[1]):
        if not _above((x, y, w, h), target):
            continue
        left, top = max(0, x - 22), max(0, y - 24)
        area = frame[top:y+h+20, left:x+390]
        for percent in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5, -6, 6, -7, 7):
            factor = round(scale * 100 + percent) / 100
            part = cv2.resize(anchor, None, fx=factor, fy=factor)
            ph, pw = part.shape
            if ph > area.shape[0] or pw > area.shape[1]:
                continue
            _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, part, cv2.TM_CCOEFF_NORMED))
            if score >= 0.83:
                return left + dx, top + dy, pw, ph
    return None


def _dialog(name, frame, origin, templates):
    pattern = templates[name, "target"]
    px, py, pw, ph = _letters(pattern)
    rows = list(_text_rows(frame))
    possible, matches = [], []
    for target in rows:
        x, y, w, h = target
        if not (0.48 <= w / pw <= 1.85 and 0.56 <= (w * ph) / (h * pw) <= 1.45):
            continue
        if not any(_above(row, target) for row in rows):
            continue
        possible.append(target)
        scale = _answer_scale(frame, target, pattern, (px, py, pw, ph))
        if scale:
            matches.append((target, scale))
    if len(matches) > 1:
        return None
    if matches:
        target, scale = matches[0]
        context = _dialog_context(frame, rows, target, templates[name, "context"], scale)
        if context:
            return name, absolute(context, origin), absolute(target, origin)
    if possible:
        return _read_dialog(name, frame, origin, rows, possible)
    return None


def _read_dialog(name, frame, origin, rows, possible):
    # When the font itself changes, read only nearby dialogue lines locally.
    # A short "Oui" by itself must never authorize a click.
    import re
    import unicodedata
    import pytesseract

    answer, phrases = DIALOGS[name]
    candidates = []
    for target in possible:
        x, y, w, h = target
        if frame[y:y+h, x:x+w].max() < 220:
            continue
        above = [row for row in rows if _above(row, target)
                 and frame[row[1]:row[1]+row[3], row[0]:row[0]+row[2]].max() >= 240]
        if not above:
            continue
        # Exclude chat and noisy map images: the answer sits in a dark row.
        strip = frame[y:y+h, x+w+5:x+w+48]
        if strip.size and (np.mean(strip < 145) < 0.85 or strip.std() > 14):
            continue
        candidates.append((target, above))
    if not candidates:
        return None

    default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if default.is_file() and pytesseract.pytesseract.tesseract_cmd == "tesseract":
        pytesseract.pytesseract.tesseract_cmd = str(default)
    # Keep each rendered line separate so that the answer must match exactly.
    ordered = sorted({line for target, above in candidates for line in [target, *above]},
                     key=lambda row: row[1])
    if len(ordered) > 20 or any(w > 1000 for _, _, w, _ in ordered):
        return None
    tiles = []
    for x, y, w, h in ordered:
        image = frame[y-2:y+h+2, x-2:x+w+2]
        zoom = 44 / image.shape[0]
        tile = cv2.resize(255 - image, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        tiles.append(cv2.normalize(tile, None, 0, 255, cv2.NORM_MINMAX))
    sheet = np.full((len(tiles) * 66, max(tile.shape[1] for tile in tiles) + 40), 255, np.uint8)
    for index, tile in enumerate(tiles):
        sheet[index*66+11:index*66+55, 20:20+tile.shape[1]] = tile
    check()
    try:
        data = pytesseract.image_to_data(sheet, config="--psm 6", timeout=2,
                                         output_type=pytesseract.Output.DICT)
    except (OSError, RuntimeError):
        return None
    check()
    texts = dict.fromkeys(ordered, "")
    for word, y in zip(data["text"], data["top"]):
        plain = unicodedata.normalize("NFKD", word.lower())
        texts[ordered[y // 66]] += re.sub("[^a-z]", "", plain)
    matches = []
    for target, above in candidates:
        if texts[target] != answer:
            continue
        lines = sorted(above, key=lambda row: row[1])
        paragraph = "".join(texts[line] for line in lines)
        if any(phrase in paragraph for phrase in phrases):
            matches.append((name, absolute(lines[0], origin), absolute(target, origin)))
    return matches[0] if len(matches) == 1 else None


def _patterns(templates, name, kind):
    base = templates[name, kind]
    alt = templates.get((name, kind, "alt"))
    if kind == "target" and name in ("door", "entry_npc", "exit_npc"):
        # Exclude animated scenery and the outline highlighted on hover.
        h, w = base.shape
        alt = base[h//5:h-h//5, w//5:w-w//5]
    if kind == "context" and name in ("door", "entry_npc", "inside"):
        # Include "Enutrosor" to distinguish entry from the similar exit title.
        alt = base[:, base.shape[1]//2:] if name == "inside" else base[:, :235]
    return (base,) if alt is None else (base, alt)


def _locate_original(frame, pattern):
    """The standalone script matches full templates at native resolution."""
    hits = []
    h, w = pattern.shape
    for scale in (0.65, 0.75, 0.85, 0.95, 1.00, 1.05, 1.15, 1.25, 1.35, 1.45, 1.55):
        check()
        sw, sh = round(w * scale), round(h * scale)
        if sw < 8 or sh < 8 or sw > frame.shape[1] or sh > frame.shape[0]:
            continue
        part = cv2.resize(pattern, (sw, sh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        heat = cv2.matchTemplate(frame, part, cv2.TM_CCOEFF_NORMED)
        for _ in range(2):
            _, score, _, (x, y) = cv2.minMaxLoc(heat)
            if not math.isfinite(score) or score < THRESHOLD:
                break
            hits.append((score, x, y, sw, sh))
            cv2.rectangle(heat, (max(0, x-sw//2), max(0, y-sh//2)), (min(heat.shape[1]-1, x+sw//2), min(heat.shape[0]-1, y+sh//2)), -1, -1)
    if not hits:
        return None
    hits.sort(reverse=True)
    _, bx, by, bw, bh = hits[0]
    for _, x, y, sw, sh in hits[1:]:
        if abs(x+sw/2-bx-bw/2) > max(sw, bw)/2 or abs(y+sh/2-by-bh/2) > max(sh, bh)/2:
            return None
    return bx, by, bw, bh


def _recognize_original(name, frame, origin, templates):
    context = _locate_original(frame, templates[name, "context"])
    if context is None:
        return None
    target = _locate_original(frame, templates[name, "target"])
    if target is None:
        return None
    return name, absolute(context, origin), absolute(target, origin)


def recognize(name, frame, origin, templates):
    if name in DIALOGS:
        match = _dialog(name, frame, origin, templates)
        if match is None and name == "sortir":
            match = _recognize_original(name, frame, origin, templates)
        return match
    if name == "exit_npc":
        # Prefer the full sprite. A cropped patch can also match scenery.
        original = _recognize_original(name, frame, origin, templates)
        if original is not None:
            return original
    preview = _preview(frame)
    context = locate(frame, *_patterns(templates, name, "context"), preview=preview)
    if context is None:
        return None
    target = None
    if name != "inside":
        target = locate(frame, *_patterns(templates, name, "target"), preview=preview)
        if target is None:
            return None
    return name, absolute(context, origin), absolute(target, origin)


def _still_visible(frame, origin, box, patterns):
    # Confirm the exact coordinates on a new frame before moving the pointer.
    x, y, w, h = box
    x -= origin[0]
    y -= origin[1]
    if x < 0 or y < 0 or x + w > frame.shape[1] or y + h > frame.shape[0]:
        return False
    area = frame[y:y+h, x:x+w]
    for pattern in patterns:
        method = cv2.INTER_AREA if w < pattern.shape[1] else cv2.INTER_LINEAR
        resized = cv2.resize(pattern, (w, h), interpolation=method)
        if cv2.matchTemplate(area, resized, cv2.TM_CCOEFF_NORMED)[0, 0] >= THRESHOLD:
            return True
    return False


def _confirmed(previous, frame, origin, templates):
    name, context, target = previous
    if name in DIALOGS:
        current = recognize(name, frame, origin, templates)
        return bool(current and near(context, current[1]) and near(target, current[2]))
    if not _still_visible(frame, origin, context, _patterns(templates, name, "context")):
        return False
    return target is None or _still_visible(
        frame, origin, target, _patterns(templates, name, "target")
    )


def near(a, b):
    if a is None or b is None:
        return a is None and b is None
    return (
        abs(a[0] + a[2] / 2 - b[0] - b[2] / 2) < max(15, a[2] / 3)
        and abs(a[1] + a[3] / 2 - b[1] - b[3] / 2) < max(15, a[3] / 3)
    )


def wait_for(names, templates, log, timeout=None, retry=None):
    start, previous = time.monotonic(), None
    capture_blocked = False
    log("Waiting: " + ", ".join(names))
    while timeout is None or time.monotonic() - start < timeout:
        try:
            frame, origin = screenshot()
            if previous and previous[0] not in DIALOGS and _confirmed(previous, frame, origin, templates):
                check()
                return previous
            current = None
            for name in names:
                current = recognize(name, frame, origin, templates)
                if current:
                    break
            # A missed mouse event must not cause a 90-second stall. Recheck the
            # original action once, and only if the expected next screen is absent.
            if not current and retry and time.monotonic() - start >= 3:
                prior, retry = retry, None
                again = recognize(prior[0], frame, origin, templates)
                if again and near(again[1], prior[1]) and near(again[2], prior[2]):
                    log("Retrying unchanged target: " + prior[0])
                    click_match(again, templates, log)
                    previous = None
                    continue
            check()
        except BackgroundUnavailable:
            paused_at = time.monotonic()
            if not capture_blocked:
                log("Waiting for a readable Dofus window. Restore it if minimized.")
            capture_blocked = True
            previous = None
            time.sleep(POLL_INTERVAL)
            start += time.monotonic() - paused_at
            continue
        if capture_blocked:
            log("Dofus capture restored. Checking the game screen again.")
            capture_blocked = False
        if (current and previous and current[0] == previous[0]
                and near(current[1], previous[1]) and near(current[2], previous[2])):
            return current
        previous = current
        if current is None:
            time.sleep(POLL_INTERVAL)
    raise TimeoutError("Screen not recognized: " + ", ".join(names))


def cursor():
    p = W.POINT()
    if not u.GetCursorPos(C.byref(p)): raise RuntimeError("Cursor unavailable")
    return p.x, p.y


def click_match(match, templates, log):
    while True:
        try:
            _click_match(match, templates, log)
            return
        except (FocusLost, BackgroundUnavailable, PointerBusy):
            match = wait_for([match[0]], templates, log, timeout=90)


def _click_match(match, templates, log):
    check()
    name, context, target = match
    foreground = u.GetForegroundWindow() == GAME
    x, y, w, h = target
    tx = random.randint(x + int(w * 0.35), x + int(w * 0.65))
    ty = random.randint(y + int(h * 0.35), y + int(h * 0.65))
    if foreground:
        move_cursor(tx, ty)

    frame, origin = screenshot()
    if name in DIALOGS or name == "exit_npc":
        # Verify with the same recognition rules used to pick the target.
        final = recognize(name, frame, origin, templates)
        if not final or not near(context, final[1]):
            kind = "Dialogue" if name in DIALOGS else "Screen"
            raise RuntimeError(f"{kind} changed: {name}")
        current = final[2]
    else:
        if not _still_visible(frame, origin, context, _patterns(templates, name, "context")):
            raise RuntimeError("Screen changed: " + name)
        # A second matching target must cancel the click.
        current = absolute(locate(frame, *_patterns(templates, name, "target")), origin)
    check()
    if not near(target, current):
        raise RuntimeError("Target changed: " + name)
    x, y, w, h = current
    if not (x <= tx < x + w and y <= ty < y + h):
        raise RuntimeError("Target moved: " + name)

    if foreground:
        require_foreground()
        # Image verification takes time. Correct any drift since the approach.
        if win32gui.GetAncestor(win32gui.WindowFromPoint((tx, ty)), win32con.GA_ROOT) != GAME:
            raise PointerBusy
        if cursor() != (tx, ty):
            move_cursor(tx, ty, correction=True)
        require_foreground()
        if (mouse_down() or win32gui.GetAncestor(win32gui.WindowFromPoint((tx, ty)),
                                                win32con.GA_ROOT) != GAME
                or cursor() != (tx, ty)):
            raise PointerBusy
        require_foreground()
        u.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(CLICK_HOLD)
        finally:
            u.mouse_event(4, 0, 0, 0, 0)
    else:
        click_background(tx, ty)
    log("Clicked: " + name)


def click_background(x, y):
    check()
    cx, cy = win32gui.ScreenToClient(GAME, (x, y))
    left, top, right, bottom = win32gui.GetClientRect(GAME)
    if not (left <= cx < right and top <= cy < bottom):
        raise RuntimeError("Target outside the game client")
    point = (cy << 16) | (cx & 0xFFFF)
    win32gui.PostMessage(GAME, win32con.WM_MOUSEMOVE, 0, point)
    win32gui.PostMessage(GAME, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, point)
    try:
        time.sleep(CLICK_HOLD)
    finally:
        win32gui.PostMessage(GAME, win32con.WM_LBUTTONUP, 0, point)


def mouse_down():
    return any(u.GetAsyncKeyState(key) & 0x8000 for key in
               (win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON))


def move_cursor(tx, ty, *, correction=False):
    require_foreground()
    start = cursor()
    if start == (tx, ty):
        return
    # Keep the Chasse curve, with a shorter duration for the dungeon sequence.
    path = curved_path(start, (tx, ty))
    duration = min(0.10 if correction else 0.30, sum(step[2] for step in path) * 0.55)
    started = time.monotonic()
    for i, (x, y, _) in enumerate(path, 1):
        # End on the target without sleeping between arrival and the click.
        delay = started + duration * i / len(path) - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        require_foreground()
        if mouse_down():
            raise PointerBusy
        if not u.SetCursorPos(x, y):
            raise RuntimeError("Could not move cursor")


u.mouse_event.argtypes = [W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.c_size_t]

NEXT_SCREENS = {
    "level": ("result",),
    "result": ("exit_npc",),
    "exit_npc": ("sortir",),
    "sortir": ("door",),
    "door": ("entry_npc",),
    "entry_npc": ("key",),
    "key": ("inside", "yes"),
    "yes": ("inside",),
}


def run(window, templates, stop, log):
    global GAME, STOP
    if not RUN_LOCK.acquire(blocking=False):
        raise RuntimeError("A cycle is already running on this PC")
    GAME, STOP = window, stop
    try:
        initial = ["level", "result"] if ("level", "context") in templates else ["result"]
        # Allow restarting on an already open dungeon dialogue. After re-entry
        # wait strictly for the next result, never for an unrelated map or NPC.
        names = initial + list(DIALOGS)
        while True:
            event = wait_for(names, templates, log)
            while event[0] != "inside":
                click_match(event, templates, log)
                # Never repeat key handover or confirmation during a slow load.
                retry = event if event[0] in ("sortir", "door") else None
                event = wait_for(NEXT_SCREENS[event[0]], templates, log, 90, retry=retry)
            names = initial
            log("Cycle complete. Waiting for the next fight to finish.")
    finally:
        GAME, STOP = None, None
        RUN_LOCK.release()
