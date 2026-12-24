"""Shared click-sequence helpers for Skip Enutrosor."""

import json
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
import ctypes

BG = "#101216"
PANEL = "#1B2027"
SOFT = "#242B33"
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ACCENT = "#BBDD75"


def _parse_seconds(value, default=1.0):
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        number = default
    return min(max(number, 0.0), 120.0)


def normalize_steps(raw):
    steps = []
    if not isinstance(raw, list):
        return steps
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            x = int(item.get("x"))
            y = int(item.get("y"))
        except (TypeError, ValueError):
            continue
        fallback = item.get("wait", 1)
        wait_min = _parse_seconds(item.get("wait_min", fallback), 1.0)
        wait_max = _parse_seconds(item.get("wait_max", fallback), 1.0)
        if wait_max < wait_min:
            wait_min, wait_max = wait_max, wait_min
        clicks_fallback = item.get("clicks", 1)
        clicks_min = _parse_clicks(item.get("clicks_min", clicks_fallback), 1)
        clicks_max = _parse_clicks(item.get("clicks_max", clicks_fallback), 1)
        if clicks_max < clicks_min:
            clicks_min, clicks_max = clicks_max, clicks_min
        screen = item.get("screen")
        if isinstance(screen, (list, tuple)) and len(screen) == 2:
            try:
                screen = [int(screen[0]), int(screen[1])]
            except (TypeError, ValueError):
                screen = None
        else:
            screen = None
        steps.append({
            "x": x, "y": y,
            "wait": wait_max,
            "wait_min": wait_min,
            "wait_max": wait_max,
            "clicks_min": clicks_min,
            "clicks_max": clicks_max,
            "screen": screen,
        })
    return steps


def _parse_clicks(value, default=1):
    try:
        number = int(float(str(value).replace(",", ".")))
    except (TypeError, ValueError):
        number = default
    return min(max(number, 1), 12)


def clicks_label(step):
    low = int(step.get("clicks_min", 1))
    high = int(step.get("clicks_max", low))
    if low == high:
        return f"{low}×"
    return f"{low}–{high}×"


def wait_label(step):
    low = float(step.get("wait_min", step.get("wait", 1)))
    high = float(step.get("wait_max", step.get("wait", 1)))
    if abs(high - low) < 0.05:
        return f"{low:g}s"
    return f"{low:g}–{high:g}s"


def looks_like_screen(x, y):
    return abs(int(x)) >= 50 or abs(int(y)) >= 50


def click_point_for(step):
    screen = step.get("screen")
    if screen:
        return int(screen[0]), int(screen[1])
    if looks_like_screen(step["x"], step["y"]):
        return int(step["x"]), int(step["y"])
    return None


def merge_screens(host_steps, local_steps):
    merged = []
    local_steps = local_steps or []
    for index, step in enumerate(host_steps):
        copy = dict(step)
        if index < len(local_steps) and local_steps[index].get("screen"):
            copy["screen"] = list(local_steps[index]["screen"])
        merged.append(copy)
    return merged


def monitor_bounds():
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


def saves_dir():
    folder = Path(os.environ.get("APPDATA", Path.home())) / "DofusTools" / "skip_enutrosor_saves"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def monitor_label(monitors, index):
    if not monitors:
        return "No screen detected"
    left, top, right, bottom = monitors[index]
    return f"Screen {index + 1} · {right - left} × {bottom - top} · ({left}, {top})"


def pick_screen_point(root, message, on_picked, monitor=None):
    if monitor is None:
        monitor = monitor_bounds()[0]
    left, top, right, bottom = map(int, monitor)
    overlay = tk.Toplevel(root)
    overlay.overrideredirect(True)
    overlay.attributes("-topmost", True)
    try:
        overlay.attributes("-alpha", 0.22)
    except tk.TclError:
        pass
    overlay.configure(bg="#000000")
    overlay.geometry(f"{right - left}x{bottom - top}{left:+d}{top:+d}")
    canvas = tk.Canvas(overlay, bg="#000000", highlightthickness=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    canvas.create_text(24, 24, anchor="nw",
                       text=f"{message}  ·  this screen only  ·  Esc cancels",
                       fill="#FFFFFF", font=("Segoe UI", 16, "bold"))

    def cancel(_event=None):
        try:
            overlay.grab_release()
            overlay.destroy()
        except tk.TclError:
            pass

    def finish(event):
        on_picked(int(event.x_root), int(event.y_root))
        cancel()

    overlay.bind("<Button-1>", finish)
    overlay.bind("<Escape>", cancel)
    overlay.focus_force()
    overlay.grab_set()


class SequenceEditor:
    def __init__(self, parent, root, on_change=None, monitor_index=0):
        self.root = root
        self.on_change = on_change
        self.steps = []
        self.monitors = monitor_bounds() or [(0, 0, 1920, 1080)]
        self.monitor_index = min(max(int(monitor_index or 0), 0),
                                 max(len(self.monitors) - 1, 0))
        self.x_var = tk.StringVar()
        self.y_var = tk.StringVar()
        self.wait_min_var = tk.StringVar(value="1")
        self.wait_max_var = tk.StringVar(value="2")
        self.clicks_min_var = tk.StringVar(value="1")
        self.clicks_max_var = tk.StringVar(value="1")
        box = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        self.frame = box
        box.pack(fill="both", expand=True)
        tk.Label(
            box,
            text="Click sequence",
            bg=PANEL, fg=ACCENT, font=("Segoe UI", 12, "bold"), anchor="w",
            wraplength=820, justify="left",
        ).pack(fill="x", padx=12, pady=(10, 6))

        screen_row = tk.Frame(box, bg=PANEL)
        screen_row.pack(fill="x", padx=12, pady=(0, 8))
        tk.Label(screen_row, text="Screen for Pick", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))
        style = ttk.Style(self.root)
        style.configure("SEN.TCombobox", fieldbackground=SOFT, background=SOFT,
                        foreground=TEXT, arrowcolor=ACCENT, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, padding=(8, 6))
        style.map("SEN.TCombobox",
                  fieldbackground=[("readonly", SOFT), ("focus", SOFT)],
                  foreground=[("readonly", TEXT), ("focus", TEXT)],
                  selectbackground=[("readonly", SOFT)],
                  selectforeground=[("readonly", TEXT)])
        self.monitor_var = tk.StringVar(value=monitor_label(self.monitors, self.monitor_index))
        self.monitor_menu = ttk.Combobox(
            screen_row, textvariable=self.monitor_var,
            values=[monitor_label(self.monitors, i) for i in range(len(self.monitors))],
            state="readonly", width=42, style="SEN.TCombobox")
        self.monitor_menu.pack(side="left", fill="x", expand=True)
        self.monitor_menu.current(self.monitor_index)
        self.monitor_menu.bind("<<ComboboxSelected>>", self._choose_monitor)
        tk.Button(screen_row, text="Refresh", command=self._refresh_monitors,
                  bg=SOFT, fg=ACCENT, activebackground=BORDER, relief="flat",
                  bd=0, font=("Segoe UI", 9, "bold"), padx=10, pady=6,
                  cursor="hand2").pack(side="left", padx=(8, 0))
        tk.Button(screen_row, text="Save", command=self.save_profile,
                  bg=SOFT, fg=ACCENT, activebackground=BORDER, relief="flat",
                  bd=0, font=("Segoe UI", 9, "bold"), padx=10, pady=6,
                  cursor="hand2").pack(side="left", padx=(8, 0))
        tk.Button(screen_row, text="Load", command=self.load_profile,
                  bg=SOFT, fg=ACCENT, activebackground=BORDER, relief="flat",
                  bd=0, font=("Segoe UI", 9, "bold"), padx=10, pady=6,
                  cursor="hand2").pack(side="left", padx=(8, 0))

        fields = tk.Frame(box, bg=PANEL)
        fields.pack(fill="x", padx=12, pady=(0, 8))
        self._coord_field(fields, "X", self.x_var, 0)
        self._coord_field(fields, "Y", self.y_var, 1)
        self._coord_field(fields, "Wait from (s)", self.wait_min_var, 2)
        self._coord_field(fields, "to (s)", self.wait_max_var, 3)
        self._coord_field(fields, "Clicks from", self.clicks_min_var, 4)
        self._coord_field(fields, "to", self.clicks_max_var, 5)
        actions = tk.Frame(box, bg=PANEL)
        actions.pack(fill="x", padx=12, pady=(0, 8))
        for text, command in (
            ("Add step", self.add_step),
            ("Update", self.update_selected),
            ("Pick", self.pick_selected),
            ("Delete", self.delete_selected),
            ("Up", lambda: self.move_selected(-1)),
            ("Down", lambda: self.move_selected(1)),
        ):
            tk.Button(actions, text=text, command=command, bg=SOFT, fg=TEXT,
                      activebackground=ACCENT, activeforeground="#141B12",
                      relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                      padx=10, pady=6, cursor="hand2").pack(side="left", padx=(0, 6))

        table_frame = tk.Frame(box, bg=PANEL)
        table_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        columns = ("step", "xy", "wait", "clicks", "click")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings",
                                  style="SEN.Treeview", selectmode="browse", height=6)
        for col, title, width in (
            ("step", "#", 36), ("xy", "Go to", 120),
            ("wait", "Wait range", 110), ("clicks", "Clicks", 80),
            ("click", "Screen click", 160),
        ):
            self.table.heading(col, text=title)
            self.table.column(col, width=width, anchor="center")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview, style="SEN.Vertical.TScrollbar")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.table.bind("<<TreeviewSelect>>", self._on_select)

    @staticmethod
    def _coord_field(parent, label, var, index):
        tk.Label(parent, text=label, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
        entry = tk.Entry(parent, textvariable=var, bg=SOFT, fg=TEXT,
                         insertbackground=TEXT, relief="flat",
                         font=("Segoe UI", 11), width=6, justify="center")
        entry.pack(side="left", padx=(0, 14), ipady=4)

    def set_steps(self, steps):
        self.steps = normalize_steps(steps)
        self._refresh()

    def get_steps(self):
        return [dict(step) for step in self.steps]

    def ready_count(self):
        return sum(1 for step in self.steps if click_point_for(step))

    def _read_fields(self):
        x = int(self.x_var.get().strip())
        y = int(self.y_var.get().strip())
        wait_min = _parse_seconds(self.wait_min_var.get().strip(), 1.0)
        wait_max = _parse_seconds(self.wait_max_var.get().strip(), wait_min)
        if wait_max < wait_min:
            wait_min, wait_max = wait_max, wait_min
        clicks_min = _parse_clicks(self.clicks_min_var.get().strip(), 1)
        clicks_max = _parse_clicks(self.clicks_max_var.get().strip(), clicks_min)
        if clicks_max < clicks_min:
            clicks_min, clicks_max = clicks_max, clicks_min
        return x, y, wait_min, wait_max, clicks_min, clicks_max

    def add_step(self):
        try:
            x, y, wait_min, wait_max, clicks_min, clicks_max = self._read_fields()
        except ValueError:
            return
        screen = [x, y] if looks_like_screen(x, y) else None
        self.steps.append({
            "x": x, "y": y, "wait": wait_max,
            "wait_min": wait_min, "wait_max": wait_max,
            "clicks_min": clicks_min, "clicks_max": clicks_max,
            "screen": screen,
        })
        self._changed()

    def update_selected(self):
        index = self._selected_index()
        if index is None:
            return
        try:
            x, y, wait_min, wait_max, clicks_min, clicks_max = self._read_fields()
        except ValueError:
            return
        step = self.steps[index]
        step["x"], step["y"] = x, y
        step["wait_min"], step["wait_max"], step["wait"] = wait_min, wait_max, wait_max
        step["clicks_min"], step["clicks_max"] = clicks_min, clicks_max
        if looks_like_screen(x, y) and not step.get("screen"):
            step["screen"] = [x, y]
        self._changed()

    def delete_selected(self):
        index = self._selected_index()
        if index is None:
            return
        del self.steps[index]
        self._changed()

    def move_selected(self, delta):
        index = self._selected_index()
        if index is None:
            return
        target = index + delta
        if not 0 <= target < len(self.steps):
            return
        self.steps[index], self.steps[target] = self.steps[target], self.steps[index]
        self._changed()
        self.table.selection_set(str(target))

    def pick_selected(self):
        index = self._selected_index()

        def apply(x, y):
            if index is None:
                wait_min = _parse_seconds(self.wait_min_var.get(), 1.0)
                wait_max = _parse_seconds(self.wait_max_var.get(), max(wait_min, 2.0))
                if wait_max < wait_min:
                    wait_min, wait_max = wait_max, wait_min
                clicks_min = _parse_clicks(self.clicks_min_var.get(), 1)
                clicks_max = _parse_clicks(self.clicks_max_var.get(), clicks_min)
                if clicks_max < clicks_min:
                    clicks_min, clicks_max = clicks_max, clicks_min
                self.steps.append({
                    "x": x, "y": y, "wait": wait_max,
                    "wait_min": wait_min, "wait_max": wait_max,
                    "clicks_min": clicks_min, "clicks_max": clicks_max,
                    "screen": [x, y],
                })
            else:
                step = self.steps[index]
                if not looks_like_screen(step["x"], step["y"]):
                    pass
                else:
                    step["x"], step["y"] = x, y
                step["screen"] = [x, y]
            self.x_var.set(str(x))
            self.y_var.set(str(y))
            self._changed()

        pick_screen_point(
            self.root, "Click the point for this step", apply,
            monitor=self.monitors[self.monitor_index],
        )

    def selected_monitor(self):
        return self.monitors[self.monitor_index]

    def export_profile(self):
        return {
            "sequence": self.get_steps(),
            "monitor_index": self.monitor_index,
        }

    def import_profile(self, data):
        if not isinstance(data, dict):
            return
        if "monitor_index" in data:
            self.monitor_index = min(max(int(data.get("monitor_index") or 0), 0),
                                     max(len(self.monitors) - 1, 0))
            self.monitor_menu.current(self.monitor_index)
            self.monitor_var.set(monitor_label(self.monitors, self.monitor_index))
        self.set_steps(data.get("sequence") or [])
        self._changed()

    def save_profile(self):
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save Skip Enutrosor settings",
            initialdir=str(saves_dir()),
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        Path(path).write_text(json.dumps(self.export_profile(), indent=2), encoding="utf-8")

    def load_profile(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Load Skip Enutrosor settings",
            initialdir=str(saves_dir()),
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.import_profile(data)

    def _choose_monitor(self, _event=None):
        index = self.monitor_menu.current()
        if index < 0:
            return
        self.monitor_index = index
        if self.on_change:
            self.on_change()

    def _refresh_monitors(self):
        self.monitors = monitor_bounds() or self.monitors
        self.monitor_index = min(self.monitor_index, max(len(self.monitors) - 1, 0))
        self.monitor_menu.configure(
            values=[monitor_label(self.monitors, i) for i in range(len(self.monitors))]
        )
        self.monitor_menu.current(self.monitor_index)
        self.monitor_var.set(monitor_label(self.monitors, self.monitor_index))
        if self.on_change:
            self.on_change()

    def _selected_index(self):
        selected = self.table.selection()
        if not selected:
            return None
        return int(selected[0])

    def _on_select(self, _event=None):
        index = self._selected_index()
        if index is None:
            return
        step = self.steps[index]
        self.x_var.set(str(step["x"]))
        self.y_var.set(str(step["y"]))
        self.wait_min_var.set(f"{float(step.get('wait_min', step.get('wait', 1))):g}")
        self.wait_max_var.set(f"{float(step.get('wait_max', step.get('wait', 1))):g}")
        self.clicks_min_var.set(str(int(step.get("clicks_min", 1))))
        self.clicks_max_var.set(str(int(step.get("clicks_max", 1))))

    def _refresh(self):
        selected = self.table.selection()
        self.table.delete(*self.table.get_children())
        for index, step in enumerate(self.steps):
            point = click_point_for(step)
            click_text = f"{point[0]}, {point[1]}" if point else "pick on this PC"
            self.table.insert("", "end", iid=str(index), values=(
                index + 1,
                f"{step['x']}, {step['y']}",
                wait_label(step),
                clicks_label(step),
                click_text,
            ))
        if selected and selected[0] in {str(i) for i in range(len(self.steps))}:
            self.table.selection_set(selected[0])

    def _changed(self):
        self._refresh()
        if self.on_change:
            self.on_change()
