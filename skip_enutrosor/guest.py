"""Small guest: run a Host click sequence with human mouse movement."""

import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import queue
import random
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
import urllib.request
import uuid
import ctypes

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import pyautogui
import win32gui

from skip_enutrosor.protocol import HTTP_PORT, UDP_PORT, read_run_packet
from skip_enutrosor.sequence import (
    SequenceEditor, click_point_for, merge_screens, normalize_steps,
    wait_label, clicks_label,
)

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0

BG = "#101216"
PANEL = "#1B2027"
SOFT = "#242B33"
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ACCENT = "#BBDD75"
PORT = HTTP_PORT
HEARTBEAT_IDLE = 2.0


def settings_path():
    path = Path(os.environ.get("APPDATA", Path.home())) / "DofusTools"
    path.mkdir(parents=True, exist_ok=True)
    return path / "skip_enutrosor_guest.json"


def move_mouse_human(target):
    """Curve to the point with a new random path each time. No teleport."""
    start = pyautogui.position()
    x, y = float(start.x), float(start.y)
    ex, ey = float(target[0]), float(target[1])
    dx, dy = ex - x, ey - y
    distance = math.hypot(dx, dy)
    if distance < 2:
        pyautogui.moveTo(round(ex), round(ey), _pause=False)
        return
    duration = random.uniform(0.28, 0.62) + min(distance / 5200, 0.35)
    nx, ny = -dy / distance, dx / distance
    max_bend = min(78, distance * 0.28)
    min_bend = min(12, max_bend * 0.4)
    bend1 = random.choice((-1, 1)) * random.uniform(min_bend, max_bend)
    bend2 = random.choice((-1, 1)) * random.uniform(min_bend, max_bend)
    if random.random() < 0.35:
        overshoot = random.uniform(8, 22)
        ex += (dx / distance) * overshoot
        ey += (dy / distance) * overshoot
        dx, dy = ex - x, ey - y
    c1 = (x + dx * random.uniform(0.22, 0.38) + nx * bend1,
          y + dy * random.uniform(0.22, 0.38) + ny * bend1)
    c2 = (x + dx * random.uniform(0.58, 0.78) + nx * bend2,
          y + dy * random.uniform(0.58, 0.78) + ny * bend2)
    steps = max(16, round(duration * 78))
    end_x, end_y = float(target[0]), float(target[1])
    for index in range(1, steps + 1):
        t = index / steps
        t = t * t * (3 - 2 * t)
        u = 1 - t
        px = u**3 * x + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * ex
        py = u**3 * y + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * ey
        if index < steps - 2:
            px += random.uniform(-1.1, 1.1)
            py += random.uniform(-1.1, 1.1)
        else:
            mix = (index - (steps - 2)) / 2
            px = px * (1 - mix) + end_x * mix
            py = py * (1 - mix) + end_y * mix
        pyautogui.moveTo(round(px), round(py), _pause=False)
        time.sleep(duration / steps)
    pyautogui.moveTo(round(end_x), round(end_y), _pause=False)


def random_wait(step, previous=None):
    low = float(step.get("wait_min", step.get("wait", 1)))
    high = float(step.get("wait_max", step.get("wait", 1)))
    if high < low:
        low, high = high, low
    if high - low < 0.05:
        return round(low, 2)
    choice = random.uniform(low, high)
    if previous is not None and abs(choice - previous) < 0.08:
        if previous - low > high - previous:
            choice = random.uniform(low, max(low, previous - 0.12))
        else:
            choice = random.uniform(min(high, previous + 0.12), high)
    return round(choice, 2)


def offset_click(point, recent_points):
    x, y = point
    rng = random.SystemRandom()
    for _ in range(24):
        dx = rng.choice((-1, 1)) * rng.uniform(4, 18)
        dy = rng.uniform(-8, 8)
        candidate = (round(x + dx), round(y + dy))
        if candidate == (x, y):
            continue
        if all(math.hypot(candidate[0] - px, candidate[1] - py) >= 6
               for px, py in recent_points):
            return candidate
    return (round(x + random.choice((-1, 1)) * random.uniform(8, 16)),
            round(y + random.uniform(-6, 6)))


def focus_window_at(point):
    x, y = point
    try:
        hwnd = win32gui.WindowFromPoint((int(x), int(y)))
        if not hwnd:
            return False
        root = win32gui.GetAncestor(hwnd, 2) or hwnd
        title = win32gui.GetWindowText(root)
        if "Release" in title or "Dofus" in title:
            win32gui.ShowWindow(root, 9)
            win32gui.SetForegroundWindow(root)
            time.sleep(random.uniform(0.08, 0.16))
        return True
    except Exception:
        return False


class GuestApp:
    def __init__(self, root=None, host=None, embedded=None):
        self.owns_root = root is None
        self.root = root or tk.Tk()
        self.host = host or self.root
        self.embedded = (not self.owns_root) if embedded is None else embedded
        self.host.configure(bg=BG)
        if self.owns_root:
            self.root.title("Skip Enutrosor Guest — © houssamX")
            self.root.geometry("520x560")
            self.root.minsize(480, 500)
            self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.path = settings_path()
        self.config = self._load_config()
        self.network_config = None
        self.queue = queue.Queue()
        self.thread = None
        self.udp_thread = None
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.click_count = 0
        self.udp_port = UDP_PORT
        self.sequence_rev = int(self.config.get("sequence_rev", 0) or 0)
        self.pending_run_id = 0
        self.last_run_id = 0
        self.playing = False
        self.recent_click_points = []
        self.last_wait_by_step = {}
        self.last_clicks_by_step = {}
        self.last_combo = None
        self.host_var = tk.StringVar(value=self.config.get("host", ""))
        self.port_var = tk.StringVar(value=str(self.config.get("port", PORT)))
        self.token_var = tk.StringVar(value=self.config.get("token", ""))
        self.name_var = tk.StringVar(
            value=self.config.get("name", os.environ.get("COMPUTERNAME", "Dofus PC"))
        )
        self.status_var = tk.StringVar(
            value="1) Host IP + token  2) Pick steps on this screen  3) Press CONNECT. Then Host presses SEND."
        )
        self._build()
        self.editor.set_steps(self.config.get("sequence") or [])
        self.root.after(400, self._drain_queue)

    def _load_config(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not data.get("device_id"):
                data["device_id"] = str(uuid.uuid4())
            data["sequence"] = normalize_steps(data.get("sequence"))
            return data
        except (OSError, ValueError, TypeError):
            return {"device_id": str(uuid.uuid4()), "sequence": [], "monitor_index": 0}

    def _save_config(self):
        self.config.update({
            "host": self.host_var.get().strip(),
            "port": int(self.port_var.get().strip() or PORT),
            "token": self.token_var.get().strip(),
            "name": self.name_var.get().strip() or "Dofus PC",
            "sequence": self.editor.get_steps(),
            "monitor_index": self.editor.monitor_index,
            "sequence_rev": self.sequence_rev,
        })
        self.path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def _build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("SEN.Vertical.TScrollbar", background=SOFT, troughcolor="#13171C",
                        bordercolor="#13171C", lightcolor=SOFT, darkcolor=SOFT,
                        arrowcolor=MUTED, relief="flat", borderwidth=0)
        style.map("SEN.Vertical.TScrollbar", background=[("active", BORDER)])
        style.configure("SEN.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=26, bordercolor=BORDER)
        style.configure("SEN.Treeview.Heading", background=SOFT,
                        foreground=ACCENT, relief="flat")
        style.map("SEN.Treeview", background=[("selected", "#34432A")],
                  foreground=[("selected", TEXT)])
        outer = tk.Frame(self.host, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=16)
        if self.owns_root:
            header = tk.Frame(outer, bg=BG)
            header.pack(fill="x")
            tk.Label(header, text="SKIP ENUTROSOR · GUEST", bg=BG, fg=TEXT,
                     font=("Segoe UI", 16, "bold"), anchor="w").pack(side="left")
            tk.Label(header, text="© houssamX", bg=BG, fg=MUTED,
                     font=("Segoe UI", 9, "bold")).pack(side="right")
            tk.Frame(outer, bg=ACCENT, height=3).pack(fill="x", pady=(8, 12))
        tk.Label(outer,
                 text="This PC keeps the click chain. Fill Host IP and token, Pick each step, then CONNECT. That registers this PC. Host SEND starts it.",
                 bg=BG, fg=MUTED, font=("Segoe UI", 10), anchor="w",
                 wraplength=500, justify="left").pack(fill="x", pady=(0, 10))

        form = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        form.pack(fill="x", pady=(0, 10))
        tk.Label(form, text="LAN connection", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold"), anchor="w").grid(
                     row=0, column=0, columnspan=3, sticky="ew", padx=12, pady=(8, 1))
        self._field(form, "Host IP", self.host_var, 0, paste=True)
        self._field(form, "Port", self.port_var, 1)
        self._field(form, "Device name", self.name_var, 2)
        self._field(form, "Device token", self.token_var, 3, show="•", paste=True)

        self.editor = SequenceEditor(
            outer, self.root, on_change=self._save_config,
            monitor_index=self.config.get("monitor_index", 0),
        )

        row = tk.Frame(outer, bg=BG)
        row.pack(side="bottom", before=self.editor.frame, fill="x", pady=(8, 0))
        self.connect_button = tk.Button(
            row, text="CONNECT", command=self.connect,
            bg=ACCENT, fg="#141B12", activebackground="#D0EB98", relief="flat",
            bd=0, font=("Segoe UI", 12, "bold"), padx=24, pady=8, cursor="hand2")
        self.connect_button.pack(side="left")
        tk.Label(outer, textvariable=self.status_var, bg=BG, fg=MUTED,
                 font=("Segoe UI", 10), anchor="w", justify="left",
                 wraplength=500).pack(side="bottom", before=row, fill="x", pady=(6, 0))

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
            tk.Button(parent, text="Paste", command=lambda: self._paste(var),
                      bg=SOFT, fg=ACCENT, activebackground=BORDER, relief="flat",
                      bd=0, font=("Segoe UI", 9, "bold"), padx=10, pady=5,
                      cursor="hand2").grid(row=row, column=2, sticky="e",
                                           padx=(4, 12), pady=5)
        parent.grid_columnconfigure(1, weight=1)

    def _paste(self, variable):
        try:
            variable.set(self.root.clipboard_get().strip())
            self.status_var.set("Clipboard text pasted.")
        except tk.TclError:
            self.status_var.set("Clipboard is empty or does not contain text.")

    @staticmethod
    def _button(parent, text, command):
        tk.Button(parent, text=text, command=command, bg=ACCENT, fg="#141B12",
                  activebackground="#D0EB98", relief="flat", bd=0,
                  font=("Segoe UI", 10, "bold"), padx=14, pady=7,
                  cursor="hand2").pack(side="left", padx=(0, 8))

    def connect(self):
        try:
            if not self.host_var.get().strip():
                raise ValueError("Enter the Host IP shown on the control PC.")
            port = int(self.port_var.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            if len(self.token_var.get().strip()) < 32:
                raise ValueError("Enter the full device token from the Host.")
            self._save_config()
            self.network_config = {
                "host": self.host_var.get().strip(),
                "port": port,
                "token": self.token_var.get().strip(),
                "name": self.name_var.get().strip() or os.environ.get("COMPUTERNAME", "Dofus PC"),
            }
            if self.thread and self.thread.is_alive():
                self.status_var.set("Already connected. This PC's steps are already on the Host. Wait for SEND.")
                return
            self.closed.clear()
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
            self.udp_thread = threading.Thread(target=self._udp_loop, daemon=True)
            self.udp_thread.start()
            self.connect_button.configure(text="CONNECTED")
            self.status_var.set("Connecting… After CONNECT this PC appears on Host. Host then presses SEND.")
        except Exception as error:
            self.status_var.set(str(error))

    def _post(self, payload):
        config = self.network_config
        token = config["token"]
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hmac.new(token.encode(), timestamp.encode() + b"\n" + body,
                             hashlib.sha256).hexdigest()
        request = urllib.request.Request(
            f"http://{config['host']}:{config['port']}/heartbeat",
            data=body, method="POST",
            headers={"Content-Type": "application/json", "X-Timestamp": timestamp,
                     "X-Signature": signature},
        )
        with urllib.request.urlopen(request, timeout=1.5) as response:
            envelope = json.loads(response.read().decode("utf-8"))
        data = envelope.get("data", {})
        expected = hmac.new(token.encode(), json.dumps(
            data, separators=(",", ":")).encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, envelope.get("signature", "")):
            raise ValueError("Host signature did not match.")
        return data

    def _click_point(self, point, wait_used=None, extra_clicks=0):
        target = offset_click(point, self.recent_click_points)
        if self.last_combo is not None:
            last_point, last_wait = self.last_combo
            if wait_used is not None and abs(wait_used - last_wait) < 0.05:
                if math.hypot(target[0] - last_point[0], target[1] - last_point[1]) < 5:
                    target = offset_click(point, self.recent_click_points + [last_point])
        focus_window_at(target)
        move_mouse_human(target)
        time.sleep(random.uniform(0.05, 0.14))
        pyautogui.click()
        self.click_count += 1
        self.recent_click_points.append(target)
        for _ in range(max(0, extra_clicks)):
            time.sleep(random.uniform(0.07, 0.18))
            follow = offset_click(target, self.recent_click_points)
            move_mouse_human(follow)
            time.sleep(random.uniform(0.03, 0.09))
            pyautogui.click()
            self.click_count += 1
            self.recent_click_points.append(follow)
            target = follow
        del self.recent_click_points[:-10]
        return target

    def _status(self, text):
        self.queue.put(("status", text))

    def _apply_host_sequence(self, host_steps, sequence_rev=None):
        host_steps = normalize_steps(host_steps)
        if not host_steps:
            return
        with self.lock:
            local = self.editor.get_steps()
            same = (
                len(local) == len(host_steps)
                and all(
                    local[i]["x"] == host_steps[i]["x"]
                    and local[i]["y"] == host_steps[i]["y"]
                    and local[i].get("wait_min") == host_steps[i].get("wait_min")
                    and local[i].get("wait_max") == host_steps[i].get("wait_max")
                    and local[i].get("clicks_min") == host_steps[i].get("clicks_min")
                    and local[i].get("clicks_max") == host_steps[i].get("clicks_max")
                    for i in range(len(local))
                )
            )
            if same:
                if sequence_rev is not None:
                    self.sequence_rev = int(sequence_rev)
                return
            merged = merge_screens(host_steps, local)
            if sequence_rev is not None:
                self.sequence_rev = int(sequence_rev)
        self.queue.put(("sequence", merged))

    def _request_run(self, command_id):
        command_id = int(command_id)
        with self.lock:
            if command_id <= self.last_run_id:
                return
            if self.playing:
                return
            self.pending_run_id = command_id

    def _bind_udp(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for port in range(UDP_PORT, UDP_PORT + 8):
            try:
                sock.bind(("", port))
                self.udp_port = port
                sock.settimeout(0.5)
                return sock
            except OSError:
                continue
        sock.close()
        return None

    def _udp_loop(self):
        sock = self._bind_udp()
        if sock is None:
            self._status("UDP listen failed. Guest will still receive Run over HTTP, a bit slower.")
            return
        while not self.closed.is_set():
            try:
                raw, _addr = sock.recvfrom(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                token = (self.network_config or {}).get("token") or ""
                if len(token) < 32:
                    continue
                command_id, sequence = read_run_packet(token, raw)
                if sequence:
                    self._apply_host_sequence(sequence)
                self._request_run(command_id)
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                continue
        try:
            sock.close()
        except OSError:
            pass

    def _loop(self):
        last_command_id = None
        last_beat = 0.0
        last_status = ""
        step_index = 0
        wait_until = 0.0
        play_steps = []
        while not self.closed.is_set():
            now = time.time()
            with self.lock:
                local_steps = self.editor.get_steps()
                playing = self.playing
                pending_id = self.pending_run_id
            ready = sum(1 for step in local_steps if click_point_for(step))
            if playing:
                state = f"Playing step {min(step_index + 1, len(play_steps))}/{len(play_steps)}"
            else:
                state = "Connected · waiting for Run sequence"

            if now - last_beat >= HEARTBEAT_IDLE:
                last_beat = now
                payload = {
                    "device_id": self.config["device_id"],
                    "name": self.network_config["name"],
                    "state": state,
                    "ready": ready,
                    "needed": len(local_steps),
                    "clicks": self.click_count,
                    "udp_port": self.udp_port,
                    "sequence_rev": self.sequence_rev,
                }
                try:
                    reply = self._post(payload)
                    host_rev = int(reply.get("sequence_rev", 0) or 0)
                    host_steps = reply.get("sequence")
                    if host_steps:
                        self._apply_host_sequence(host_steps, host_rev)
                        with self.lock:
                            local_steps = merge_screens(
                                normalize_steps(host_steps), self.editor.get_steps()
                            )
                    elif host_rev:
                        self.sequence_rev = host_rev
                    command_id = int(reply.get("command_id", 0))
                    if last_command_id is None:
                        last_command_id = command_id
                        with self.lock:
                            self.last_run_id = max(self.last_run_id, command_id)
                    elif command_id > last_command_id:
                        last_command_id = command_id
                        self._request_run(command_id)
                except Exception as error:
                    message = f"Cannot reach Host: {error}"
                    if message != last_status:
                        last_status = message
                        self._status(message)

            with self.lock:
                pending_id = self.pending_run_id
                playing = self.playing

            if playing:
                if now < wait_until:
                    remain = wait_until - now
                    message = f"Waiting {remain:.1f}s before next step…"
                    if message != last_status:
                        last_status = message
                        self._status(message)
                    self.closed.wait(min(0.25, max(0.05, wait_until - time.time())))
                    continue
                if step_index >= len(play_steps):
                    with self.lock:
                        self.playing = False
                        self.pending_run_id = 0
                    last_status = "Sequence finished. Waiting for Host."
                    self._status(last_status)
                    self.closed.wait(0.2)
                    continue
                step = play_steps[step_index]
                point = click_point_for(step)
                if not point:
                    with self.lock:
                        self.playing = False
                        self.pending_run_id = 0
                    last_status = (
                        f"Step {step_index + 1} ({step['x']}, {step['y']}) has no screen click. Pick it."
                    )
                    self._status(last_status)
                    continue
                previous_wait = self.last_wait_by_step.get(step_index)
                wait_used = random_wait(step, previous_wait)
                if self.last_combo is not None:
                    last_point, last_wait = self.last_combo
                    tries = 0
                    while abs(wait_used - last_wait) < 0.05 and tries < 8:
                        wait_used = random_wait(step, last_wait)
                        tries += 1
                clicks_min = int(step.get("clicks_min", 1))
                clicks_max = int(step.get("clicks_max", clicks_min))
                if clicks_max < clicks_min:
                    clicks_min, clicks_max = clicks_max, clicks_min
                clicks_used = random.randint(clicks_min, clicks_max)
                previous_clicks = self.last_clicks_by_step.get(step_index)
                if clicks_max > clicks_min and previous_clicks == clicks_used:
                    choices = [n for n in range(clicks_min, clicks_max + 1) if n != previous_clicks]
                    clicks_used = random.choice(choices)
                target = self._click_point(
                    point, wait_used=wait_used, extra_clicks=clicks_used - 1
                )
                self.last_wait_by_step[step_index] = wait_used
                self.last_clicks_by_step[step_index] = clicks_used
                self.last_combo = (target, wait_used)
                wait_until = time.time() + wait_used
                step_index += 1
                last_status = (
                    f"Clicked step {step_index}/{len(play_steps)} ×{clicks_used} "
                    f"near ({target[0]}, {target[1]}), wait {wait_used:g}s "
                    f"({wait_label(step)}, {clicks_label(step)})."
                )
                self._status(last_status)
                continue

            if pending_id and pending_id > self.last_run_id:
                missing = [i + 1 for i, step in enumerate(local_steps)
                           if not click_point_for(step)]
                if missing:
                    message = "Host sent Run, pick screen clicks for steps: " + ", ".join(
                        str(i) for i in missing
                    )
                    if message != last_status:
                        last_status = message
                        self._status(message)
                else:
                    play_steps = [dict(step) for step in local_steps]
                    step_index = 0
                    wait_until = 0.0
                    with self.lock:
                        self.playing = True
                        self.last_run_id = pending_id
                        self.pending_run_id = 0
                    last_status = f"Running {len(play_steps)} steps once…"
                    self._status(last_status)
                    continue

            idle = "CONNECTED. This PC is on the Host. Wait for Host SEND."
            if idle != last_status and "Cannot reach Host" not in last_status:
                last_status = idle
                self._status(idle)
            self.closed.wait(0.25)

    def _drain_queue(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "status":
                    if self.status_var.get() != item[1]:
                        self.status_var.set(item[1])
                elif item[0] == "sequence":
                    current = self.editor.get_steps()
                    incoming = item[1]
                    if current != incoming:
                        self.editor.set_steps(incoming)
                        self._save_config()
        except queue.Empty:
            pass
        if not self.closed.is_set():
            self.root.after(400, self._drain_queue)

    def close(self):
        self.closed.set()
        if self.owns_root:
            self.root.destroy()


if __name__ == "__main__":
    GuestApp().root.mainloop()
