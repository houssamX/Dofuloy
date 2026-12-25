"""LAN control panel for the Dofus cycle."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk

from . import ui
from .guest import GuestApp
from .protocol import HTTP_PORT, open_envelope, sign_envelope


class CycleServer(ThreadingHTTPServer):
    def __init__(self, address, token):
        self.token = token
        self.devices = {}
        self.lock = threading.Lock()
        self.command = 0
        super().__init__(address, Heartbeat)

    def _online(self):
        now = time.monotonic()
        self.devices = {key: row for key, row in self.devices.items() if now - row["seen"] < 5}
        return self.devices.values()

    def online(self):
        with self.lock:
            return [row.copy() for row in self._online()]

    def report(self, message):
        device = message["device"]
        nonce = message["nonce"]
        if not all(isinstance(value, str) and len(value) == 32 for value in (device, nonce)):
            raise ValueError("Invalid device or nonce")
        if abs(time.time() - int(message["timestamp"])) > 30:
            raise ValueError("Expired heartbeat")
        with self.lock:
            self._online()
            row = self.devices.setdefault(device, {"command": self.command})
            row.update(
                seen=time.monotonic(), ready=message.get("ready") is True,
                name=str(message.get("name", ""))[:80], status=str(message.get("status", ""))[:120],
            )
            return {"nonce": nonce, "command": row["command"]}

    def start_ready(self):
        with self.lock:
            guests = [row for row in self._online() if row["ready"]]
            self.command += 1
            for row in guests:
                row.update(command=self.command, ready=False, status="Start sent")
            return len(guests)


class Heartbeat(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(2)
        super().setup()

    def log_message(self, *_args):
        pass

    def do_POST(self):
        if self.path != "/cycle":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("Invalid heartbeat size")
            report = open_envelope(self.server.token, self.rfile.read(size))
            if not isinstance(report, dict):
                raise ValueError("Invalid heartbeat")
            body = sign_envelope(self.server.token, self.server.report(report))
        except (KeyError, ValueError, TypeError, AttributeError, OSError):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


class ControllerApp:
    def __init__(self, root, host, embedded=True):
        self.root = root
        self.server = self.timer = None
        outer = ui.page(host)
        local = ui.card(outer, "Local cycle")
        self.local_cycle = GuestApp(root, local, local_only=True)
        panel = ui.card(outer, "Guest connections", expand=True)
        ip = lan_ip()
        token = secrets.token_urlsafe(32)
        self.token = tk.StringVar(master=root, value=token)
        self.status = tk.StringVar(master=root, value="Connect and arm the game window on each Guest.")
        ui.label(panel, text=f"Host IP  {ip}  •  Port {HTTP_PORT}").pack(anchor="w")
        line = tk.Frame(panel, bg=ui.PANEL)
        line.pack(fill="x", pady=(6, 10))
        ui.label(line, text="Pairing token").pack(side="left", padx=(0, 10))
        ttk.Entry(line, textvariable=self.token, state="readonly", width=48,
                  style="Skip.TEntry", font=("Consolas", 10)).pack(side="left")
        ttk.Button(line, text="Copy", command=self._copy, style="Skip.TButton").pack(side="left", padx=8)
        self.start = ttk.Button(panel, text="Start cycle on ready guests", command=self._start,
                                style="Start.Skip.TButton")
        ui.label(panel, textvariable=self.status, wraplength=600).pack(side="bottom", anchor="w", pady=(6, 0))
        self.start.pack(side="bottom", anchor="w")
        self.table = ttk.Treeview(panel, columns=("guest", "status"), show="headings",
                                  style="Skip.Treeview", height=5)
        self.table.heading("guest", text="Guest", anchor="w")
        self.table.heading("status", text="Status", anchor="w")
        self.table.column("guest", width=210, stretch=False)
        self.table.pack(fill="both", expand=True, pady=(0, 10))
        try:
            self.server = CycleServer((ip, HTTP_PORT), token)
        except OSError as error:
            self.start.state(["disabled"])
            self.status.set(f"Could not start Host: {error}")
        else:
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self._refresh()

    def _copy(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.token.get())

    def _start(self):
        count = self.server.start_ready()
        self.status.set(f"Start sent to {count} guest(s)." if count else "No ready guests.")

    def _refresh(self):
        rows = self.server.online()
        self.table.delete(*self.table.get_children())
        for row in rows:
            self.table.insert("", "end", values=(row["name"], row["status"]))
        self.start.state(["!disabled"] if any(row["ready"] for row in rows) else ["disabled"])
        self.timer = self.root.after(500, self._refresh)

    def shutdown(self):
        self.local_cycle.close()
        if self.timer is not None:
            self.root.after_cancel(self.timer)
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
