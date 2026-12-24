"""Independent screen reader and route runner for Claim All Zaaps."""

import json
import os
import queue
import random
import tempfile
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk

import pyautogui as pg
import pyperclip
import keyboard
import win32gui
import requests

MAPS_API = "https://api.dofusdb.fr"
MAPS_API_HEADERS = {
    "Accept": "application/json",
    "Origin": "https://dofusdb.fr",
    "Referer": "https://dofusdb.fr/",
}
ROUTE_FILE = Path(__file__).with_name("routes.json")
_data_dir = os.environ.get("DOFULOY_DATA_DIR")
_storage = Path(_data_dir) / "claim_all_zaaps" if _data_dir else ROUTE_FILE.parent
PROGRESS_FILE = _storage / "progress.json"
CHAT_CALIBRATION_FILE = _storage / "chat_calibration.json"
BLACK = "#101216"
PANEL = "#1B2027"
SOFT = "#242B33"
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ACCENT = "#BBDD75"
GREEN = "#BBDD75"
def read_routes(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("Route file must contain a non-empty JSON list.")
    routes = []
    for index, row in enumerate(data, 1):
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise ValueError(f"Route row {index} needs a name, x and y.")
        if type(row.get("x")) is not int or type(row.get("y")) is not int:
            raise ValueError(f"Route row {index} needs integer x and y coordinates.")
        routes.append({"name": row["name"], "x": row["x"], "y": row["y"],
                       "phase": str(row.get("phase", "Route"))})
    return routes



class SkipCurrentRoute(Exception):
    """Internal signal to mark the active route entry skipped."""


class ClaimAllZaapsApp:
    def __init__(self, root, host):
        self.root = root
        self.host = host
        self.host.configure(bg=BLACK)
        self.events = queue.Queue()
        self.worker = None
        self.stopping = threading.Event()
        self.skip_requested = threading.Event()
        self.paused = threading.Event()
        self.active_route_index = None
        self.progress_lock = threading.Lock()
        self.routes = read_routes(ROUTE_FILE)
        self.visited = self._load_progress()
        self.window_handle = None
        self.window_rect = None
        self.map_watcher = None
        self.active_flow = ""
        self.map_position_cache = {}
        self.location_lookup_pending = set()
        self.location_lookup_lock = threading.Lock()
        self.last_location_key = None
        self.last_location_flow = None
        self.chat_marks = {}
        self._hotkeys_bound = False
        self.flow_var = tk.StringVar(value="")
        self.screen_text = tk.StringVar(value="Not selected · press F8 over the game")
        self.capture_text = tk.StringVar(value="Map capture: off")
        self.chat_text = tk.StringVar(value="Chat input: not calibrated")
        self.status_text = tk.StringVar(value="Select the game window, start map capture, choose the connection, set chat, then Start.")
        self.current_text = tk.StringVar(value="Current coordinates: waiting for map capture")
        self.ready_text = tk.StringVar(value="Ready")
        self._build()
        if self.visited:
            self.status_text.set("Saved progress loaded. Start resumes at the first unchecked place.")
        pg.FAILSAFE = True
        pg.PAUSE = 0.10
        self.bind_hotkeys()
        self.root.after(250, self._drain_events)

    def _build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Zaaps.TCombobox", fieldbackground="#13171C", background=SOFT,
                        foreground=TEXT, arrowcolor=ACCENT, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, padding=(8, 4))
        style.map("Zaaps.TCombobox", fieldbackground=[("readonly", "#13171C")],
                  foreground=[("readonly", TEXT)], selectbackground=[("readonly", "#13171C")],
                  selectforeground=[("readonly", TEXT)])
        style.configure("Zaaps.Vertical.TScrollbar", background=SOFT, troughcolor="#13171C",
                        bordercolor="#13171C", lightcolor=SOFT, darkcolor=SOFT,
                        arrowcolor=MUTED, borderwidth=0)
        for option, value in (("background", "#13171C"), ("foreground", TEXT),
                              ("selectBackground", "#34432A"), ("selectForeground", TEXT)):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

        header = tk.Frame(self.host, bg=BLACK)
        header.pack(fill="x", padx=24, pady=(18, 12))
        tk.Label(header, text="◎", width=3, bg=SOFT, fg=ACCENT,
                 font=("Segoe UI Symbol", 21), bd=0, padx=2, pady=4).pack(side="left")
        tk.Label(header, text="Claim All Zaaps", bg=BLACK, fg=TEXT,
                 font=("Segoe UI", 23, "bold")).pack(side="left", padx=13)
        tk.Frame(self.host, bg=BORDER, height=1).pack(fill="x", padx=24)

        outer = tk.Frame(self.host, bg=BLACK)
        outer.pack(fill="both", expand=True, padx=24, pady=(14, 18))
        setup = tk.Frame(outer, bg=BLACK)
        setup.pack(fill="x")
        setup.grid_columnconfigure(0, weight=2)
        setup.grid_columnconfigure(1, weight=1)
        game_box = tk.Frame(setup, bg=PANEL, highlightthickness=1,
                            highlightbackground=BORDER)
        game_box.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        tk.Label(game_box, text="Game connection", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(
                     fill="x", padx=14, pady=(10, 0))
        tk.Label(game_box, textvariable=self.screen_text, bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(
                     fill="x", padx=14, pady=(10, 5))
        window_actions = tk.Frame(game_box, bg=PANEL)
        window_actions.pack(fill="x", padx=14, pady=(0, 8))
        self._button(window_actions, "Find single game window", self.find_window)
        self.capture_button = self._button(window_actions, "Start map capture", self.toggle_capture, primary=True)
        tk.Label(game_box, textvariable=self.capture_text, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9), anchor="w").pack(
                     fill="x", padx=14, pady=(0, 5))
        tk.Label(game_box, text="Character game connection", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(
                     fill="x", padx=14, pady=(0, 3))
        self.flow_menu = ttk.Combobox(game_box, textvariable=self.flow_var,
                                      state="readonly", width=30, style="Zaaps.TCombobox")
        self.flow_menu.pack(fill="x", padx=14, pady=(0, 8), ipady=3)
        self.flow_menu.bind("<<ComboboxSelected>>", self._on_flow_selected)
        tk.Label(game_box, text="F8 selects a window. Change map if the connection list is empty.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(
                     fill="x", padx=14, pady=(0, 12))

        chat_box = tk.Frame(setup, bg=PANEL, highlightthickness=1,
                            highlightbackground=BORDER)
        chat_box.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        tk.Label(chat_box, text="Chat calibration", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(
                     fill="x", padx=14, pady=(10, 0))
        tk.Label(chat_box, textvariable=self.chat_text, bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(
                     fill="x", padx=14, pady=(10, 5))
        tk.Label(chat_box, text="Hover the left and right ends of chat; press F9 and F10.",
                 bg=PANEL, fg=TEXT, font=("Segoe UI", 9), anchor="w").pack(
                     fill="x", padx=14, pady=(0, 19))

        route_box = tk.Frame(outer, bg=PANEL, highlightthickness=1,
                             highlightbackground=BORDER)
        route_box.pack(fill="both", expand=True, pady=(12, 0))
        header = tk.Frame(route_box, bg=PANEL)
        header.pack(fill="x", padx=14, pady=(10, 5))
        self._section(header, "Zaap route")
        self.route_count = tk.StringVar(master=self.root)
        tk.Label(header, textvariable=self.route_count, bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(side="right")
        tk.Label(header, text="Click a row to toggle it", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=14)
        list_wrap = tk.Frame(route_box, bg=PANEL)
        list_wrap.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        self.route_list = tk.Listbox(list_wrap, bg="#13171C", fg=TEXT,
                                     selectbackground="#34432A", selectforeground=TEXT,
                                     relief="flat", bd=0, highlightthickness=0, font=("Segoe UI", 10),
                                     height=8, activestyle="none")
        scrollbar = ttk.Scrollbar(list_wrap, orient="vertical", command=self.route_list.yview, style="Zaaps.Vertical.TScrollbar")
        self.route_list.configure(yscrollcommand=scrollbar.set)
        self.route_list.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.route_list.bind("<Button-1>", self.toggle_route_item)

        location_row = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        location_row.pack(fill="x", pady=(12, 0))
        self.current_label = tk.Label(location_row, textvariable=self.current_text,
                                      bg=PANEL, fg=GREEN,
                                      font=("Segoe UI", 10, "bold"), anchor="w")
        self.current_label.pack(side="left", padx=12, pady=6, anchor="w")
        self.ready_label = tk.Label(location_row, textvariable=self.ready_text,
                                    bg=PANEL, fg=ACCENT,
                                    font=("Segoe UI", 10, "bold"), anchor="e")
        self.ready_label.pack(side="right", padx=12, pady=6, anchor="e")

        controls = tk.Frame(outer, bg=BLACK)
        controls.pack(fill="x", pady=(12, 0))
        self.start_button = self._button(controls, "Start", self.start, primary=True)
        self.pause_button = self._button(controls, "Pause", self.toggle_pause)
        self.pause_button.configure(state="disabled")
        self.skip_button = self._button(controls, "Skip", self.skip_current)
        self.skip_button.configure(state="disabled")
        self.stop_button = self._button(controls, "Stop", self.stop, danger=True)
        self.stop_button.configure(state="disabled")
        self._button(controls, "Reset", self.reset_progress)
        tk.Label(controls, text="Ctrl+Alt+S stops; progress is saved.", bg=BLACK, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=8)
        tk.Label(outer, textvariable=self.status_text, bg=BLACK, fg=MUTED,
                 font=("Segoe UI", 10), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", pady=(12, 0))
        self._render_route()

    @staticmethod
    def _section(parent, title):
        tk.Label(parent, text=title, bg=parent.cget("bg"), fg=ACCENT,
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(side="left")

    @staticmethod
    def _button(parent, label, command, *, primary=False, danger=False):
        button = tk.Button(parent, text=label, command=command,
                           bg=ACCENT if primary else SOFT,
                           fg="#141B12" if primary else "#F1ACA4" if danger else TEXT,
                           activebackground="#D0EB98" if primary else BORDER,
                           disabledforeground=MUTED,
                           relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                           padx=12, pady=7, cursor="hand2")
        button.pack(side="left", padx=(0, 8))
        return button

    def _render_route(self):
        self.route_count.set(f"{len(self.visited)} / {len(self.routes)} visited")
        self.route_list.delete(0, "end")
        pending = self._next_route_index()
        for i, row in enumerate(self.routes):
            mark = "✓" if i in self.visited else ("▶" if i == pending else "○")
            self.route_list.insert("end", f"{mark}  {i + 1:02d}. {row['name']}   [{row['x']},{row['y']}]   · {row['phase']}")
            color = ACCENT if i == pending else MUTED if i in self.visited else TEXT
            self.route_list.itemconfigure(i, fg=color, bg="#1B2027" if i % 2 else "#13171C")
        if pending is not None:
            self.route_list.see(pending)

    def _load_progress(self):
        try:
            data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
            indices = data.get("visited", [])
            if not isinstance(indices, list):
                return set()
            return {i for i in indices if type(i) is int and 0 <= i < len(self.routes)}
        except (OSError, ValueError, TypeError, AttributeError):
            return set()

    def _save_progress(self):
        with self.progress_lock:
            data = {"visited": sorted(self.visited)}
            PROGRESS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _next_route_index(self):
        return next((i for i in range(len(self.routes)) if i not in self.visited), None)

    def toggle_route_item(self, event):
        if self.worker and self.worker.is_alive():
            self.status_text.set("Stop the route before changing its checklist.")
            return "break"
        index = self.route_list.nearest(event.y)
        if not 0 <= index < len(self.routes):
            return "break"
        if index in self.visited:
            self.visited.remove(index)
            message = f"Unchecked {self.routes[index]['name']}; it will be visited again."
        else:
            self.visited.add(index)
            message = f"Checked {self.routes[index]['name']}; it will be skipped."
        self._save_progress()
        self._render_route()
        self.status_text.set(message)
        return "break"

    def reset_progress(self):
        if self.worker and self.worker.is_alive():
            self.status_text.set("Stop the route before resetting progress.")
            return
        self.visited.clear()
        self._save_progress()
        self.current_text.set("Current coordinates: waiting for map capture")
        self._render_route()
        self.status_text.set("Progress reset. Start will begin at the first place.")

    def skip_current(self):
        if not self.worker or not self.worker.is_alive():
            index = self._next_route_index()
            if index is None:
                self.status_text.set("Every route place is already checked.")
                return
            self.visited.add(index)
            self._save_progress()
            self._render_route()
            self.status_text.set(f"Skipped {self.routes[index]['name']}; progress saved.")
            return
        if self.active_route_index is None:
            self.status_text.set("The route is preparing. Try Skip again in a moment.")
            return
        self.skip_requested.set()
        self.status_text.set(f"Skipping {self.routes[self.active_route_index]['name']}…")

    def bind_hotkeys(self):
        if self._hotkeys_bound:
            return
        try:
            keyboard.add_hotkey("f8", lambda: self.events.put(("calibrate", "window")), suppress=True)
            keyboard.add_hotkey("f9", lambda: self.events.put(("calibrate", "chat_left")), suppress=True)
            keyboard.add_hotkey("f10", lambda: self.events.put(("calibrate", "chat_right")), suppress=True)
            keyboard.add_hotkey("ctrl+alt+s", lambda: self.events.put(("stop", None)), suppress=True)
            self._hotkeys_bound = True
        except Exception as error:
            self.status_text.set(f"Could not register F8/F9/F10 hotkeys: {error}")

    def unbind_hotkeys(self):
        if self._hotkeys_bound:
            for key in ("f8", "f9", "f10", "ctrl+alt+s"):
                try:
                    keyboard.remove_hotkey(key)
                except Exception:
                    pass
            self._hotkeys_bound = False

    def find_window(self):
        windows = []
        def candidate(hwnd, _):
            title = win32gui.GetWindowText(hwnd)
            if win32gui.IsWindowVisible(hwnd) and "Release" in title and ("Dofus" in title or " - " in title):
                windows.append(hwnd)
        try:
            win32gui.EnumWindows(candidate, None)
            if len(windows) != 1:
                raise ValueError("More than one game window found. Hover the right one and press F8.")
            self._set_window(windows[0])
        except Exception as error:
            self.status_text.set(str(error))

    def _set_window(self, hwnd):
        if self.worker and self.worker.is_alive():
            raise ValueError("Stop the route before selecting another game window.")
        if self.map_watcher is not None:
            self.map_watcher.stop()
            self.map_watcher = None
            self.capture_button.configure(text="Start map capture")
            self.capture_text.set("Map capture: off")
            self.flow_var.set("")
            self.last_location_flow = None
            self.last_location_key = None
            self.current_text.set("Current coordinates: waiting for map capture")
        title = win32gui.GetWindowText(hwnd)
        if "Release" not in title:
            raise ValueError("Hover over the Dofus game window before pressing F8.")
        self.window_handle = hwnd
        self.window_rect = win32gui.GetWindowRect(hwnd)
        self.chat_marks = self._load_chat_marks()
        self.screen_text.set(f"Game window selected · {title}")
        self._update_chat_text()

    def toggle_capture(self):
        if self.map_watcher is not None and self.map_watcher.running:
            self.map_watcher.stop()
            self.map_watcher = None
            self.capture_button.configure(text="Start map capture")
            self.flow_var.set("")
            self.last_location_flow = None
            self.last_location_key = None
            self.current_text.set("Current coordinates: waiting for map capture")
            self.flow_menu.configure(values=[])
            self.capture_text.set("Map capture: off")
            self.status_text.set("Map capture stopped.")
            return
        if self.window_handle is None:
            self.find_window()
        if self.window_handle is None:
            return
        try:
            from .map_watcher import MapWatcher

            self.map_watcher = MapWatcher(self.window_handle, self._network_event)
            self.map_watcher.start()
            self.capture_button.configure(text="Stop map capture")
            self.capture_text.set("Map capture: starting…")
        except Exception as error:
            self.map_watcher = None
            self.capture_button.configure(text="Start map capture")
            self.capture_text.set("Map capture: failed")
            self.status_text.set(f"Could not start map capture: {error}")

    def _network_event(self, kind, value):
        self.events.put((kind, value))

    def _refresh_flows(self):
        if self.map_watcher is None:
            return
        flows = self.map_watcher.flows()
        self.flow_menu.configure(values=flows)
        if self.flow_var.get() not in flows:
            self.flow_var.set(flows[0] if len(flows) == 1 else "")
        selected = self.flow_var.get()
        if selected != self.last_location_flow:
            self.last_location_flow = selected
            self.last_location_key = None
            if selected:
                self._queue_current_location(selected)
            else:
                self.current_text.set("Current coordinates: choose the character connection")
        if self.map_watcher.running:
            self.capture_text.set(f"Map capture ON · {len(flows)} connection(s) with map data")

    def _load_chat_marks(self):
        left, top, right, bottom = self.window_rect
        width, height = right - left, bottom - top
        try:
            saved = json.loads(CHAT_CALIBRATION_FILE.read_text(encoding="utf-8"))
            if saved["window_size"] != [width, height]:
                return {}
            marks = {}
            for name in ("chat_left", "chat_right"):
                if name not in saved["points"]:
                    continue
                x, y = saved["points"][name]
                if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height):
                    return {}
                marks[name] = left + x, top + y
            if len(marks) == 2 and abs(marks["chat_left"][0] - marks["chat_right"][0]) < 12:
                return {}
            return marks
        except (OSError, KeyError, TypeError, ValueError):
            return {}

    def _save_chat_marks(self, marks):
        left, top, right, bottom = self.window_rect
        saved = {
            "window_size": [right - left, bottom - top],
            "points": {name: [x - left, y - top] for name, (x, y) in marks.items()},
        }
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=CHAT_CALIBRATION_FILE.parent, delete=False
        ) as temp:
            temp_path = Path(temp.name)
        try:
            temp_path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
            temp_path.replace(CHAT_CALIBRATION_FILE)
        finally:
            temp_path.unlink(missing_ok=True)

    def calibrate(self, point_name):
        if self.worker and self.worker.is_alive():
            raise ValueError("Stop the route before recalibrating the chat.")
        x, y = pg.position()
        if point_name == "window":
            hwnd = win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), 2)
            self._set_window(hwnd)
            return
        self.check_window()
        left, top, right, bottom = self.window_rect
        if not (left <= x < right and top <= y < bottom):
            raise ValueError("Put the pointer inside the selected game window.")
        marks = {**self.chat_marks, point_name: (x, y)}
        if len(marks) == 2 and abs(marks["chat_left"][0] - marks["chat_right"][0]) < 12:
            raise ValueError("F9 and F10 must mark opposite ends of the chat input.")
        self._save_chat_marks(marks)
        self.chat_marks = marks
        self._update_chat_text()

    def _update_chat_text(self):
        f9 = self.chat_marks.get("chat_left")
        f10 = self.chat_marks.get("chat_right")
        if f9 and f10:
            self.chat_text.set(f"F9: ({f9[0]}, {f9[1]})    F10: ({f10[0]}, {f10[1]})")
        elif f9:
            self.chat_text.set(f"F9: ({f9[0]}, {f9[1]})    Waiting for F10")
        elif f10:
            self.chat_text.set(f"F10: ({f10[0]}, {f10[1]})    Waiting for F9")
        else:
            self.chat_text.set("Chat input not set · press F9/F10")

    def check_window(self):
        if not self.window_handle or not win32gui.IsWindow(self.window_handle):
            raise ValueError("Select the Dofus game window with F8.")
        if win32gui.GetWindowRect(self.window_handle) != self.window_rect:
            raise ValueError("The game window moved or resized. Select it again with F8.")

    def focus_game(self):
        self.check_window()
        if self.stopping.is_set():
            raise InterruptedError("Stopped")
        win32gui.SetForegroundWindow(self.window_handle)
        time.sleep(0.25)
        self.check_window()
        if win32gui.GetForegroundWindow() != self.window_handle:
            raise RuntimeError("Could not focus the selected Dofus window.")

    def delay(self, minimum, maximum):
        deadline = time.monotonic() + random.uniform(minimum, maximum)
        while time.monotonic() < deadline:
            self._wait_until_resumed()
            self.check_window()
            self.stopping.wait(min(0.1, deadline - time.monotonic()))

    def move_mouse_smoothly(self, target):
        sx, sy = pg.position()
        ex, ey = target
        dx, dy = ex - sx, ey - sy
        distance = (dx * dx + dy * dy) ** 0.5
        duration = random.uniform(0.22, 0.48) + min(distance / 6000, 0.22)
        bend = random.uniform(-1, 1) * min(55, distance * 0.15)
        nx, ny = -dy / max(distance, 1), dx / max(distance, 1)
        c1 = (sx + dx * 0.3 + nx * bend, sy + dy * 0.3 + ny * bend)
        c2 = (sx + dx * 0.7 + nx * bend, sy + dy * 0.7 + ny * bend)
        steps = max(12, round(duration * 70))
        for index in range(1, steps + 1):
            self._wait_until_resumed()
            self.check_window()
            t = index / steps
            t = t * t * (3 - 2 * t)
            u = 1 - t
            x = round(u**3 * sx + 3*u*u*t*c1[0] + 3*u*t*t*c2[0] + t**3*ex)
            y = round(u**3 * sy + 3*u*u*t*c1[1] + 3*u*t*t*c2[1] + t**3*ey)
            pg.moveTo(x, y, _pause=False)
            time.sleep(duration / steps)

    def _check_chat_focus(self):
        self.check_window()
        if self.stopping.is_set():
            raise InterruptedError("Stopped before sending the chat command")
        if self.skip_requested.is_set():
            raise SkipCurrentRoute()
        if win32gui.GetForegroundWindow() != self.window_handle:
            raise RuntimeError("Dofus lost focus before the chat command was sent.")

    def send_travel(self, x, y):
        first, second = self.chat_marks["chat_left"], self.chat_marks["chat_right"]
        target = ((first[0] + second[0]) // 2, (first[1] + second[1]) // 2)
        command = f"/travel {x} {y}"
        self.focus_game()
        self.move_mouse_smoothly(target)
        self._check_chat_focus()
        hwnd = win32gui.WindowFromPoint(target)
        if win32gui.GetAncestor(hwnd, 2) != self.window_handle:
            raise RuntimeError("The calibrated chat point is covered by another window.")
        pg.click(*target)
        self.delay(0.3, 0.7)
        self._check_chat_focus()
        pyperclip.copy(command)
        if pyperclip.paste() != command:
            raise RuntimeError("Clipboard did not retain the travel command.")

        for key in ("a", "v"):
            self._wait_until_resumed()
            self._check_chat_focus()
            pg.keyDown("ctrl")
            try:
                self.stopping.wait(0.08)
                self._check_chat_focus()
                if key == "v" and pyperclip.paste() != command:
                    raise RuntimeError("Clipboard changed before the travel command was pasted.")
                pg.press(key)
                self.stopping.wait(0.08)
            finally:
                pg.keyUp("ctrl")
            self.delay(0.12, 0.12)

        self.delay(0.5, 1.0)
        self._check_chat_focus()
        sent_at = time.monotonic()
        pg.press("enter")
        self.events.put(("log", f"TRAVEL {x} {y}"))
        return sent_at

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            self.check_window()
            if self.map_watcher is None or not self.map_watcher.running:
                raise ValueError("Start map capture first.")
            if not self.flow_var.get():
                raise ValueError("Choose the character's game connection.")
            if not {"chat_left", "chat_right"} <= set(self.chat_marks):
                raise ValueError("Set F9 and F10 at the two ends of the chat input.")
            initial = self.map_watcher.snapshot(self.flow_var.get())
            if initial.get("map") is None or initial.get("map") != initial.get("entered"):
                raise ValueError("No confirmed map packet on this connection yet. Reconnect or change map while capture is on.")
            if self._next_route_index() is None:
                self.status_text.set("Every route place is checked. Use Reset or uncheck a place to run it again.")
                return
            self.stopping.clear()
            self.skip_requested.clear()
            self.paused.clear()
            self.active_flow = self.flow_var.get()
            self.start_button.configure(state="disabled")
            self.pause_button.configure(text="Pause", state="normal")
            self.stop_button.configure(text="Stop", state="normal")
            self.skip_button.configure(state="normal")
            self.ready_text.set("Running")
            self.status_text.set("Reading your current map, then starting from the first unchecked place.")
            self.worker = threading.Thread(target=self._run_route, daemon=True)
            self.worker.start()
        except Exception as error:
            self.status_text.set(str(error))

    def _on_flow_selected(self, _event=None):
        self.last_location_flow = self.flow_var.get()
        self.last_location_key = None
        if self.last_location_flow:
            self._queue_current_location(self.last_location_flow)

    def _queue_current_location(self, flow):
        watcher = self.map_watcher
        if watcher is None or not watcher.running:
            self.current_text.set("Current coordinates: waiting for map capture")
            return
        try:
            state = watcher.snapshot(flow)
        except Exception as error:
            self.current_text.set(f"Current coordinates unavailable: {error}")
            return
        map_id = state.get("map")
        if map_id is None or map_id != state.get("entered"):
            self.current_text.set("Current coordinates: waiting for confirmed map packet")
            return
        key = (flow, map_id)
        with self.location_lookup_lock:
            if key == self.last_location_key or key in self.location_lookup_pending:
                return
            self.location_lookup_pending.add(key)
        self.current_text.set(f"Reading current coordinates · map {map_id}…")

        def resolve():
            try:
                coordinates = self._position_for_map(map_id)
                with self.location_lookup_lock:
                    self.last_location_key = key
                self.events.put(("location", (flow, map_id, coordinates)))
            except Exception as error:
                self.events.put(("location_error", (flow, map_id, str(error))))
            finally:
                with self.location_lookup_lock:
                    self.location_lookup_pending.discard(key)

        threading.Thread(target=resolve, daemon=True).start()

    def _position_for_map(self, map_id):
        if map_id in self.map_position_cache:
            return self.map_position_cache[map_id]
        response = requests.get(
            MAPS_API + "/map-positions",
            params={"id": map_id, "$limit": 2},
            headers=MAPS_API_HEADERS,
            timeout=(5, 15),
        )
        response.raise_for_status()
        data = response.json()
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("Unexpected map-position response from DofusDB.")
        matches = [row for row in rows if isinstance(row, dict) and row.get("id") == map_id]
        if len(matches) != 1:
            raise ValueError(f"Map {map_id} has no unique coordinate record in DofusDB.")
        x, y = matches[0].get("posX"), matches[0].get("posY")
        if type(x) is not int or type(y) is not int:
            raise ValueError(f"Map {map_id} has no X,Y coordinates in DofusDB.")
        self.map_position_cache[map_id] = (x, y)
        return x, y

    def _wait_until_resumed(self):
        if self.skip_requested.is_set():
            raise SkipCurrentRoute()
        while self.paused.is_set():
            if self.skip_requested.is_set():
                raise SkipCurrentRoute()
            if self.stopping.wait(0.1):
                raise InterruptedError("Stopped while paused")
        if self.skip_requested.is_set():
            raise SkipCurrentRoute()
        if self.stopping.is_set():
            raise InterruptedError("Stopped")

    def toggle_pause(self):
        if not self.worker or not self.worker.is_alive():
            return
        if self.paused.is_set():
            self.paused.clear()
            self.pause_button.configure(text="Pause")
            self.ready_text.set("Running")
            self.status_text.set("Resumed at the current unchecked place.")
        else:
            self.paused.set()
            self.pause_button.configure(text="Resume")
            self.ready_text.set("Paused")
            self.status_text.set("Paused. Progress is saved; Resume continues here.")

    def stop(self):
        self.stopping.set()
        self.paused.clear()
        if self.worker and self.worker.is_alive():
            self.stop_button.configure(text="Stopping…", state="disabled")
            self.pause_button.configure(state="disabled")
            self.status_text.set("Stopping safely. Saved progress will resume at this place.")
        else:
            self.status_text.set("Stopped. Progress is saved.")
        self._save_progress()

    def _run_route(self):
        try:
            while True:
                self._wait_until_resumed()
                index = self._next_route_index()
                if index is None:
                    break
                self.check_window()
                target = self.routes[index]
                self.active_route_index = index
                self.skip_requested.clear()
                x, y = target["x"], target["y"]
                self.events.put(("current", f"{index+1}/{len(self.routes)} · {target['name']} [{x},{y}]"))
                self.events.put(("status", f"Travelling to {target['name']} [{x},{y}]"))
                watcher = self.map_watcher
                if watcher is None or not watcher.running:
                    raise ValueError("Map capture stopped. Restart capture before continuing.")
                state_before = watcher.snapshot(self.active_flow)
                old_map = state_before.get("map")
                if old_map is None or old_map != state_before.get("entered"):
                    raise ValueError("Waiting for a confirmed current map packet.")
                before = self._position_for_map(old_map)
                self.events.put(("location", (self.active_flow, old_map, before)))
                try:
                    if before == (x, y):
                        self.events.put(("log", f"Already at [{x},{y}]; marked visited."))
                    else:
                        self._wait_until_resumed()
                        self.delay(1.0, 2.5)
                        sent_at = self.send_travel(x, y)
                        deadline = time.monotonic() + 180
                        while time.monotonic() < deadline:
                            self._wait_until_resumed()
                            self.check_window()
                            watcher = self.map_watcher
                            if watcher is None or not watcher.running:
                                raise ValueError("Map capture stopped. Restart capture before continuing.")
                            state = watcher.snapshot(self.active_flow)
                            current_map = state.get("map")
                            packet_arrived = (
                                current_map is not None
                                and current_map != old_map
                                and current_map == state.get("entered")
                                and state.get("map_at", 0) > sent_at
                                and state.get("entered_at", 0) > sent_at
                            )
                            if packet_arrived:
                                location = self._position_for_map(current_map)
                                self.events.put(("location", (self.active_flow, current_map, location)))
                                if location == (x, y):
                                    break
                            if self.stopping.wait(0.8):
                                raise InterruptedError("Stopped")
                        else:
                            raise TimeoutError(f"Arrival was not confirmed at [{x},{y}]. Route stopped.")
                        self.events.put(("log", f"ARRIVAL CONFIRMED [{x},{y}] · map {current_map}"))
                except SkipCurrentRoute:
                    self.events.put(("log", f"SKIPPED {target['name']} [{x},{y}]"))
                self.visited.add(index)
                self._save_progress()
                self.events.put(("progress", sorted(self.visited)))
                if self._next_route_index() is not None:
                    self._wait_until_resumed()
                    self.delay(1.0, 2.5)
            self.events.put(("finished", None))
        except InterruptedError:
            self.events.put(("status", "Route stopped. Progress saved; Start resumes at the first unchecked place."))
        except Exception as error:
            self.events.put(("status", f"ROUTE STOPPED: {error}"))
        finally:
            self.active_route_index = None
            self.stopping.set()
            self.events.put(("worker_stopped", None))

    def _drain_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status_text.set(value)
                elif kind == "map":
                    if value == self.flow_var.get():
                        self._queue_current_location(value)
                elif kind == "location":
                    flow, map_id, coordinates = value
                    watcher = self.map_watcher
                    if flow == self.flow_var.get() and watcher is not None:
                        state = watcher.snapshot(flow)
                        if state.get("map") == map_id and state.get("entered") == map_id:
                            self.current_text.set(f"Current coordinates: [{coordinates[0]},{coordinates[1]}]")
                elif kind == "location_error":
                    flow, map_id, error = value
                    if flow == self.flow_var.get():
                        self.current_text.set(f"Coordinates unavailable · map {map_id}")
                        self.status_text.set(f"Could not resolve map coordinates: {error}")
                elif kind == "calibrate":
                    try:
                        self.calibrate(value)
                    except Exception as error:
                        self.status_text.set(str(error))
                elif kind == "stop":
                    self.stop()
                elif kind == "current":
                    self.status_text.set(value)
                elif kind == "progress":
                    self.visited = set(value)
                    self._render_route()
                elif kind == "log":
                    self.status_text.set(value)
                elif kind == "finished":
                    self.status_text.set("Route complete. Every unchecked coordinate was confirmed.")
                elif kind == "worker_stopped":
                    self.start_button.configure(state="normal")
                    self.pause_button.configure(text="Pause", state="disabled")
                    self.skip_button.configure(state="disabled")
                    self.stop_button.configure(text="Stop", state="disabled")
                    self.ready_text.set("Ready")
        except queue.Empty:
            pass
        self._refresh_flows()
        self.root.after(250, self._drain_events)

    def close(self):
        self.stopping.set()
        self._save_progress()
        if self.map_watcher is not None:
            self.map_watcher.stop()
        self.unbind_hotkeys()

    def activate(self):
        self.bind_hotkeys()

    def stop_if_running(self):
        if self.worker and self.worker.is_alive():
            self.stop()
        if self.map_watcher is not None:
            self.map_watcher.stop()
            self.map_watcher = None
            self.flow_var.set("")
            self.last_location_flow = None
            self.last_location_key = None
            self.current_text.set("Current coordinates: waiting for map capture")
            self.flow_menu.configure(values=[])
            self.capture_button.configure(text="Start map capture")
            self.capture_text.set("Map capture: off")
        self.unbind_hotkeys()
