"""LAN host: send a click sequence to connected Skip Enutrosor guests."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import hmac
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skip_enutrosor.protocol import HTTP_PORT, UDP_PORT, make_run_packet
from skip_enutrosor.sequence import SequenceEditor, normalize_steps

BG = "#101216"
PANEL = "#1B2027"
SOFT = "#242B33"
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ACCENT = "#BBDD75"
PORT = HTTP_PORT


def _settings_path():
    base = Path(os.environ.get("APPDATA", Path.home())) / "DofusTools"
    base.mkdir(parents=True, exist_ok=True)
    return base / "skip_enutrosor_controller.json"


def _load_settings():
    path = _settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        data = {}
    token = data.get("token")
    if not (isinstance(token, str) and len(token) >= 32):
        import secrets

        token = secrets.token_urlsafe(32)
        data["token"] = token
        path.write_text(json.dumps(data), encoding="utf-8")
    data["sequence"] = normalize_steps(data.get("sequence"))
    return data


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
        settings = _load_settings()
        self.settings_path = _settings_path()
        self.token = settings["token"]
        self.lock = threading.RLock()
        self.devices = {}
        self.sequence = settings.get("sequence") or []
        self.monitor_index = settings.get("monitor_index", 0)
        self.sequence_rev = int(settings.get("sequence_rev", 1) or 1)
        self.server = None
        self.server_thread = None
        self.closed = False
        self.repeating = False
        self._repeat_job = None
        self._last_send = 0.0
        self.run_id = int(settings.get("run_id", 0) or 0)
        self._build()
        self.editor.set_steps(self.sequence)
        self._start_server()
        self.root.after(500, self._tick)
        if self.owns_root:
            self.root.title("Skip Enutrosor Host — © houssamX")
            self.root.geometry("1100x760")
            self.root.minsize(860, 600)
            self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _save_settings(self):
        self.settings_path.write_text(json.dumps({
            "token": self.token,
            "sequence": self.editor.get_steps(),
            "monitor_index": self.editor.monitor_index,
            "sequence_rev": self.sequence_rev,
            "run_id": self.run_id,
        }, indent=2), encoding="utf-8")

    def _on_sequence_change(self):
        self.sequence_rev += 1
        self._save_settings()

    def _build(self):
        self.host.configure(bg=BG)
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("SEN.Vertical.TScrollbar", background=SOFT, troughcolor="#13171C",
                        bordercolor="#13171C", lightcolor=SOFT, darkcolor=SOFT,
                        arrowcolor=MUTED, relief="flat", borderwidth=0)
        style.map("SEN.Vertical.TScrollbar", background=[("active", BORDER)])
        style.configure("SEN.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=28, bordercolor=BORDER)
        style.configure("SEN.Treeview.Heading", background=SOFT,
                        foreground=ACCENT, relief="flat")
        style.map("SEN.Treeview", background=[("selected", "#34432A")],
                  foreground=[("selected", TEXT)])

        outer = tk.Frame(self.host, bg=BG)
        outer.pack(fill="both", expand=True, padx=24, pady=12)
        if self.owns_root:
            blank_header = tk.Frame(outer, bg=BG, height=58)
            blank_header.pack(fill="x")
            blank_header.pack_propagate(False)
            tk.Label(blank_header, text="SKIP ENUTROSOR · HOST", bg=BG, fg=TEXT,
                     font=("Segoe UI", 22, "bold"), anchor="w").pack(
                         side="left", padx=4, pady=8)
            tk.Label(blank_header, text="© houssamX", bg=BG, fg=MUTED,
                     font=("Segoe UI", 10, "bold"), anchor="e").pack(
                         side="right", padx=4, pady=8)
            tk.Frame(outer, bg=ACCENT, height=4).pack(fill="x", pady=(0, 10))
        info = tk.Frame(outer, bg=PANEL, highlightthickness=1,
                        highlightbackground=BORDER)
        info.pack(fill="x", pady=(0, 9))
        tk.Label(info, text="LAN connection", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", padx=14, pady=(8, 0))
        self.network_text = tk.StringVar(value="Starting host…")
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

        workspace = tk.Frame(outer, bg=BG)
        workspace.pack(fill="both", expand=True)
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(0, weight=3, minsize=180)
        workspace.grid_rowconfigure(1, weight=2, minsize=90)
        editor_slot = tk.Frame(workspace, bg=BG)
        editor_slot.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        self.editor = SequenceEditor(
            editor_slot, self.root, on_change=self._on_sequence_change,
            monitor_index=self.monitor_index,
        )

        devices = tk.Frame(workspace, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        devices.grid(row=1, column=0, sticky="nsew")
        tk.Label(devices, text="Connected devices", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", padx=13, pady=(6, 4))
        table_frame = tk.Frame(devices, bg=PANEL)
        table_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        columns = ("device", "state", "ready", "clicks", "seen")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings",
                                  style="SEN.Treeview", selectmode="extended", height=5)
        for col, title, width in (
            ("device", "Device", 200), ("state", "Guest status", 260),
            ("ready", "Local clicks", 120), ("clicks", "Clicks", 70),
            ("seen", "Last seen", 90),
        ):
            self.table.heading(col, text=title)
            self.table.column(col, width=width,
                              anchor="w" if col in ("device", "state") else "center")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview,
                               style="SEN.Vertical.TScrollbar")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        controls = tk.Frame(outer, bg=BG)
        controls.pack(side="bottom", before=workspace, fill="x", pady=(8, 0))
        tk.Button(
            controls, text="SEND",
            command=lambda: self._send_run(selected_only=False),
            bg=ACCENT, fg="#141B12", activebackground="#D0EB98",
            activeforeground="#141B12", relief="flat", bd=0,
            font=("Segoe UI", 12, "bold"), padx=26, pady=8, cursor="hand2",
        ).pack(side="left", padx=(0, 12))
        self._button(controls, "SEND selected",
                     lambda: self._send_run(selected_only=True))
        self.repeat_button = self._button(controls, "Repeat all", self._toggle_repeat)
        self.status = tk.StringVar(value="Add steps, then wait for guests.")
        tk.Label(outer, textvariable=self.status, bg=BG, fg=MUTED,
                 font=("Segoe UI", 9), anchor="w").pack(side="bottom", before=controls, fill="x", pady=(6, 0))

    @staticmethod
    def _button(parent, text, command):
        button = tk.Button(parent, text=text, command=command, bg=SOFT, fg=TEXT,
                           activebackground=ACCENT, activeforeground="#141B12",
                           relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
                           padx=12, pady=8, cursor="hand2")
        button.pack(side="left", padx=(0, 8))
        return button

    @staticmethod
    def _gold_button(parent, text, command):
        tk.Button(parent, text=text, command=command, bg=ACCENT, fg="#141B12",
                  activebackground="#D0EB98", activeforeground="#141B12",
                  relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
                  padx=14, pady=8, cursor="hand2").pack(side="left", padx=(0, 8))

    def _copy_token(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.token)
        self.status.set("Device token copied. Paste it in each guest.")

    def _sequence_payload(self):
        steps = self.editor.get_steps()
        if not steps:
            raise ValueError("Add at least one step (X Y, wait, then Add step or Pick).")
        return [{
            "x": step["x"], "y": step["y"],
            "wait": step.get("wait_max", step.get("wait", 1)),
            "wait_min": step.get("wait_min", step.get("wait", 1)),
            "wait_max": step.get("wait_max", step.get("wait", 1)),
            "clicks_min": step.get("clicks_min", 1),
            "clicks_max": step.get("clicks_max", 1),
        } for step in steps]

    def _repeat_delay(self):
        steps = self.editor.get_steps()
        total = sum(float(step.get("wait_max", step.get("wait", 1))) for step in steps) + max(len(steps), 1) * 0.8
        return max(1.0, total)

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
                    if not 1 <= length <= 65536:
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
                            "command_id": 0, "clicks": 0,
                        })
                        device.update({
                            "name": str(item.get("name", "Device"))[:80],
                            "state": str(item.get("state", "Connected"))[:120],
                            "ready": int(item.get("ready", 0)),
                            "needed": int(item.get("needed", 0)),
                            "clicks": int(item.get("clicks", device.get("clicks", 0))),
                            "ip": self.client_address[0],
                            "udp_port": int(item.get("udp_port", UDP_PORT)),
                            "last_seen": time.time(),
                        })
                        command_id = int(device.get("command_id", 0))
                    guest_rev = int(item.get("sequence_rev", 0) or 0)
                    try:
                        sequence = registry._sequence_payload()
                    except ValueError:
                        sequence = []
                    payload = {
                        "command_id": command_id,
                        "sequence_rev": registry.sequence_rev,
                    }
                    if sequence and guest_rev != registry.sequence_rev:
                        payload["sequence"] = sequence
                    self._reply(payload)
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
                f"Host online at {self.server_ip}:{PORT}  •  Allow Python through Windows Firewall on Private networks."
            )
            self.status.set("Copy the token. On each Guest: fill IP + token, add steps, press CONNECT. Then press SEND here.")
        except OSError as error:
            self.network_text.set(f"Could not start host on port {PORT}: {error}")

    def _online_ids(self, selected_only):
        chosen = self.table.selection() if selected_only else None
        now = time.time()
        ids = []
        with self.lock:
            for device_id, device in self.devices.items():
                if now - device.get("last_seen", 0) >= 8:
                    continue
                if selected_only and device_id not in chosen:
                    continue
                ids.append(device_id)
        return ids

    def _send_run(self, selected_only=False):
        now = time.time()
        if now - self._last_send < 0.8:
            self.status.set("Wait — last command already sent. One run per press.")
            return
        try:
            steps = self._sequence_payload()
        except ValueError:
            steps = []
        targets = self._online_ids(selected_only)
        if not targets:
            self.status.set("No Guest is connected. On each PC open Guest, fill IP + token, press CONNECT.")
            return
        with self.lock:
            ready_guests = [
                device_id for device_id in targets
                if int((self.devices.get(device_id) or {}).get("ready", 0)) > 0
            ]
        if not steps and not ready_guests:
            self.status.set("Guests have no click steps. On Guest: Pick points, then CONNECT. SEND runs that chain.")
            return
        with self.lock:
            self.run_id += 1
            command_id = self.run_id
            for device_id in targets:
                self.devices[device_id]["command_id"] = command_id
        self._last_send = now
        self._udp_blast(targets, command_id, steps, broadcast=not selected_only)
        self.status.set(
            f"SEND to {len(targets)} guest(s). Each plays its saved chain once."
        )

    def _udp_blast(self, target_ids, command_id, steps, broadcast=True):
        packet = make_run_packet(self.token, command_id, steps)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(0.4)
            with self.lock:
                endpoints = []
                for device_id in target_ids:
                    device = self.devices.get(device_id) or {}
                    ip = device.get("ip")
                    port = int(device.get("udp_port") or UDP_PORT)
                    if ip:
                        endpoints.append((ip, port))
            for endpoint in endpoints:
                try:
                    sock.sendto(packet, endpoint)
                except OSError:
                    pass
            if broadcast:
                try:
                    sock.sendto(packet, ("255.255.255.255", UDP_PORT))
                except OSError:
                    pass
        finally:
            sock.close()

    def _toggle_repeat(self):
        if self.repeating:
            self._stop_repeat()
            self.status.set("Repeat stopped.")
            return
        try:
            self._sequence_payload()
        except ValueError as error:
            self.status.set(str(error))
            return
        self.repeating = True
        self.repeat_button.configure(text="Stop repeat", bg=ACCENT, fg="#141B12")
        self._send_run(selected_only=False)
        self._schedule_repeat(self._repeat_delay())

    def _schedule_repeat(self, delay):
        if self._repeat_job is not None:
            self.root.after_cancel(self._repeat_job)
        self._repeat_job = self.root.after(max(1000, int(delay * 1000)), self._repeat_tick)

    def _repeat_tick(self):
        self._repeat_job = None
        if self.closed or not self.repeating:
            return
        self._send_run(selected_only=False)
        self._schedule_repeat(self._repeat_delay())

    def _stop_repeat(self):
        self.repeating = False
        if self._repeat_job is not None:
            self.root.after_cancel(self._repeat_job)
            self._repeat_job = None
        self.repeat_button.configure(text="Repeat all", bg=SOFT, fg=TEXT)

    def _tick(self):
        if self.closed:
            return
        with self.lock:
            snapshot = {key: dict(value) for key, value in self.devices.items()}
        existing = set(self.table.get_children())
        for device_id, item in snapshot.items():
            age = max(0, int(time.time() - item.get("last_seen", 0)))
            online = age < 8
            state = item.get("state", "Connected") if online else "Offline"
            needed = item.get("needed", 0)
            ready = item.get("ready", 0)
            ready_text = f"{ready}/{needed}" if needed else str(ready)
            values = (item.get("name", device_id), state, ready_text,
                      item.get("clicks", 0), f"{age}s ago" if online else "—")
            if device_id in existing:
                self.table.item(device_id, values=values)
                existing.remove(device_id)
            else:
                self.table.insert("", "end", iid=device_id, values=values)
        for old in existing:
            self.table.delete(old)
        self.root.after(800, self._tick)

    def shutdown(self):
        self.closed = True
        self._stop_repeat()
        try:
            self._save_settings()
        except OSError:
            pass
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
