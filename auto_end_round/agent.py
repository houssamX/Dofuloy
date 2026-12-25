"""Per-device screen watcher controlled by the Auto End Round LAN controller."""

import hashlib
import hmac
import json
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk
import urllib.request
import uuid
import ctypes
import re
from functools import lru_cache

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import cv2
import numpy as np
import psutil
import win32api
import win32con
import win32process
import win32gui
from PIL import Image, ImageGrab, ImageOps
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


def _green_mask(rgb):
    # The active button is yellow-green. Bronze and gray are inactive.
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    return cv2.inRange(hsv, (32, 75, 95), (55, 255, 255))


def _button_regions(rgb):
    mask = _green_mask(rgb)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 70 or h < 17 or not 2.5 <= w / h <= 5.5:
            continue
        if cv2.countNonZero(mask[y:y+h, x:x+w]) >= w * h * 0.45:
            yield x, y, w, h


def _normalized_button(rgb):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return cv2.resize(gray, (168, 44), interpolation=cv2.INTER_LINEAR)


@lru_cache(maxsize=1)
def _reference_labels():
    labels = []
    assets = Path(__file__).parent / "assets"
    for name in ("fin_de_tour_reference.png", "fin_de_tour_reference_compact.png"):
        with Image.open(assets / name) as image:
            rgb = np.asarray(image.convert("RGB"))
        x, y, w, h = max(_button_regions(rgb), key=lambda box: box[2] * box[3])
        normalized = _normalized_button(rgb[y:y+h, x:x+w])
        labels.append(normalized[14:31, 28:140].copy())
    return labels


@lru_cache(maxsize=16)
def _ocr_label(pixels):
    # Only unfamiliar labels (e.g. English) need the slower OCR path.
    label = Image.frombytes("L", (168, 44), pixels)
    prepared = ImageOps.autocontrast(label.resize((504, 132), Image.Resampling.LANCZOS))
    try:
        text = pytesseract.image_to_string(prepared, config="--psm 7", timeout=1)
    except (OSError, RuntimeError):
        return False
    compact = re.sub("[^A-Z]", "", text.upper().replace("0", "O").replace("1", "I"))
    return compact in ("FINDETOUR", "ENDOFTURN")


def _matches_label(rgb):
    button = _normalized_button(rgb)
    label = button[9:36, 15:153]
    if label.max() < 190 or label.std() < 12:
        return False
    for reference in _reference_labels():
        score = cv2.matchTemplate(label, reference, cv2.TM_CCOEFF_NORMED).max()
        if score >= 0.74:
            return True
    return _ocr_label(button.tobytes())


def find_button(rgb):
    """Return the one green end-turn button, in image-relative coordinates."""
    match = None
    for x, y, w, h in _button_regions(rgb):
        if _matches_label(rgb[y:y+h, x:x+w]):
            if match is not None:
                return None
            match = (x, y, w, h)
    return match


def _game_window(monitor, area):
    """Match Dofus windows on the chosen display, using calibration to break ties."""
    windows = []
    left, top, right, bottom = monitor

    def collect(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if "Release" not in title or not ("Dofus" in title or " - " in title):
            return
        try:
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if psutil.Process(pid).name().casefold() != "dofus.exe":
                return
            x1, y1, x2, y2 = win32gui.GetWindowRect(hwnd)
        except (psutil.Error, win32gui.error):
            return
        box = max(left, x1), max(top, y1), min(right, x2), min(bottom, y2)
        if box[2] - box[0] >= 70 and box[3] - box[1] >= 17:
            windows.append((hwnd, box))

    win32gui.EnumWindows(collect, None)
    if len(windows) == 1:
        return windows[0]
    if area and windows:
        center = ((area[0] + area[2]) // 2, (area[1] + area[3]) // 2)
        owner = win32gui.GetAncestor(win32gui.WindowFromPoint(center), win32con.GA_ROOT)
        for hwnd, box in windows:
            if hwnd == owner:
                return hwnd, box
    return None


def _owns_button(hwnd, box, button):
    x, y, w, h = button
    center = box[0] + x + w // 2, box[1] + y + h // 2
    return win32gui.GetAncestor(win32gui.WindowFromPoint(center), win32con.GA_ROOT) == hwnd


class _KeyInput(ctypes.Structure):
    _fields_ = [("vk", ctypes.c_ushort), ("scan", ctypes.c_ushort),
                ("flags", ctypes.c_uint), ("time", ctypes.c_uint),
                ("extra", ctypes.c_size_t)]


class _InputData(ctypes.Union):
    # Win32 INPUT also holds MOUSEINPUT, the largest member of the union.
    _fields_ = [("key", _KeyInput), ("mouse", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]


class _Input(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint), ("data", _InputData)]


def _send_key(scan, *, release):
    event = _Input(type=1)  # INPUT_KEYBOARD
    flags = 0x0008 | (win32con.KEYEVENTF_KEYUP if release else 0)  # KEYEVENTF_SCANCODE
    event.data.key = _KeyInput(scan=scan, flags=flags)
    if ctypes.windll.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
        raise OSError("Windows blocked F1. Check that Dofuloy and Dofus run at the same privilege level.")


def _press_f1(hwnd):
    """Return a waiting reason, or None after a complete press and release."""
    foreground = win32gui.GetForegroundWindow()
    if foreground != hwnd:
        # Only hand off focus from our own controls. Never interrupt another app.
        if foreground and win32process.GetWindowThreadProcessId(foreground)[1] == os.getpid():
            try:
                win32gui.SetForegroundWindow(hwnd)
            except win32gui.error:
                pass
        # Re-read the game image after switching windows before sending any input.
        return "Green detected. Focus Dofus to send F1."
    keys = (win32con.VK_SHIFT, win32con.VK_CONTROL, win32con.VK_MENU,
            win32con.VK_LWIN, win32con.VK_RWIN, win32con.VK_F1)
    if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in keys):
        return "Green detected. Release F1 and modifier keys."
    scan = win32api.MapVirtualKey(win32con.VK_F1, 0)
    if not scan:
        raise OSError("Windows could not map F1 to a scan code.")
    if win32gui.GetForegroundWindow() != hwnd:
        return "Green detected. Focus Dofus to send F1."
    _send_key(scan, release=False)
    try:
        time.sleep(0.08)
    finally:
        _send_key(scan, release=True)
    return None


def _click_end_turn(hwnd, box, button):
    """Click only a currently visible, uniquely identified end-turn button."""
    def safe():
        keys = (win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON,
                win32con.VK_SHIFT, win32con.VK_CONTROL, win32con.VK_MENU,
                win32con.VK_LWIN, win32con.VK_RWIN)
        return (win32gui.GetForegroundWindow() == hwnd and _owns_button(hwnd, box, button)
                and not any(win32api.GetAsyncKeyState(key) & 0x8000 for key in keys))

    if not safe():
        return False
    frame = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
    if find_button(np.asarray(frame)) != button or not safe():
        return False
    x, y, w, h = button
    left, top = box[0] + x, box[1] + y
    point = left + w // 2, top + h // 2
    previous = win32api.GetCursorPos()
    win32api.SetCursorPos(point)
    try:
        time.sleep(0.04)
        # The turn can change while the cursor is moving. Recheck after hover.
        crop = ImageGrab.grab(bbox=(left, top, left+w, top+h), all_screens=True).convert("RGB")
        rgb = np.asarray(crop)
        if (cv2.countNonZero(_green_mask(rgb)) < w * h * 0.45 or not _matches_label(rgb)
                or not safe() or win32api.GetCursorPos() != point):
            return False
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        try:
            time.sleep(0.06)
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        return True
    finally:
        if win32api.GetCursorPos() == point:
            win32api.SetCursorPos(previous)


class TurnWatcher:
    def __init__(self):
        self.window = None
        self.sent_at = 0.0
        self.clicked_at = None
        self.triggered = None
        self.inactive_frames = 0

    def observe(self, hwnd, box, rgb):
        if self.window != hwnd:
            self.window = hwnd
            self.triggered = None
            self.inactive_frames = 0

        if self.triggered is not None:
            x, y, w, h = self.triggered
            if x + w <= rgb.shape[1] and y + h <= rgb.shape[0]:
                if not _owns_button(hwnd, box, self.triggered):
                    self.inactive_frames = 0
                    return None
                if cv2.countNonZero(_green_mask(rgb[y:y+h, x:x+w])) >= w * h * 0.3:
                    self.inactive_frames = 0
                    return self.triggered
        button = find_button(rgb)
        if button is not None:
            self.inactive_frames = 0
            if self.triggered is not None:
                self.triggered = button
        elif self.triggered is not None:
            self.inactive_frames += 1
            if self.inactive_frames >= 2:
                self.triggered = None
        return button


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
        self.click_fallback = self.config.get("click_fallback", True)
        self.fallback_var = tk.BooleanVar(master=self.root, value=self.click_fallback)
        self.network_config = None
        self.queue = queue.Queue()
        self.thread = None
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.remote_running = False
        self.local_running = False
        self.local_stop = False
        self.press_count = 0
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
        self.status_var = tk.StringVar(value=("Select the game screen and click Start."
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
            "click_fallback": self.click_fallback,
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
                 text="Keep Dofus in focus. F1 is pressed once when END OF TURN / FIN DE TOUR turns green. For multiple windows, mark the button to watch.",
                 bg=SOFT, fg=TEXT, font=("Segoe UI", 10), anchor="w",
                 wraplength=520, justify="left").pack(fill="x", padx=12, pady=(10, 5))
        tk.Checkbutton(area_box, text="Click once if still green after F1", bg=SOFT, fg=TEXT,
                       activebackground=SOFT, activeforeground=ACCENT, selectcolor=BG,
                       variable=self.fallback_var, command=self._toggle_fallback,
                       font=("Segoe UI", 10), highlightthickness=0).pack(anchor="w", padx=10, pady=(0, 4))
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

    def _toggle_fallback(self):
        self.click_fallback = self.fallback_var.get()
        self.config["click_fallback"] = self.click_fallback
        self.path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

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
        self.status_var.set(f"Watching {self._monitor_label(self.monitor_index)}.")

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
            return "Automatic detection on the selected screen"
        x1, y1, x2, y2 = map(int, self.area)
        return f"Area: {x2 - x1} × {y2 - y1} px · window selection saved"

    @staticmethod
    def _monitor_bounds():
        try:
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
        watcher = TurnWatcher()
        ready = False
        status = "Waiting for Start."
        while not self.closed.is_set():
            with self.lock:
                area = self.area
                monitor_index = self.monitor_index
                local_stop = self.local_stop
                running = self.local_running

            if not self.local_mode:
                try:
                    reply = self._post({
                        "device_id": self.config["device_id"],
                        "name": self.network_config["name"],
                        "state": status,
                        "green": ready,
                        "area_set": bool(area),
                        # Existing controllers read this counter as "clicks".
                        "clicks": self.press_count,
                        "local_stop": local_stop,
                    })
                    running = bool(reply.get("running"))
                    with self.lock:
                        self.remote_running = running
                        if local_stop and not running:
                            self.local_stop = False
                except Exception as error:
                    with self.lock:
                        self.remote_running = False
                        self.local_stop = True
                    self.queue.put(("color", "Controller offline", False))
                    self.queue.put(("status", f"Cannot reach controller: {error}"))
                    self.closed.wait(0.5)
                    continue

            ready = False
            if not running or local_stop:
                watcher = TurnWatcher()
                status = "Monitoring stopped." if self.local_mode else "Connected. Waiting for Start."
                self.queue.put(("color", "Stopped", False))
                self.queue.put(("status", status))
                self.closed.wait(0.15)
                continue

            try:
                monitors = self._monitor_bounds()
                game = _game_window(monitors[monitor_index], area) if monitor_index < len(monitors) else None
                if game is None:
                    status = "Waiting for Dofus on this screen. For multiple windows, select the button area."
                else:
                    hwnd, box = game
                    image = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
                    button = watcher.observe(hwnd, box, np.asarray(image))
                    ready = button is not None and _owns_button(hwnd, box, button)
                    status = "Waiting for the green end-turn button."
                    if ready and watcher.triggered is None:
                        with self.lock:
                            active = self.local_running if self.local_mode else self.remote_running
                            if (active and not self.local_stop and not self.closed.is_set()
                                    and self.monitor_index == monitor_index and self.area == area
                                    and _owns_button(hwnd, box, button)):
                                waiting = _press_f1(hwnd)
                                if waiting:
                                    status = waiting
                                else:
                                    watcher.triggered = button
                                    watcher.sent_at = time.monotonic()
                                    watcher.clicked_at = None
                                    self.press_count += 1
                    if ready and watcher.triggered is not None:
                        status = "F1 sent. Checking button color."
                        now = time.monotonic()
                        if watcher.clicked_at is not None:
                            status = ("End-turn button clicked. Checking button color."
                                      if now - watcher.clicked_at < 1.5 else
                                      "Still green after F1 and one click. No further input this turn.")
                        elif now - watcher.sent_at >= 1.5:
                            status = "Still green after F1. Check the End Turn shortcut in Dofus."
                            if self.click_fallback:
                                status = "Waiting for the active game and a confirmed end-turn button."
                                with self.lock:
                                    active = self.local_running if self.local_mode else self.remote_running
                                    if (active and not self.local_stop and not self.closed.is_set()
                                            and self.monitor_index == monitor_index and self.area == area
                                            and _click_end_turn(hwnd, box, button)):
                                        watcher.clicked_at = time.monotonic()
                                        status = "End-turn button clicked. Checking button color."
            except Exception as error:
                status = f"End-turn check failed: {error}"
            self.queue.put(("color", "GREEN" if ready else "Waiting", ready))
            self.queue.put(("status", status))
            self.closed.wait(0.04 if self.local_mode else 0.08)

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
