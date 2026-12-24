"""Per-device screen watcher controlled by the Auto End Round LAN controller."""

import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import queue
import random
import threading
import time
import tkinter as tk
from tkinter import ttk
import urllib.request
import uuid
import ctypes
import re
from difflib import SequenceMatcher

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import pyautogui
import win32gui
from PIL import Image, ImageGrab, ImageOps, ImageEnhance, ImageChops, ImageStat
import pytesseract

_TESSERACT_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
if _TESSERACT_DEFAULT.exists():
    pytesseract.pytesseract.tesseract_cmd = str(_TESSERACT_DEFAULT)

BG = "#101216"
PANEL = "#1B2027"
SOFT = "#242B33"
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ACCENT = "#BBDD75"
PORT = 8765


def settings_path():
    path = Path(os.environ.get("APPDATA", Path.home())) / "DofusTools"
    path.mkdir(parents=True, exist_ok=True)
    return path / "auto_end_round_agent.json"


def _is_green(rgb):
    r, g, b = rgb
    # The inactive button is bronze/brown, so require green to clearly exceed red too.
    return (g > 100 and r > 40 and g > r * 1.08 and g > b * 1.45
            and r > b * 1.25)


def sample_button(area):
    """Read the selected button area and return green ratio, average RGB, and image."""
    x1, y1, x2, y2 = map(int, area)
    image = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True).convert("RGB")
    pixels = list(image.getdata())
    matches = sum(_is_green(pixel) for pixel in pixels)
    average = tuple(sum(pixel[i] for pixel in pixels) // len(pixels) for i in range(3))
    return matches / max(len(pixels), 1), average, image


def button_shape_looks_valid(area):
    x1, y1, x2, y2 = map(int, area)
    width, height = x2 - x1, y2 - y1
    ratio = width / max(height, 1)
    return width >= 100 and height >= 30 and 2.0 <= ratio <= 6.0


def button_text_matches(image):
    # Compare the selected button against the supplied in-game reference first.
    # This supports the French label even when OCR struggles with its outlined font.
    assets = Path(__file__).parent / "assets"
    references = (
        (assets / "fin_de_tour_reference.png", (8, 20, 183, 76)),
        (assets / "fin_de_tour_reference_compact.png", None),
    )
    for reference_path, crop_box in references:
        try:
            with Image.open(reference_path) as reference_source:
                reference = reference_source.convert("RGB")
                if crop_box:
                    reference = reference.crop(crop_box)
            candidate = image.convert("RGB").resize(reference.size, Image.Resampling.LANCZOS)
            reference_gray = ImageOps.grayscale(reference)
            candidate_gray = ImageOps.grayscale(candidate)
            mean_difference = ImageStat.Stat(ImageChops.difference(reference_gray, candidate_gray)).mean[0]
            if mean_difference <= 52:
                return True, f"reference image match ({mean_difference:.1f})"
        except (OSError, ValueError):
            # Keep OCR available if a reference asset is missing.
            continue

    # The button is often captured together with its dark frame and nearby UI.
    # OCR the full selection and its central label area with several layouts and
    # contrast treatments, since Tesseract may split the French words differently.
    w, h = image.size
    crops = [image, image.crop((int(w * 0.12), int(h * 0.12), int(w * 0.88), int(h * 0.88)))]
    recognized = []

    def has_word(text, target):
        # OCR commonly confuses similar characters in the outlined button font.
        text = text.replace("1", "I").replace("|", "I").replace("0", "O")
        words = re.findall(r"[A-Z]+", text)
        for word in words:
            if SequenceMatcher(None, word, target).ratio() >= 0.72:
                return True
            for start in range(len(word)):
                piece = word[start:start + len(target)]
                if len(piece) == len(target) and SequenceMatcher(None, piece, target).ratio() >= 0.72:
                    return True
        return False

    for crop in crops:
        gray = ImageOps.grayscale(crop)
        contrast = ImageEnhance.Contrast(gray).enhance(2.2)
        threshold = contrast.point(lambda value: 255 if value > 145 else 0)
        for prepared in (gray, contrast, threshold, ImageOps.invert(threshold)):
            prepared = prepared.resize((prepared.width * 3, prepared.height * 3), Image.Resampling.LANCZOS)
            for psm in (6, 7, 11):
                text = pytesseract.image_to_string(
                    prepared, config=f"--oem 3 --psm {psm}"
                ).upper()
                recognized.append(text.strip())
                compact = re.sub(r"[^A-Z]", "", text)
                for expected in ("FINDETOUR", "ENDOFTURN"):
                    if expected in compact:
                        return True, text.strip()
                # The word pair remains distinctive if OCR misses the small
                # middle word ("DE" or "OF") in this stylized label.
                if ((has_word(text, "FIN") and has_word(text, "TOUR")) or
                        (has_word(text, "END") and has_word(text, "TURN"))):
                    return True, text.strip()
    return False, next((text for text in recognized if text), "")


def focus_game_for_area(area):
    """Bring the Dofus window covering the selected button to the front."""
    x1, y1, x2, y2 = map(int, area)
    center = ((x1 + x2) // 2, (y1 + y2) // 2)

    def is_game(hwnd):
        return "Release" in win32gui.GetWindowText(hwnd)

    try:
        foreground = win32gui.GetForegroundWindow()
        if is_game(foreground):
            return True

        candidates = []
        def collect(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd) or not is_game(hwnd):
                return
            try:
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                if left <= center[0] < right and top <= center[1] < bottom:
                    candidates.append(hwnd)
            except Exception:
                pass

        win32gui.EnumWindows(collect, None)
        if not candidates:
            return False
        target = candidates[0]
        win32gui.ShowWindow(target, 9)  # SW_RESTORE
        win32gui.SetForegroundWindow(target)
        time.sleep(0.12)
        return is_game(win32gui.GetForegroundWindow())
    except Exception:
        return False


def move_mouse_randomly(target):
    """Move along a randomized, smooth Bezier curve instead of jumping."""
    start = pyautogui.position()
    x, y = start.x, start.y
    ex, ey = target
    dx, dy = ex - x, ey - y
    distance = (dx * dx + dy * dy) ** 0.5
    duration = random.uniform(0.22, 0.48) + min(distance / 6000, 0.22)
    nx, ny = -dy / max(distance, 1), dx / max(distance, 1)
    max_bend = min(60, distance * 0.2)
    min_bend = min(10, max_bend * 0.45)
    bend1 = random.choice((-1, 1)) * random.uniform(min_bend, max_bend)
    bend2 = random.choice((-1, 1)) * random.uniform(min_bend, max_bend)
    c1 = (x + dx * 0.3 + nx * bend1, y + dy * 0.3 + ny * bend1)
    c2 = (x + dx * 0.7 + nx * bend2, y + dy * 0.7 + ny * bend2)
    steps = max(12, round(duration * 70))
    for index in range(1, steps + 1):
        t = index / steps
        t = t * t * (3 - 2 * t)
        u = 1 - t
        px = round(u**3 * x + 3 * u * u * t * c1[0]
                   + 3 * u * t * t * c2[0] + t**3 * ex)
        py = round(u**3 * y + 3 * u * u * t * c1[1]
                   + 3 * u * t * t * c2[1] + t**3 * ey)
        pyautogui.moveTo(px, py, _pause=False)
        time.sleep(duration / steps)


def random_click_target(area, recent_points):
    """Choose a point in the button, avoiding recent click locations."""
    x1, y1, x2, y2 = map(int, area)
    pad_x = min(max(2, int((x2 - x1) * 0.18)), max(2, (x2 - x1) // 3))
    pad_y = min(max(2, int((y2 - y1) * 0.25)), max(2, (y2 - y1) // 3))
    left, right = x1 + pad_x, x2 - pad_x
    top, bottom = y1 + pad_y, y2 - pad_y
    rng = random.SystemRandom()
    min_distance = max(8, min(right - left, bottom - top) * 0.3)
    choices = [
        (rng.randint(left, right), rng.randint(top, bottom))
        for _ in range(24)
    ]
    for point in choices:
        if all(math.dist(point, previous) >= min_distance for previous in recent_points):
            return point
    best = max(
        choices,
        key=lambda point: min((math.dist(point, previous) for previous in recent_points), default=float("inf")),
    )
    if best not in recent_points:
        return best
    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            if (x, y) not in recent_points:
                return x, y
    return best


class AgentApp:
    def __init__(self, root=None, host=None, embedded=None, local_mode=False):
        self.local_mode = local_mode
        self.owns_root = root is None
        self.root = root or tk.Tk()
        self.host = host or self.root
        self.embedded = (not self.owns_root) if embedded is None else embedded
        self.host.configure(bg=BG)
        if self.owns_root:
            role = "Local" if local_mode else "Guest"
            self.root.title(f"Auto End Round {role} — © houssamX")
            self.root.geometry("600x520")
            self.root.minsize(540, 460)
            self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.path = settings_path()
        self.config = self._load_config()
        self.network_config = None
        self.queue = queue.Queue()
        self.thread = None
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.remote_running = False
        self.local_running = False
        self.local_stop = False
        self.click_count = 0
        self.recent_click_points = []
        self.monitors = self._monitor_bounds()
        self.monitor_index = min(max(int(self.config.get("monitor_index", 0)), 0),
                                 max(len(self.monitors) - 1, 0))
        self.area = self.config.get("area")
        if not self.area and self.config.get("point"):
            old_x, old_y = map(int, self.config["point"])
            self.area = [old_x - 5, old_y - 5, old_x + 6, old_y + 6]
        self.host_var = tk.StringVar(value=self.config.get("host", ""))
        self.port_var = tk.StringVar(value=str(self.config.get("port", PORT)))
        self.token_var = tk.StringVar(value=self.config.get("token", ""))
        self.name_var = tk.StringVar(value=self.config.get("name", os.environ.get("COMPUTERNAME", "Dofus PC")))
        self.area_var = tk.StringVar(value=self._area_text())
        self.status_var = tk.StringVar(value=("Select the screen and button area, then click Start."
                                              if local_mode else
                                              "Enter the controller IP and token, then connect."))
        self.color_var = tk.StringVar(value="Button color: waiting")
        self._build()
        self.root.after(150, self._drain_queue)

    def _load_config(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not data.get("device_id"):
                data["device_id"] = str(uuid.uuid4())
            return data
        except (OSError, ValueError, TypeError):
            return {"device_id": str(uuid.uuid4()), "area": None}

    def _save_config(self):
        self.config.update({
            "host": self.host_var.get().strip(),
            "port": int(self.port_var.get().strip()),
            "token": self.token_var.get().strip(),
            "name": self.name_var.get().strip() or "Dofus PC",
            "area": list(self.area) if self.area else None,
            "monitor_index": self.monitor_index,
        })
        self.path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def _build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("AER.TEntry", fieldbackground=SOFT, foreground=TEXT,
                        insertcolor=TEXT, bordercolor=BORDER)
        style.configure("AER.TCombobox", fieldbackground=SOFT,
                         background=SOFT, foreground=TEXT, arrowcolor=ACCENT,
                         bordercolor=BORDER, lightcolor=BORDER,
                         darkcolor=BORDER, padding=(10, 7))
        style.map("AER.TCombobox",
                  fieldbackground=[("readonly", SOFT), ("focus", SOFT)],
                  foreground=[("readonly", TEXT), ("focus", TEXT)],
                  selectbackground=[("readonly", SOFT)],
                  selectforeground=[("readonly", TEXT)])
        for option, value in (("background", SOFT), ("foreground", TEXT),
                              ("selectBackground", "#34432A"),
                              ("selectForeground", TEXT)):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)
        outer = tk.Frame(self.host, bg=BG)
        outer.pack(fill="both", expand=True, padx=22, pady=20)
        if self.owns_root:
            blank_header = tk.Frame(outer, bg=BG, height=68)
            blank_header.pack(fill="x")
            blank_header.pack_propagate(False)
            role = "LOCAL" if self.local_mode else "GUEST"
            tk.Label(blank_header, text=f"AUTO END ROUND · {role}", bg=BG, fg=TEXT,
                     font=("Segoe UI", 21, "bold"), anchor="w").pack(
                         side="left", padx=4, pady=12)
            tk.Label(blank_header, text="© houssamX", bg=BG, fg=MUTED,
                     font=("Segoe UI", 9, "bold"), anchor="e").pack(
                         side="right", padx=4, pady=12)
            tk.Frame(outer, bg=ACCENT, height=4).pack(fill="x", pady=(0, 10))
        if not self.local_mode:
            form = tk.Frame(outer, bg=PANEL, highlightthickness=1,
                            highlightbackground=BORDER)
            form.pack(fill="x", pady=(0, 12))
            tk.Label(form, text="LAN connection", bg=PANEL, fg=ACCENT,
                     font=("Segoe UI", 12, "bold"), anchor="w").grid(
                         row=0, column=0, columnspan=3, sticky="ew", padx=12, pady=(8, 0))
            self._field(form, "Controller IP", self.host_var, 0, paste=True)
            self._field(form, "Port", self.port_var, 1)
            self._field(form, "Device name", self.name_var, 2)
            self._field(form, "Device token", self.token_var, 3, show="•", paste=True)

        target = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        target.pack(fill="x")
        tk.Label(target, text="Button detection", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", padx=14, pady=(10, 5))
        screen_row = tk.Frame(target, bg=PANEL)
        screen_row.pack(fill="x", padx=14, pady=(4, 0))
        tk.Label(screen_row, text="Screen", bg=PANEL,
                 fg=MUTED, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 12))
        self.monitor_var = tk.StringVar(value=self._monitor_label(self.monitor_index))
        self.monitor_menu = ttk.Combobox(screen_row, textvariable=self.monitor_var,
                                         values=[self._monitor_label(i) for i in range(len(self.monitors))],
                                         state="readonly", width=34,
                                         style="AER.TCombobox")
        self.monitor_menu.pack(side="left", fill="x", expand=True)
        self._style_combobox_dropdown(self.monitor_menu)
        self.monitor_menu.bind("<<ComboboxSelected>>", self._choose_monitor)

        area_box = tk.Frame(target, bg=SOFT, highlightthickness=1,
                            highlightbackground=BORDER)
        area_box.pack(fill="x", padx=14, pady=(10, 12))
        tk.Label(area_box,
                 text="On this PC, select the whole END OF TURN / FIN DE TOUR button, including its text but excluding nearby icons.",
                 bg=SOFT, fg=TEXT, font=("Segoe UI", 10), anchor="w",
                 wraplength=520, justify="left").pack(fill="x", padx=12, pady=(10, 5))
        tk.Label(area_box, textvariable=self.area_var, bg=SOFT, fg=ACCENT,
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(
                     fill="x", padx=12, pady=(0, 8))

        controls = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        controls.pack(fill="x", pady=(12, 0))
        row = tk.Frame(controls, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(10, 0))
        self._button(row, "Select button area", self.select_area)
        if self.local_mode:
            self.local_start_button = self._button(row, "Start", self.start_local, primary=True)
        else:
            self._button(row, "Connect", self.connect, primary=True)
            self._button(row, "Local STOP", self.stop_local)
        self.color_label = tk.Label(row, textvariable=self.color_var, bg=PANEL,
                                    fg=MUTED, font=("Segoe UI", 9, "bold"))
        self.color_label.pack(side="right", padx=8)
        self.status_label = tk.Label(controls, textvariable=self.status_var, bg=PANEL,
                                     fg=MUTED, font=("Segoe UI", 10),
                                     anchor="w", justify="left", wraplength=540)
        self.status_label.pack(fill="x", padx=14, pady=(8, 10))

    def _field(self, parent, label, var, row, show=None, paste=False):
        row += 1
        tk.Label(parent, text=label, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9, "bold"), anchor="w").grid(
                     row=row, column=0, sticky="w", padx=12, pady=5)
        entry = tk.Entry(parent, textvariable=var, bg=SOFT, fg=TEXT,
                         insertbackground=TEXT, relief="flat", bd=0,
                         font=("Segoe UI", 10), show=show)
        entry.grid(row=row, column=1, sticky="ew", padx=(12, 4), pady=5, ipady=5)
        if paste:
            paste_handler = lambda event: self._paste_entry(event, entry)
            for sequence in ("<Control-v>", "<Control-V>", "<Shift-Insert>"):
                entry.bind(sequence, paste_handler)
            menu = tk.Menu(entry, tearoff=0)
            menu.add_command(label="Paste", command=lambda: self._paste(var))
            entry.bind("<Button-3>", lambda event: self._show_paste_menu(event, menu))
            tk.Button(parent, text="Paste", command=lambda: self._paste(var),
                      bg=SOFT, fg=ACCENT, activebackground=BORDER,
                      relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                      padx=10, pady=5, cursor="hand2").grid(
                          row=row, column=2, sticky="e", padx=(4, 12), pady=5)
        parent.grid_columnconfigure(1, weight=1)

    def _style_combobox_dropdown(self, combo):
        try:
            popup = self.root.tk.call("ttk::combobox::PopdownWindow", str(combo))
            listbox = f"{popup}.f.l"
            self.root.tk.call(
                listbox, "configure", "-background", SOFT, "-foreground", TEXT,
                "-selectbackground", "#34432A", "-selectforeground", TEXT,
                "-font", ("Segoe UI", 10),
            )
        except tk.TclError:
            pass

    def _paste(self, variable):
        try:
            variable.set(self.root.clipboard_get().strip())
            self.status_var.set("Clipboard text pasted.")
        except tk.TclError:
            self.status_var.set("Clipboard is empty or does not contain text.")

    def _paste_entry(self, event, entry):
        try:
            value = self.root.clipboard_get()
            if entry.selection_present():
                entry.delete("sel.first", "sel.last")
            entry.insert("insert", value)
            self.status_var.set("Clipboard text pasted.")
        except tk.TclError:
            self.status_var.set("Clipboard is empty or does not contain text.")
        return "break"

    @staticmethod
    def _show_paste_menu(event, menu):
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _monitor_label(self, index):
        if not self.monitors:
            return "No screen detected"
        left, top, right, bottom = self.monitors[index]
        return f"Screen {index + 1} · {right-left} × {bottom-top} · ({left}, {top})"

    def _choose_monitor(self, _event=None):
        self.monitor_index = self.monitor_menu.current()
        self.status_var.set(f"Using {self._monitor_label(self.monitor_index)} for button selection.")

    @staticmethod
    def _button(parent, text, command, *, primary=False):
        button = tk.Button(parent, text=text, command=command,
                  bg=ACCENT if primary else SOFT, fg="#141B12" if primary else TEXT,
                  activebackground="#D0EB98" if primary else BORDER,
                  relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
                  padx=14, pady=7, cursor="hand2")
        button.pack(side="left", padx=(0, 8))
        return button

    def _area_text(self):
        if not self.area:
            return "Button area: not selected on this PC"
        x1, y1, x2, y2 = map(int, self.area)
        return f"Area: {x2 - x1} × {y2 - y1} px · click point is random inside this area"

    @staticmethod
    def _monitor_bounds():
        try:
            import win32api

            monitors = [tuple(map(int, monitor[2]))
                        for monitor in win32api.EnumDisplayMonitors()]
            if monitors:
                return monitors
        except Exception:
            pass
        user32 = ctypes.windll.user32
        left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        return [(left, top, left + user32.GetSystemMetrics(78),
                 top + user32.GetSystemMetrics(79))]

    def select_area(self):
        monitors = [self.monitors[self.monitor_index]]
        overlays = []
        canvases = []
        for left, top, right, bottom in monitors:
            overlay = tk.Toplevel(self.root)
            overlay.overrideredirect(True)
            overlay.attributes("-topmost", True)
            try:
                overlay.attributes("-alpha", 0.20)
            except tk.TclError:
                pass
            overlay.configure(bg="#000000")
            overlay.geometry(f"{right-left}x{bottom-top}{left:+d}{top:+d}")
            canvas = tk.Canvas(overlay, bg="#000000", highlightthickness=0,
                               cursor="crosshair")
            canvas.pack(fill="both", expand=True)
            canvas.create_text(22, 22, anchor="nw",
                               text="Box ONLY the button and its text · exclude nearby icons · Esc cancels",
                               fill="#FFFFFF", font=("Segoe UI", 14, "bold"))
            overlays.append((overlay, left, top, right, bottom))
            canvases.append(canvas)

        selection = {"start": None}
        rectangles = [None] * len(canvases)
        bind_tag = f"AutoEndRoundSelect{id(selection)}"

        def cancel(_event=None):
            for overlay, *_ in overlays:
                try:
                    overlay.grab_release()
                    overlay.destroy()
                except tk.TclError:
                    pass
            for sequence in ("<ButtonPress-1>", "<B1-Motion>",
                             "<ButtonRelease-1>", "<Escape>"):
                self.root.unbind_class(bind_tag, sequence)

        def begin(event):
            selection["start"] = (event.x_root, event.y_root)

        def move(event):
            if selection["start"] is None:
                return
            x0, y0 = selection["start"]
            x1, x2 = sorted((x0, event.x_root))
            y1, y2 = sorted((y0, event.y_root))
            for index, (canvas, monitor) in enumerate(zip(canvases, monitors)):
                left, top, right, bottom = monitor
                bounds = (max(x1, left), max(y1, top),
                          min(x2, right), min(y2, bottom))
                if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                    if rectangles[index] is not None:
                        canvas.delete(rectangles[index])
                        rectangles[index] = None
                    continue
                local = (bounds[0]-left, bounds[1]-top,
                         bounds[2]-left, bounds[3]-top)
                if rectangles[index] is None:
                    rectangles[index] = canvas.create_rectangle(
                        *local, outline=ACCENT, width=3, fill=ACCENT,
                        stipple="gray25")
                else:
                    canvas.coords(rectangles[index], *local)

        def finish(event):
            if selection["start"] is None:
                cancel()
                return
            x0, y0 = selection["start"]
            x1, x2 = sorted((x0, event.x_root))
            y1, y2 = sorted((y0, event.y_root))
            if x2 - x1 < 10 or y2 - y1 < 10:
                self.status_var.set("Area too small. Select the whole button, including its text.")
                cancel()
                return
            with self.lock:
                self.area = (x1, y1, x2, y2)
            self.area_var.set(self._area_text())
            self._save_config()
            self.status_var.set("Button area saved on this PC. Click Start when ready."
                                if self.local_mode else
                                "Button area saved on this PC. Click Connect when ready.")
            cancel()

        for canvas in canvases:
            tags = list(canvas.bindtags())
            tags.insert(1, bind_tag)
            canvas.bindtags(tuple(tags))
        for sequence, handler in (("<ButtonPress-1>", begin),
                                  ("<B1-Motion>", move),
                                  ("<ButtonRelease-1>", finish),
                                  ("<Escape>", cancel)):
            self.root.bind_class(bind_tag, sequence, handler)
        overlays[0][0].focus_force()
        overlays[0][0].grab_set()

    def connect(self):
        if self.local_mode:
            return self.start_local()
        try:
            if not self.host_var.get().strip():
                raise ValueError("Enter the controller IP shown on the main PC.")
            port = int(self.port_var.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            if len(self.token_var.get().strip()) < 32:
                raise ValueError("Enter the full device token from the controller.")
            self._save_config()
            self.network_config = {
                "host": self.host_var.get().strip(),
                "port": int(self.port_var.get().strip()),
                "token": self.token_var.get().strip(),
                "name": self.name_var.get().strip() or os.environ.get("COMPUTERNAME", "Dofus PC"),
            }
            if self.thread and self.thread.is_alive():
                self.status_var.set("Already connected or trying to connect.")
                return
            self.closed.clear()
            self.thread = threading.Thread(target=self._network_loop, daemon=True)
            self.thread.start()
            self.status_var.set("Connecting to controller…")
        except Exception as error:
            self.status_var.set(str(error))

    def stop_local(self):
        with self.lock:
            self.local_running = False
            self.local_stop = True
            self.remote_running = False
        if self.local_mode:
            self.local_start_button.configure(text="Start", command=self.start_local, bg=ACCENT, fg="#141B12")
            self.status_var.set("Stopped.")
        else:
            self.status_var.set("Stop requested. The controller will also stop this device.")

    def start_local(self):
        if not self.area:
            self.status_var.set("Select the whole end-turn button area first.")
            return
        if not button_shape_looks_valid(self.area):
            self.status_var.set("Selected area looks too small or narrow. Select the whole button.")
            return
        self._save_config()
        with self.lock:
            self.local_running = True
            self.local_stop = False
            self.remote_running = False
        if not self.thread or not self.thread.is_alive():
            self.closed.clear()
            self.thread = threading.Thread(target=self._network_loop, daemon=True)
            self.thread.start()
        self.local_start_button.configure(text="Stop", command=self.stop_local, bg=SOFT, fg="#F1ACA4")
        self.status_var.set("Monitoring this screen. Waiting for the green end-turn button.")

    def _post(self, payload):
        config = self.network_config
        token = config["token"]
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hmac.new(token.encode(), timestamp.encode() + b"\n" + body,
                             hashlib.sha256).hexdigest()
        host = config["host"]
        port = config["port"]
        request = urllib.request.Request(
            f"http://{host}:{port}/heartbeat", data=body, method="POST",
            headers={"Content-Type": "application/json", "X-Timestamp": timestamp,
                     "X-Signature": signature},
        )
        with urllib.request.urlopen(request, timeout=1.5) as response:
            envelope = json.loads(response.read().decode("utf-8"))
        data = envelope.get("data", {})
        expected = hmac.new(token.encode(), json.dumps(
            data, separators=(",", ":")).encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, envelope.get("signature", "")):
            raise ValueError("Controller signature did not match.")
        return data

    def _network_loop(self):
        green_frames = 0
        gray_frames = 0
        clicked = False
        focus_notice_sent = False
        label_checked = False
        label_matches = False
        while not self.closed.is_set():
            status_notice = None
            green = False
            shape_valid = False
            fraction = 0.0
            color = None
            image = None
            with self.lock:
                running = self.local_running if self.local_mode else self.remote_running
                local_stop = self.local_stop
                area = self.area
            ready = False
            if area:
                try:
                    fraction, color, image = sample_button(area)
                    green = fraction >= 0.45
                    shape_valid = button_shape_looks_valid(area)
                    ready = green and shape_valid
                except Exception as error:
                    self.queue.put(("status", f"Screen read failed: {error}"))

            state = "Connected · stopped"
            if running and not area:
                state = "Button area not selected on this PC."
            elif running:
                state = "Monitoring button"
            elif local_stop:
                state = "Stopped locally"

            payload = {
                "device_id": self.config["device_id"],
                "name": self.network_config["name"] if self.network_config else "Dofus PC",
                "state": state,
                "green": ready and label_matches,
                "area_set": bool(area),
                "clicks": self.click_count,
                "local_stop": local_stop,
            }
            try:
                if self.local_mode:
                    new_running = self.local_running
                else:
                    reply = self._post(payload)
                    new_running = bool(reply.get("running"))
                    with self.lock:
                        self.remote_running = new_running
                        if local_stop and not new_running:
                            self.local_stop = False
                if not new_running:
                    green_frames = gray_frames = 0
                    clicked = False
                    label_checked = label_matches = False
                elif area:
                    if ready:
                        green_frames += 1
                        gray_frames = 0
                        if green_frames >= 3 and not clicked:
                            if not label_checked:
                                label_checked = True
                                try:
                                    label_matches, detected_text = button_text_matches(image)
                                    if not label_matches:
                                        status_notice = (
                                            f"Green detected, but button text was not verified ({detected_text or 'no text'}). "
                                            "Select the full button including its label."
                                        )
                                except Exception as error:
                                    label_matches = False
                                    status_notice = f"Button text check failed: {error}"
                            if label_matches and focus_game_for_area(area):
                                x1, y1, x2, y2 = map(int, area)
                                target = random_click_target(area, self.recent_click_points)
                                move_mouse_randomly(target)
                                if self.local_mode and not self.local_running:
                                    break
                                pyautogui.click()
                                self.recent_click_points.append(target)
                                del self.recent_click_points[:-8]
                                clicked = True
                                focus_notice_sent = False
                                self.click_count += 1
                                status_notice = "Green button clicked. Waiting for it to turn gray."
                            elif label_matches:
                                focus_notice_sent = True
                                status_notice = "Could not focus the Dofus window over the selected area. Check the game window and selection."
                    else:
                        gray_frames += 1
                        green_frames = 0
                        focus_notice_sent = False
                        if gray_frames >= 4:
                            clicked = False
                            label_checked = label_matches = False
                color_text = (f"GREEN {fraction:.0%}" if green
                              else f"NOT GREEN {fraction:.0%}")
                if green and not shape_valid:
                    color_text += " · SELECT FULL BUTTON"
                elif ready and label_checked:
                    color_text += " · TEXT OK" if label_matches else " · TEXT NOT VERIFIED"
                if color:
                    color_text += f" · RGB {color}"
                self.queue.put(("color", color_text, ready))
                if self.local_mode and not new_running:
                    self.queue.put(("color", "Monitoring stopped", False))
                    self.queue.put(("status", "Local monitoring stopped."))
                    break
                if ready and label_checked and not label_matches:
                    status_notice = status_notice or (
                        "Button text was not verified. Reselect the entire button with its label."
                    )
                elif clicked:
                    status_notice = status_notice or "Green button clicked. Waiting for it to turn gray."
                self.queue.put(("status", status_notice or (
                    "Local monitoring active." if new_running else
                    "Connected. Waiting for remote Start command."
                )))
            except Exception as error:
                with self.lock:
                    self.remote_running = False
                    self.local_stop = True
                    if self.local_mode:
                        self.local_running = False
                green_frames = gray_frames = 0
                clicked = False
                self.queue.put(("color", "Screen read error" if self.local_mode else "Controller offline", False))
                self.queue.put(("status", f"Screen watcher stopped: {error}" if self.local_mode
                                else f"Cannot reach controller: {error}"))
            self.closed.wait(0.15)

    def _drain_queue(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "status":
                    self.status_var.set(item[1])
                elif item[0] == "color":
                    self.color_var.set("Button: " + item[1])
                    self.color_label.configure(fg="#66D19E" if item[2] else MUTED)
        except queue.Empty:
            pass
        if not self.closed.is_set():
            self.root.after(150, self._drain_queue)

    def close(self):
        self.local_running = False
        self.closed.set()
        if self.owns_root:
            self.root.destroy()


if __name__ == "__main__":
    app = AgentApp()
    app.root.mainloop()
