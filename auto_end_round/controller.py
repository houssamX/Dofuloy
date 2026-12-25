"""LAN controller for Auto End Round device agents."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import hmac
import json
import os
from pathlib import Path
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk

BG = "#101216"
PANEL = "#1B2027"
SOFT = "#242B33"
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ACCENT = "#BBDD75"
PORT = 8765


def _settings_path():
    base = Path(os.environ.get("APPDATA", Path.home())) / "DofusTools"
    base.mkdir(parents=True, exist_ok=True)
    return base / "auto_end_round_controller.json"


def _load_token():
    path = _settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        token = data.get("token")
        if isinstance(token, str) and len(token) >= 32:
            return token
    except (OSError, ValueError, TypeError):
        pass
    import secrets

    token = secrets.token_urlsafe(32)
    path.write_text(json.dumps({"token": token}), encoding="utf-8")
    return token


def _lan_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 9))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class ControllerApp:
    def __init__(self, root=None, host=None, embedded=None):
        self.owns_root = root is None
        self.root = root or tk.Tk()
        self.host = host or self.root
        self.embedded = (not self.owns_root) if embedded is None else embedded
        self.token = _load_token()
        self.lock = threading.RLock()
        self.devices = {}
        self.server = None
        self.server_thread = None
        self.closed = False
        self._build()
        self._start_server()
        self.root.after(500, self._tick)
        if self.owns_root:
            self.root.title("Auto End Round Controller — © houssamX")
            self.root.geometry("1000x680")
            self.root.minsize(760, 520)
            self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self):
        self.host.configure(bg=BG)
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("AER.Vertical.TScrollbar", background=SOFT, troughcolor="#13171C",
                        bordercolor="#13171C", lightcolor=SOFT, darkcolor=SOFT,
                        arrowcolor=MUTED, relief="flat", borderwidth=0)
        style.map("AER.Vertical.TScrollbar", background=[("active", BORDER)])
        style.configure("AER.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=30, bordercolor=BORDER)
        style.configure("AER.Treeview.Heading", background=SOFT,
                        foreground=ACCENT, relief="flat")
        style.map("AER.Treeview", background=[("selected", "#34432A")],
                  foreground=[("selected", TEXT)])

        outer = tk.Frame(self.host, bg=BG)
        outer.pack(fill="both", expand=True, padx=26, pady=22)
        if self.owns_root:
            blank_header = tk.Frame(outer, bg=BG, height=68)
            blank_header.pack(fill="x")
            blank_header.pack_propagate(False)
            tk.Label(blank_header, text="AUTO END ROUND · HOST", bg=BG, fg=TEXT,
                     font=("Segoe UI", 24, "bold"), anchor="w").pack(
                         side="left", padx=4, pady=12)
            tk.Label(blank_header, text="© houssamX", bg=BG, fg=MUTED,
                     font=("Segoe UI", 10, "bold"), anchor="e").pack(
                         side="right", padx=4, pady=12)
            tk.Frame(outer, bg=ACCENT, height=4).pack(fill="x", pady=(0, 10))
        tk.Label(outer, text="Connect each device agent, then start or stop selected PCs",
                 bg=BG, fg=MUTED, font=("Segoe UI", 10), anchor="w").pack(
                     fill="x", pady=(0, 8))

        info = tk.Frame(outer, bg=PANEL, highlightthickness=1,
                        highlightbackground=BORDER)
        info.pack(fill="x", pady=(0, 12))
        tk.Label(info, text="LAN connection", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", padx=14, pady=(8, 0))
        self.network_text = tk.StringVar(value="Starting controller…")
        tk.Label(info, textvariable=self.network_text, bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 10), anchor="w").pack(
                     fill="x", padx=14, pady=(10, 4))
        token_row = tk.Frame(info, bg=PANEL)
        token_row.pack(fill="x", padx=14, pady=(2, 10))
        tk.Label(token_row, text="Device token", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))
        token_entry = tk.Entry(token_row, bg=SOFT, fg=TEXT, insertbackground=TEXT,
                               relief="flat", readonlybackground=SOFT,
                               font=("Consolas", 9), state="readonly")
        token_entry.pack(side="left", fill="x", expand=True, ipady=5)
        token_entry.configure(state="normal")
        token_entry.insert(0, self.token)
        token_entry.configure(state="readonly")
        tk.Button(token_row, text="Copy token", command=self._copy_token,
                  bg=ACCENT, fg="#141B12", activebackground="#D0EB98",
                  relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                  padx=12, pady=4, cursor="hand2").pack(side="left", padx=(8, 0))

        devices = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        devices.pack(fill="both", expand=True, pady=(8, 0))
        tk.Label(devices, text="Connected devices", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", padx=13, pady=(8, 5))
        table_frame = tk.Frame(devices, bg=PANEL)
        table_frame.pack(fill="both", expand=True, padx=12)
        columns = ("device", "state", "target", "green", "clicks", "seen")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings",
                                  style="AER.Treeview", selectmode="extended")
        for col, title, width in (
            ("device", "Device", 190), ("state", "Agent status", 205),
            ("target", "Detection", 100), ("green", "Trigger", 105),
            ("clicks", "F1 presses", 90), ("seen", "Last seen", 100),
        ):
            self.table.heading(col, text=title)
            self.table.column(col, width=width, anchor="w" if col in ("device", "state") else "center")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview,
                               style="AER.Vertical.TScrollbar")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        controls = tk.Frame(outer, bg=BG)
        controls.pack(side="bottom", before=devices, fill="x", pady=(10, 0))
        self._button(controls, "Start selected", lambda: self._set_selected(True))
        self._button(controls, "Stop selected", lambda: self._set_selected(False))
        self._button(controls, "Start all online", lambda: self._set_all(True))
        self._button(controls, "Stop all", lambda: self._set_all(False))
        self.status = tk.StringVar(value="Waiting for devices to connect.")
        tk.Label(outer, textvariable=self.status, bg=BG, fg=MUTED,
                 font=("Segoe UI", 9), anchor="w").pack(side="bottom", before=controls, fill="x", pady=(7, 0))

    @staticmethod
    def _button(parent, text, command):
        tk.Button(parent, text=text, command=command, bg=SOFT, fg=TEXT,
                  activebackground=ACCENT, activeforeground="#141B12",
                  relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
                  padx=12, pady=8, cursor="hand2").pack(side="left", padx=(0, 8))

    def _copy_token(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.token)
        self.status.set("Device token copied. Enter it in each device agent.")

    def _start_server(self):
        registry = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def _reply(self, data, status=200):
                raw_data = json.dumps(data, separators=(",", ":")).encode("utf-8")
                signature = hmac.new(registry.token.encode(), raw_data,
                                     hashlib.sha256).hexdigest()
                body = json.dumps({"data": data, "signature": signature},
                                  separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if self.path != "/heartbeat":
                    self._reply({"error": "not found"}, 404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= length <= 16384:
                        raise ValueError("Invalid request size")
                    body = self.rfile.read(length)
                    timestamp = self.headers.get("X-Timestamp", "")
                    if abs(int(timestamp) - int(time.time())) > 30:
                        raise ValueError("Expired request")
                    expected = hmac.new(
                        registry.token.encode(), timestamp.encode() + b"\n" + body,
                        hashlib.sha256,
                    ).hexdigest()
                    supplied = self.headers.get("X-Signature", "")
                    if not hmac.compare_digest(expected, supplied):
                        self._reply({"error": "unauthorized"}, 401)
                        return
                    item = json.loads(body.decode("utf-8"))
                    if not isinstance(item, dict):
                        raise ValueError("Invalid device report")
                    device_id = str(item.get("device_id", ""))[:100]
                    if not device_id:
                        raise ValueError("Missing device id")
                    with registry.lock:
                        device = registry.devices.setdefault(device_id, {
                            "running": False, "clicks": 0,
                        })
                        if item.get("local_stop"):
                            device["running"] = False
                        device.update({
                            "name": str(item.get("name", "Device"))[:80],
                            "state": str(item.get("state", "Connected"))[:100],
                            "green": bool(item.get("green")),
                            "area_set": bool(item.get("area_set")),
                            "clicks": int(item.get("clicks", device.get("clicks", 0))),
                            "last_seen": time.time(),
                        })
                        running = bool(device["running"])
                    self._reply({"running": running})
                except (ValueError, TypeError, json.JSONDecodeError, OSError):
                    self._reply({"error": "invalid request"}, 400)

        try:
            self.server_ip = _lan_ip()
            self.server = ThreadingHTTPServer((self.server_ip, PORT), Handler)
            self.server.daemon_threads = True
            self.server_thread = threading.Thread(target=self.server.serve_forever,
                                                  daemon=True)
            self.server_thread.start()
            self.network_text.set(
                f"Controller online at {self.server_ip}:{PORT}  •  Allow Python through Windows Firewall on Private networks."
            )
            self.status.set("Copy the token to each device agent. Agents appear here when connected.")
        except OSError as error:
            self.network_text.set(f"Could not start controller on port {PORT}: {error}")

    def _set_selected(self, running):
        selected = self.table.selection()
        if not selected:
            self.status.set("Select one or more online devices first.")
            return
        changed = 0
        with self.lock:
            for device_id in selected:
                device = self.devices.get(device_id)
                if device and time.time() - device.get("last_seen", 0) < 5:
                    device["running"] = running
                    changed += 1
        self.status.set(f"{'Started' if running else 'Stopped'} {changed} selected device(s).")

    def _set_all(self, running):
        changed = 0
        with self.lock:
            for device in self.devices.values():
                if time.time() - device.get("last_seen", 0) < 5:
                    device["running"] = running
                    changed += 1
        self.status.set(f"{'Started' if running else 'Stopped'} {changed} online device(s).")

    def _tick(self):
        if self.closed:
            return
        with self.lock:
            snapshot = {key: dict(value) for key, value in self.devices.items()}
        existing = set(self.table.get_children())
        for device_id, item in snapshot.items():
            age = max(0, int(time.time() - item.get("last_seen", 0)))
            online = age < 5
            state = item.get("state", "Connected") if online else "Offline"
            if online and item.get("running"):
                state = item.get("state", "Monitoring")
            elif online:
                state = "Connected · stopped"
            values = (item.get("name", device_id), state,
                      "Marked" if item.get("area_set") else "Auto",
                      "READY" if item.get("green") else "WAIT",
                      item.get("clicks", 0), f"{age}s ago" if online else "—")
            if device_id in existing:
                self.table.item(device_id, values=values)
                existing.remove(device_id)
            else:
                self.table.insert("", "end", iid=device_id, values=values)
        for old in existing:
            self.table.delete(old)
        self.root.after(500, self._tick)

    def shutdown(self):
        self.closed = True
        if self.server:
            try:
                self.server.shutdown()
                self.server.server_close()
            except OSError:
                pass
            self.server = None

    def close(self):
        self.shutdown()
        if self.owns_root:
            self.root.destroy()


if __name__ == "__main__":
    app = ControllerApp()
    app.root.mainloop()
