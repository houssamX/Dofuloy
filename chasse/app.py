"""Treasure hunt: passive TCP observation + foreground keyboard/mouse actions."""

import json, queue, threading, time, traceback, logging, random
import os
import sys
from pathlib import Path
import tkinter as tk
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from network_capture import capture_interfaces

if __package__:
    from .interface import build_ui, calibrate_from_ui, refresh_ui
    from .chat_input import paste_text
    from .settings import ACTION_DELAY_MIN, ACTION_DELAY_MAX
    from .screen import capture_region, require_visible
    from .button_vision import validate_hits
    from .interaction import detect_flags, chat_target, curved_path, saved_points
    from .core import (
        LEGACY,
        PROTOCOLS,
        OFFSETS,
        phorreur_clue,
        map_has_phorreur,
        TCPStream,
        fields,
        one,
        hunt_current as hunt,
        destination,
        position,
        Invalid,
    )
else:
    from interface import build_ui, calibrate_from_ui, refresh_ui
    from chat_input import paste_text
    from settings import ACTION_DELAY_MIN, ACTION_DELAY_MAX
    from screen import capture_region, require_visible
    from button_vision import validate_hits
    from interaction import detect_flags, chat_target, curved_path, saved_points
    from core import (
        LEGACY,
        PROTOCOLS,
        OFFSETS,
        phorreur_clue,
        map_has_phorreur,
        TCPStream,
        fields,
        one,
        hunt_current as hunt,
        destination,
        position,
        Invalid,
    )
import requests, psutil, pyautogui as pg, keyboard, win32gui, win32process
import pytesseract
from scapy.config import conf
from scapy.layers.inet import IP, TCP
from scapy.layers.inet6 import IPv6
from scapy.packet import Raw
from scapy.sendrecv import AsyncSniffer

API = "https://api.dofusdb.fr"
API_HEADERS = {
    "Accept": "application/json",
    "Origin": "https://dofusdb.fr",
    "Referer": "https://dofusdb.fr/",
}
_data_dir = os.environ.get("DOFULOY_DATA_DIR")
ROOT = Path(_data_dir) / "chasse" if _data_dir else Path(__file__).resolve().parent
LOGS = ROOT / "logs"
pg.FAILSAFE = True
pg.PAUSE = 0.10


def _setup_logging():
    logs = ROOT / "logs" / time.strftime("%Y%m%d_%H%M%S")
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=logs / "run.log",
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        encoding="utf8",
    )
    return logs


class App:
    def __init__(self, root=None, host=None, embedded=None):
        global LOGS
        LOGS = _setup_logging()
        if root is None:
            self.root = tk.Tk()
            self.host = host if host is not None else self.root
            self.embedded = False if embedded is None else embedded
        else:
            self.root = root
            self.host = host if host is not None else root
            self.embedded = True if embedded is None else embedded
        self.q = queue.Queue()
        self.lock = threading.RLock()
        self.map_positions = {}
        self.auto_start = None
        self.stop = threading.Event()
        self.stop.set()
        self.worker = None
        self.manual_waiting = False
        self.manual_target = None
        self.manual_flow = None
        self.active_flow = None
        self.sniffer = None
        self.hwnd = None
        self.rect = None
        self.points = {}
        self.streams = {}
        self.states = {}
        self.seen_aliases = set()
        self.ports = set()
        self.port_time = 0
        self.fatal = None
        self.flow = tk.StringVar(master=self.root)
        self.x = tk.StringVar(master=self.root, value="")
        self.y = tk.StringVar(master=self.root, value="")
        self.x.trace_add("write", self._start_edited)
        self.y.trace_add("write", self._start_edited)
        self.total = tk.StringVar(master=self.root, value="4")
        self.tesseract = tk.StringVar(
            master=self.root,
            value=r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        )
        self.status = tk.StringVar(master=self.root,
            value="1. Start capture → 2. Activate chasse → 3. Calibrate → 4. Go to start position."
        )
        self.relayout = lambda: None
        build_ui(self)
        self._hotkeys = []
        self._tick_started = False
        self.keys_bound = False
        if not self.embedded:
            self.root.title("Chasse — © houssamX")
            self.root.protocol("WM_DELETE_WINDOW", self.close)
            self.bind_keys()
            self.root.after(100, self.tick)
            self._tick_started = True

    def bind_keys(self):
        if self.keys_bound:
            return
        for key, tag in [
            ("f8", "window"),
            ("f9", "chat_tl"),
            ("f10", "chat_br"),
            ("f12", "validate"),
        ]:
            keyboard.add_hotkey(
                key, lambda t=tag: self.q.put(("cal", t)), suppress=True
            )
            self._hotkeys.append(key)
        keyboard.add_hotkey("ctrl+alt+s", self.halt)
        self._hotkeys.append("ctrl+alt+s")
        self.keys_bound = True

    def unbind_keys(self):
        if not self.keys_bound:
            return
        for key in self._hotkeys:
            try:
                keyboard.remove_hotkey(key)
            except Exception:
                pass
        self._hotkeys.clear()
        self.keys_bound = False

    def start_loop(self):
        if not self._tick_started:
            self.root.after(100, self.tick)
            self._tick_started = True

    def log(self, msg):
        logging.info(msg)
        self.q.put(("log", str(msg)))

    def halt(self):
        self.stop.set()
        self.log(
            "STOP requested — no further planned clicks. An in-game travel already sent may continue."
        )

    def resume_manual(self):
        try:
            with self.lock:
                if not self.manual_waiting or self.stop.is_set():
                    raise Invalid("No manual clue waiting")
                x, y = int(self.phorror_x.get()), int(self.phorror_y.get())
                st = self.snapshot(self.manual_flow)
                mid = st.get("map")
                if not mid or st.get("entered") != mid:
                    raise Invalid("Wait for confirmed arrival on the special clue map")
                self.manual_target = (mid, x, y)
            self.resume_button.configure(state="disabled")
            self.log(f"Manual clue coordinates submitted: [{x},{y}], map={mid}")
        except Exception as e:
            self.log(str(e))

    def await_manual_clue(self, flow, expected):
        with self.lock:
            self.manual_target = None
            self.manual_flow = flow
            self.manual_waiting = True
        self.log("Unknown special clue. Stand on its map, enter X/Y and click Continue. Do not place the flag yourself.")
        try:
            while True:
                self.check()
                state = self.snapshot(flow)
                if state["hunt"].signature() != expected:
                    raise Invalid("Hunt changed during manual search. Restart GO with last flag coordinates.")
                with self.lock:
                    target = self.manual_target
                if target is not None:
                    mid, xx, yy = target
                    if state.get("map") != mid or state.get("entered") != mid:
                        raise Invalid("Moved after submitting clue coordinates")
                    return target
                self.stop.wait(0.1)
        finally:
            with self.lock:
                self.manual_waiting = False
                self.manual_target = None

    def active(self):
        return self.worker is not None and self.worker.is_alive()

    def select_game_window(self, hwnd, automatic=False):
        title = win32gui.GetWindowText(hwnd)
        if "Release" not in title:
            raise Invalid("Selected window is not a Dofus game window.")
        new_rect = win32gui.GetWindowRect(hwnd)
        with self.lock:
            changed = hwnd != self.hwnd
            self.hwnd = hwnd
            self.rect = new_rect
            self.port_time = 0
            if changed:
                self.streams.clear()
                self.states.clear()
                self.ports.clear()
                self.fatal = None
                self.port_time = 0
                self.flow.set("")
            self.points = {}
            restored = saved_points(
                ROOT / "calibration.json",
                [new_rect[2] - new_rect[0], new_rect[3] - new_rect[1]],
            )
            if restored:
                self.points, dropped = restored
                self.log(
                    "Saved calibration restored for this window size; check panel position or recalibrate."
                )
                if dropped:
                    self.log(
                        "Saved chat zone was invalid and was discarded: press F9, then F10."
                    )
        prefix = "WINDOW automatically selected" if automatic else "WINDOW"
        self.log(f"{prefix}: {title}; rect={self.rect}")
    def find_single_game_window(self):
        if self.active():
            self.log("Stop AUTO before selecting a game window.")
            return False
        windows = []

        def candidate(hwnd, _):
            title = win32gui.GetWindowText(hwnd)
            if (
                win32gui.IsWindowVisible(hwnd)
                and "Release" in title
                and ("Dofus" in title or " - " in title)
            ):
                windows.append(hwnd)

        win32gui.EnumWindows(candidate, None)
        if len(windows) != 1:
            raise Invalid(
                "Multiple/no game windows: hover the right Dofus window and press F8."
            )
        self.select_game_window(windows[0], automatic=True)
        return True

    def reset_calibration(self):
        if self.active():
            raise Invalid("Stop the active action before resetting calibration.")
        size = (
            [self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]]
            if self.rect else []
        )
        (ROOT / "calibration.json").write_text(
            json.dumps({"window_size": size, "points": {}}, indent=2),
            encoding="utf-8",
        )
        self.points = {}
        self.log("Calibration reset. Set F9, F10, and F12 again.")

    def calibrate(self, tag):
        if self.active():
            self.log("Stop AUTO before calibrating. Capture can remain ON.")
            return
        x, y = pg.position()
        if tag == "window":
            hwnd = win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), 2)
            self.select_game_window(hwnd)
            return
        if not self.hwnd:
            raise Invalid("F8 first")
        left, top, right, bottom = self.rect
        if not left <= x < right or not top <= y < bottom:
            raise Invalid("Point outside selected window")
        points = dict(self.points)
        points[tag] = (x - left, y - top)
        retired = False
        if tag in ("chat_tl", "chat_br") and {"chat_tl", "chat_br"} <= set(points):
            try:
                chat_target(points)
            except ValueError:
                if tag == "chat_br":
                    raise  # A rejected corner is never saved; earlier points stay.
                # A new F9 mark starts a new zone; the old F10 mark is too close to it.
                del points["chat_br"]
                retired = True
        (ROOT / "calibration.json").write_text(
            json.dumps(
                {"window_size": [right - left, bottom - top], "points": points},
                indent=2,
            )
        )
        self.points = points
        self.log(f"Calibrated {tag}: {points[tag]}")
        if retired:
            self.log(
                "The earlier F10 mark is too close to this F9 mark and was cleared: "
                "now press F10 at the other end of the chat input."
            )

    def refresh_ports(self, force=False):
        if not force and time.monotonic() - self.port_time < 1:
            return
        pid = win32process.GetWindowThreadProcessId(self.hwnd)[1]
        pids = {pid} | {p.pid for p in psutil.Process(pid).children(recursive=True)}
        game_connections = [
            c for c in psutil.net_connections(kind="tcp")
            if c.pid in pids and c.raddr and c.raddr.port == 5555
        ]
        ports = {c.laddr.port for c in game_connections}
        with self.lock:
            vanished = self.ports - ports
            for flow in list(self.states):
                if int(flow.rsplit(":", 1)[1]) in vanished:
                    self.states.pop(flow, None)
                    for key in list(self.streams):
                        if key[0] == flow:
                            self.streams.pop(key, None)
                    if self.active():
                        self.fatal = "Selected process connection closed"
                        self.stop.set()
            self.ports = ports
            self.port_time = time.monotonic()
        return {c.laddr.ip for c in game_connections}

    def toggle_capture(self):
        if self.active():
            self.log("Stop the active action before stopping capture.")
            return
        if self.sniffer and self.sniffer.running:
            try:
                self.sniffer.stop(join=False)
            except Exception as e:
                self.log(f"Could not stop capture: {e}")
                return
            self.sniffer = None
            with self.lock:
                self.streams.clear()
                self.states.clear()
                self.ports.clear()
                self.fatal = None
                self.port_time = 0
            self.flow.set("")
            self.capture_button.configure(text="▰   Start capture")
            self.log("Capture OFF.")
            return
        self.capture()

    def capture(self):
        try:
            if self.sniffer and self.sniffer.running:
                self.capture_button.configure(text="■   Stop capture")
                return
            if self.sniffer:
                self.sniffer = None
                with self.lock:
                    self.streams.clear()
                    self.states.clear()
                    self.fatal = None
            if not self.hwnd:
                windows = []

                def candidate(hwnd, _):
                    title = win32gui.GetWindowText(hwnd)
                    if (
                        win32gui.IsWindowVisible(hwnd)
                        and "Release" in title
                        and ("Dofus" in title or " - " in title)
                    ):
                        windows.append(hwnd)

                win32gui.EnumWindows(candidate, None)
                if len(windows) != 1:
                    raise Invalid(
                        "Multiple/no game windows: point mouse at your character window and press F8, then Start capture."
                    )
                self.hwnd = windows[0]
                self.rect = win32gui.GetWindowRect(self.hwnd)
                self.log(
                    f"WINDOW automatically selected: {win32gui.GetWindowText(self.hwnd)}; rect={self.rect}"
                )
                if not self.points:
                    left, top, right, bottom = self.rect
                    restored = saved_points(
                        ROOT / "calibration.json", [right - left, bottom - top]
                    )
                    if restored:
                        self.points, dropped = restored
                        self.log(
                            "Saved calibration restored for this window size. If the game layout "
                            "changed, press F9/F10/F12 again."
                        )
                        if dropped:
                            self.log(
                                "Saved chat zone was invalid and was discarded: press F9, then F10."
                            )
            addresses = self.refresh_ports(force=True)
            interfaces, notice = capture_interfaces(addresses, conf.ifaces.values())
            self.sniffer = AsyncSniffer(
                iface=interfaces, filter="tcp port 5555", prn=self.packet, store=False
            )
            self.sniffer.start()
            self.log(notice)
            self.capture_button.configure(text="■   Stop capture")
            self.log(
                "Capture ON. Activate your chasse now, then calibrate Chat corners F9/F10 and VALIDER F12. If already active and no hunt arrives, reconnect while capture stays ON."
            )
        except Exception as e:
            self.sniffer = None
            self.capture_button.configure(text="▰   Start capture")
            self.log(str(e))

    def packet(self, p):
        try:
            if TCP not in p or (IP not in p and IPv6 not in p):
                return
            tcp = p[TCP]
            self.refresh_ports(force=bool(tcp.flags & 2))
            incoming = tcp.sport == 5555
            port = tcp.dport if incoming else tcp.sport
            if port not in self.ports:
                return
            net = p[IP] if IP in p else p[IPv6]
            server = net.src if incoming else net.dst
            flow = f"{server} / local:{port}"
            key = (flow, incoming)
            if tcp.flags & (2 | 1 | 4):
                with self.lock:
                    self.streams.pop((flow, True), None)
                    self.streams.pop((flow, False), None)
                    self.states.pop(flow, None)
                if self.active():
                    self.fatal = "TCP connection changed during AUTO"
                    self.stop.set()
                if tcp.flags & (1 | 4):
                    return
            if Raw not in p:
                return
            payload = bytes(p[Raw].load)
            with self.lock:
                decoder = self.streams.setdefault(key, TCPStream())
                messages = decoder.feed(int(tcp.seq), payload)
                # A valid game envelope identifies the connection even when an
                # update changes the message names understood by Chasse.
                if messages and flow not in self.states:
                    self.states[flow] = dict(
                        hunt=None,
                        revision=0,
                        map=None,
                        map_at=0,
                        entered=None,
                        entered_at=0,
                        error=None,
                        at=0,
                    )
                for alias, body in messages:
                    # File-only diagnostic: shows whether a game update renamed a message.
                    if (key, alias) not in self.seen_aliases:
                        self.seen_aliases.add((key, alias))
                        logging.info(
                            "ALIAS first seen %s %s %s len=%d",
                            flow,
                            "IN" if incoming else "OUT",
                            alias,
                            len(body),
                        )
                    protocol = PROTOCOLS.get(alias)
                    if not incoming or protocol is None:
                        continue
                    st = self.states[flow]
                    if st.get("protocol", protocol) != protocol:
                        continue  # Never combine two builds on a single TCP flow.
                    if alias == protocol.hunt:
                        try:
                            st["hunt"] = hunt(body, protocol)
                        except Exception as e:
                            st["error"] = str(e) or "Truncated hunt message"
                            self.log(f"DECODE STOP {st['error']}")
                            continue
                        st["protocol"] = protocol
                        st["revision"] += 1
                        st["at"] = time.monotonic()
                        st["error"] = None
                        h = st["hunt"]
                        if h.combat:
                            self.log("COMBAT reached. AUTO stopped; combat stays manual.")
                            if self.active_flow == flow:
                                self.stop.set()
                        self.log(
                            f"HUNT {alias}: stage={h.stage+1}, flags={len(h.flags)}/{h.steps}, clues={len(h.clues)}"
                        )
                    else:
                        entering = alias == protocol.current_map
                        mid = one(fields(body), 1 if entering else protocol.map_id, 0)
                        if not mid:
                            raise Invalid(f"Missing map ID in {alias}")
                        st["protocol"] = protocol
                        if entering:
                            st["entered"] = mid
                            st["entered_at"] = time.monotonic()
                        else:
                            st["map"] = mid
                            st["map_body"] = body  # In memory only, paired with this map.
                            st["map_at"] = time.monotonic()
        except Exception as e:
            self.fatal = f"Capture error: {e}"
            self.stop.set()
            self.log(self.fatal)

    def snapshot(self, flow):
        with self.lock:
            if self.fatal:
                raise Invalid(self.fatal)
            s = dict(self.states.get(flow, {}))
            if s.get("error"):
                raise Invalid(s["error"])
            for (f, _), stream in self.streams.items():
                if f == flow and stream.gap_at and time.monotonic() - stream.gap_at > 5:
                    raise Invalid("TCP gap: restart capture and reconnect")
            return s

    def check(self):
        if self.stop.is_set():
            raise InterruptedError("Stopped")
        if not win32gui.IsWindow(self.hwnd):
            raise Invalid("Game window closed")
        if win32gui.GetWindowRect(self.hwnd) != self.rect:
            raise Invalid("Game window moved/resized: recalibrate")
        if not self.sniffer or not self.sniffer.running:
            raise Invalid("Packet capture stopped")

    def wait(self, predicate, seconds, label):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.check()
            if predicate():
                return
            self.stop.wait(0.1)
        raise Invalid(f"Timeout: {label}. No automatic repeat.")

    def action_delay(self, label, minimum=ACTION_DELAY_MIN, maximum=ACTION_DELAY_MAX):
        seconds = random.uniform(minimum, maximum)
        self.log(f"DELAY {label}: {seconds:.2f}s")
        self.check()
        if self.stop.wait(seconds):
            raise InterruptedError("Stopped during action delay")
        self.check()

    def focus(self, *, reuse=False):
        self.check()
        if reuse and win32gui.GetForegroundWindow() == self.hwnd:
            return
        win32gui.SetForegroundWindow(self.hwnd)
        self.stop.wait(0.25)
        self.check()
        if win32gui.GetForegroundWindow() != self.hwnd:
            raise Invalid("Could not focus selected Dofus window")

    def click(self, point, label, before_click=None, *, quick=False):
        self.focus(reuse=quick)
        left, top, right, bottom = self.rect
        x = left + point[0]
        y = top + point[1]
        if not left <= x < right or not top <= y < bottom:
            raise Invalid("Click outside window")
        if win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), 2) != self.hwnd:
            raise Invalid("Another window covers click target")
        capture_region(region=(left, top, right - left, bottom - top)).save(
            LOGS / f"{time.time_ns()}_{label}.png", compress_level=1 if quick else 6
        )
        self.check()
        self.move_mouse((x, y), quick=quick)
        self.check()
        if (
            win32gui.GetForegroundWindow() != self.hwnd
            or win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), 2) != self.hwnd
        ):
            raise Invalid("Click target lost focus or was covered during movement")
        if before_click:
            before_click()
        pg.click()

    def move_mouse(self, target, *, quick=False):
        path = curved_path(tuple(pg.position()), target)
        started = time.monotonic()
        for index, (x, y, delay) in enumerate(path, 1):
            self.check()
            pg.moveTo(x, y, _pause=False)
            if quick:
                # Avoid accumulating timer overshoot across the curve on Windows.
                delay = max(0, started + 0.12 * index / len(path) - time.monotonic())
            if self.stop.wait(delay):
                raise InterruptedError("Stopped during mouse movement")

    def auto_flag(self, h):
        self.focus()
        left, top, right, bottom = self.rect
        vx, vy = self.points["validate"]
        x1 = max(0, vx - 125)
        y1 = max(0, vy - 480)
        w = min(230, right - left - x1)
        height = min(800, bottom - top - y1)
        raw = capture_region((left + x1, top + y1, w, height))
        raw.save(LOGS / f"{time.time_ns()}_flags_search.png")
        require_visible(raw)
        point, rows = detect_flags(raw, len(h.flags))
        self.log(f"FLAGS AUTO confirmed={len(h.flags)} rows={rows}")
        return (x1 + point[0], y1 + point[1])

    def travel(self, x, y, *, phorreur=False):
        self.click(chat_target(self.points), "chat", quick=phorreur)
        if phorreur:
            self.action_delay("before paste", 0.08, 0.15)
        else:
            self.action_delay("before paste")
        self.focus(reuse=phorreur)

        def check_input():
            self.check()
            if phorreur and win32gui.GetForegroundWindow() != self.hwnd:
                raise Invalid("Game lost focus while entering travel command")

        paste_text(f"/travel {x} {y}", check=check_input, quick=phorreur)
        if phorreur:
            self.action_delay("before Enter", 0.08, 0.15)
        else:
            self.action_delay("before Enter", 0.5, 1.0)
        check_input()
        sent = time.monotonic()
        pg.press("enter")
        self.log(f"TRAVEL {x} {y}")
        return sent

    def _lookup(self, endpoint, params):
        """Retry only read-only DofusDB requests, never game inputs."""
        timeouts = (5, 8, 10, 10)
        for attempt, timeout in enumerate(timeouts, 1):
            self.check()
            try:
                response = self.db.get(
                    API + endpoint, params=params, headers=API_HEADERS, timeout=(timeout, 15)
                )
                response.raise_for_status()
                self.check()
                return response.json()
            except requests.exceptions.SSLError:
                raise
            except requests.HTTPError as error:
                status = error.response.status_code
                if status not in (408, 500, 502, 503, 504):
                    raise
                reason = f"HTTP {status}"
            except (requests.Timeout, requests.ConnectionError,
                    requests.exceptions.ChunkedEncodingError) as error:
                reason = type(error).__name__
            self.check()
            if attempt == len(timeouts):
                raise Invalid(f"DofusDB {endpoint} unavailable after {attempt} attempts ({reason})")
            delay = 2 ** (attempt - 1)
            self.log(f"DofusDB {endpoint}: {reason}. Retry {attempt + 1}/{len(timeouts)} in {delay}s.")
            if self.stop.wait(delay):
                raise InterruptedError("Stopped")

    def api(self, x, y, direction, poi):
        rows = []
        skip = 0
        for _ in range(10):
            data = self._lookup("/treasure-hunt", {
                "x": x, "y": y, "direction": direction, "lang": "fr",
                "$limit": 50, "$skip": skip,
            })
            part = data.get("data")
            if not isinstance(part, list):
                raise Invalid("Unexpected API response")
            rows.extend(part)
            total = int(data.get("total", len(rows)))
            if len(rows) >= total:
                return destination(rows, x, y, direction, poi)
            if not part:
                raise Invalid("Incomplete API pagination")
            skip += len(part)
        raise Invalid("Too many API pages")

    def map_position(self, mid):
        self.check()
        if mid not in self.map_positions:
            data = self._lookup("/map-positions", {"id": mid, "$limit": 2})
            self.map_positions[mid] = position(data, mid)
        return self.map_positions[mid]

    def _start_edited(self, *_):
        self.auto_start = None

    def start_position(self, anchor, x, y):
        """Coordinates of the start map, from its id in the hunt packet.

        Typed Start X/Y are only a fallback for when the lookup fails.
        """
        self.check()
        try:
            found = self.map_position(anchor)
        except InterruptedError:
            raise
        except Exception as e:
            if x is None:
                raise Invalid(
                    f"Could not look up the start position ({e}). "
                    "Type Start X and Start Y, then press Go again."
                )
            self.log(f"Start position lookup failed ({e}); using typed [{x},{y}].")
            return x, y
        if x is not None and (x, y) != found:
            self.log(
                f"Typed Start X/Y [{x},{y}] differ from the hunt's start map "
                f"[{found[0]},{found[1]}]; using the hunt's."
            )
        self.q.put(("xy", (anchor, found)))
        return found

    def find_phorreur(self, flow, expected, anchor, x, y, npc, direction):
        dx, dy = OFFSETS[direction]
        previous = anchor
        positions = {}

        def current():
            self.check()
            state = self.snapshot(flow)
            if not state.get("hunt") or state["hunt"].signature() != expected:
                raise Invalid("Hunt changed during Phorreur search")
            return state

        for step in range(1, 12):
            state = current()
            if state.get("map") != previous or state.get("entered") != previous:
                raise Invalid("Unexpected movement during Phorreur search")
            x, y = x + dx, y + dy
            self.log(f"Phorreur {npc} | {step}/11 | [{x},{y}]")
            sent = self.travel(x, y, phorreur=True)

            def arrived():
                st = current()
                mid = st.get("map")
                if (
                    not mid or mid == previous or st.get("entered") != mid
                    or min(st["entered_at"], st["map_at"]) <= sent
                ):
                    return False
                # /travel may cross other maps on the way to an adjacent square.
                if mid not in positions:
                    positions[mid] = self.map_position(mid)
                return positions[mid] == (x, y)

            self.wait(arrived, 240, "Phorreur map arrival")
            state = current()
            mid = state.get("map")
            if state.get("entered") != mid or positions.get(mid) != (x, y):
                raise Invalid("Map changed while checking Phorreur position")
            if map_has_phorreur(state["map_body"], npc, state.get("protocol", LEGACY)):
                self.log(f"Phorreur {npc} found on map {mid} at [{x},{y}]")
                return mid, x, y
            previous = mid
        raise Invalid(f"Phorreur {npc} absent from 11 maps. No flag placed.")

    def validate_point(self, h):
        # Search the actual panel column; never calculate button Y from row count.
        left, top, right, bottom = self.rect
        vx, vy = self.points["validate"]
        fy = max(12, vy - 480)
        x1 = max(left, left + vx - 95)
        y1 = max(top, top + fy - 12)
        w = min(190, right - x1)
        height = min(800, bottom - y1)
        if w < 20 or height < 20:
            raise Invalid("Panel OCR region outside window")
        self.focus()
        raw = capture_region(region=(x1, y1, w, height))
        raw.save(LOGS / f"{time.time_ns()}_validate_search.png")
        self.log(
            f"CAPTURE virtual-desktop bbox={(x1,y1,x1+w,y1+height)} size={raw.size}"
        )
        require_visible(raw)
        hits, observations = validate_hits(
            raw, lambda crop: pytesseract.image_to_string(crop, config="--psm 7")
        )
        self.log(
            f"VALIDER BUTTON OCR | packet_rows={h.steps} | candidates={observations} | matches={len(hits)}"
        )
        if len(hits) != 1:
            raise Invalid(
                "Enabled VALIDER not uniquely found: see button OCR candidates and screenshot in logs"
            )
        cx, cy = hits[0]
        return (x1 - left + cx, y1 - top + cy)

    def start(self):
        try:
            if self.active():
                raise Invalid("Already running")
            if not self.sniffer or not self.sniffer.running:
                raise Invalid("Start capture first")
            if not {"chat_tl", "chat_br", "validate"} <= set(self.points):
                raise Invalid("Set Chat rectangle F9/F10 and VALIDER F12")
            xs, ys = self.x.get().strip(), self.y.get().strip()
            if xs and ys:
                x, y = int(xs), int(ys)
            elif xs or ys:
                raise Invalid(
                    "Fill both Start X and Start Y, or leave both empty for the automatic start position"
                )
            else:
                x = y = None  # Looked up from the hunt packet's start map.
            executable = self.tesseract.get().strip()
            if executable:
                pytesseract.pytesseract.tesseract_cmd = executable
            pytesseract.get_tesseract_version()
            flow = self.flow.get()
            s = self.snapshot(flow)
            if not s.get("hunt"):
                raise Invalid("Activate chasse while capture is ON. Waiting for a hunt message.")
            if s["hunt"].combat:
                raise Invalid("COMBAT reached. No automatic action.")
            anchor = s["hunt"].flags[-1] if s["hunt"].flags else s["hunt"].start
            if self.auto_start is not None and self.auto_start != anchor:
                self.x.set("")
                self.y.set("")
                x = y = None
            total = s["hunt"].total
            if total is None:
                # Older packet layout: fall back to the Stages box.
                total = int(self.total.get())
                if total not in (4, 5):
                    raise Invalid("Total stages must be 4 or 5")
            else:
                self.total.set(str(total))
                self.log(f"STAGES from hunt packet: {total}")
            if s["hunt"].stage >= total:
                raise Invalid("Stage count inconsistent")
            chat_target(self.points)
            self.active_flow = flow
            self.stop.clear()
            self.worker = threading.Thread(
                target=self.await_start,
                args=(flow, x, y, total, s["hunt"]),
                daemon=True,
            )
            self.worker.start()
        except Exception as e:
            self.log(str(e))

    def await_start(self, flow, x, y, total, initial):
        """Find the start position, travel there if needed, never start before map confirmation."""
        self.db = requests.Session()
        try:
            anchor = initial.flags[-1] if initial.flags else initial.start

            def arrived():
                state = self.snapshot(flow)
                if (
                    not state.get("hunt")
                    or state["hunt"].signature() != initial.signature()
                ):
                    raise Invalid(
                        "Chasse changed while waiting: press GO again for the new hunt."
                    )
                return (
                    state.get("map") == anchor
                    and state.get("entered", anchor) == anchor
                )

            x, y = self.start_position(anchor, x, y)
            if arrived():
                self.log(f"Already on start position [{x},{y}] (mapID={anchor}).")
            else:
                self.log(
                    f"TRAVEL TO START POSITION [{x},{y}] (mapID={anchor}) in 3 seconds. Ctrl+Alt+S cancels."
                )
                if self.stop.wait(3):
                    raise InterruptedError("Stopped")
                # Recheck the hunt and position immediately before the first click.
                if not arrived():
                    self.travel(x, y)
            self.wait(arrived, 900, "arrival at start position")
            self.log("START POSITION CONFIRMED. AUTO will begin in 3 seconds.")
            self.run(flow, x, y, total, initial)
        except InterruptedError:
            self.log("Waiting for start cancelled")
        except Exception as e:
            self.log(f"START STOP: {e}")
            logging.info(traceback.format_exc())
        finally:
            self.stop.set()
            self.db.close()

    def run(self, flow, x, y, total, initial):
        try:
            self.log(
                "Starting in 3 seconds. Ctrl+Alt+S stops. Leave Dofus layout unchanged."
            )
            if self.stop.wait(3):
                return
            expected = initial.signature()
            known = {initial.flags[-1] if initial.flags else initial.start: (x, y)}
            while True:
                self.check()
                s = self.snapshot(flow)
                h = s["hunt"]
                if h.combat:
                    self.log("COMBAT reached. AUTO stopped; combat stays manual.")
                    break
                if h.signature() != expected:
                    raise Invalid("Hunt changed outside expected action")
                if s.get("map") not in known or known[s["map"]] != (x, y):
                    raise Invalid(
                        "Character moved from expected map before next action"
                    )
                count = len(h.flags)
                if count == h.steps:
                    if h.stage >= total - 1:
                        self.log(
                            "Final stage flags placed. STOP before final validation/combat; finish manually."
                        )
                        break
                    point = self.validate_point(h)
                    rev = s["revision"]
                    self.click(point, "validate")
                    self.log("VALIDER clicked; waiting for next stage")
                    self.wait(
                        lambda: self.snapshot(flow).get("revision", 0) > rev,
                        12,
                        "stage transition",
                    )
                    new = self.snapshot(flow)["hunt"]
                    if new.combat:
                        self.log("COMBAT reached. AUTO stopped; combat stays manual.")
                        break
                    if new.stage != h.stage + 1 or new.flags or new.start not in known:
                        raise Invalid("Validation failed or unknown new start")
                    x, y = known[new.start]
                    expected = new.signature()
                    continue
                if len(h.clues) != count + 1:
                    raise Invalid("Unexpected clue/flag layout")

                poi, direction = h.clues[count]
                protocol = s.get("protocol", LEGACY)
                phorreur = phorreur_clue(direction, protocol) if poi is None else None
                if phorreur:
                    mid, xx, yy = self.find_phorreur(
                        flow, expected, s["map"], x, y, *phorreur
                    )
                elif poi is None:
                    mid, xx, yy = self.await_manual_clue(flow, expected)
                else:
                    mid, xx, yy = self.api(x, y, direction, poi)
                    self.log(
                        f"TARGET clue={poi}, direction={direction}, map={mid}, xy={xx},{yy}"
                    )
                    # API lookup may take time; recheck hunt immediately before action.
                    latest = self.snapshot(flow)
                    if latest["hunt"].signature() != expected or latest.get("map") != s["map"]:
                        raise Invalid("Hunt or map changed during API request")
                    sent = time.monotonic()
                    self.travel(xx, yy)

                    def arrived():
                        st = self.snapshot(flow)
                        if st["hunt"].signature() != expected:
                            raise Invalid("Hunt changed while travelling")
                        return (
                            st.get("entered") == mid
                            and st.get("map") == mid
                            and st.get("entered_at", 0) > sent
                            and st.get("map_at", 0) > sent
                        )

                    self.wait(arrived, 240, "travel arrival")
                    self.log(f"ARRIVAL CONFIRMED map={mid}")
                self.action_delay("after arrival before flag", 1.0, 1.0)
                self.check()
                latest = self.snapshot(flow)
                if latest["hunt"].signature() != expected or latest.get("map") != mid:
                    raise Invalid("State changed before flag click")
                point = self.auto_flag(h)

                def verify_flag():
                    latest = self.snapshot(flow)
                    if latest["hunt"].signature() != expected or latest.get("map") != mid:
                        raise Invalid("State changed during flag detection")
                    if phorreur and (
                        latest.get("entered") != mid
                        or not map_has_phorreur(latest["map_body"], phorreur[0], protocol)
                    ):
                        raise Invalid("Phorreur no longer confirmed before flag click")
                    return latest["revision"]

                rev = verify_flag()
                self.click(point, "flag", before_click=verify_flag)
                self.log(f"FLAG row={count+1}; waiting for server confirmation")
                self.wait(
                    lambda: self.snapshot(flow).get("revision", 0) > rev,
                    10,
                    "flag confirmation",
                )
                new = self.snapshot(flow)["hunt"]
                if (
                    new.steps != h.steps
                    or new.stage != h.stage
                    or new.start != h.start
                    or new.flags != h.flags + (mid,)
                    or new.clues[: len(h.clues)] != h.clues
                ):
                    raise Invalid("Flag not confirmed as expected")
                x, y = xx, yy
                known[mid] = (x, y)
                expected = new.signature()
        except InterruptedError:
            self.log("AUTO stopped")
        except Exception as e:
            self.log(f"AUTO STOP: {e}")
            logging.info(traceback.format_exc())
        finally:
            self.stop.set()
            self.log("AUTO inactive. Capture remains on; logs saved.")

    def tick(self):
        try:
            if not self.host.winfo_exists():
                return
        except tk.TclError:
            return
        with self.lock:
            manual_ready = self.manual_waiting and self.manual_target is None and not self.stop.is_set()
        self.resume_button.configure(state="normal" if manual_ready else "disabled")
        try:
            while True:
                kind, value = self.q.get_nowait()
                if kind == "cal":
                    try:
                        calibrate_from_ui(self, value)
                    except Exception as e:
                        self.log(str(e))
                elif kind == "xy":
                    anchor, coordinates = value
                    self.x.set(str(coordinates[0]))
                    self.y.set(str(coordinates[1]))
                    self.auto_start = anchor
                else:
                    self.status.set(value)
                    self.text.configure(state="normal")
                    self.text.insert("end", time.strftime("%H:%M:%S") + "    " + value + "\n")
                    self.text.see("end")
                    self.text.configure(state="disabled")
        except queue.Empty:
            pass
        with self.lock:
            flows = list(self.states)
        self.flowbox["values"] = flows
        if self.flow.get() not in flows:
            selected = flows[0] if len(flows) == 1 else ""
            if self.flow.get() != selected:
                self.flow.set(selected)
        if not self.active():
            with self.lock:
                state = dict(self.states.get(self.flow.get(), {}))
            if self.fatal:
                notice = self.fatal
            elif not self.sniffer:
                notice = "1. Start capture (F8 only if multiple game windows)."
            elif not self.sniffer.running:
                notice = "Capture is not running: verify Npcap / Administrator, then Start capture again."
            elif not flows:
                notice = "Waiting for game traffic from the selected window."
            elif not state:
                notice = "Select a Game connection."
            elif state.get("error"):
                notice = "Hunt decode stopped. " + state["error"]
            elif not state.get("hunt"):
                notice = "Game connected. Waiting for a recognized hunt message."
            elif state["hunt"].combat:
                notice = "COMBAT reached. AUTO stopped; combat stays manual."
            elif not {"chat_tl", "chat_br", "validate"} <= set(self.points):
                notice = "3. Hunt received. F9 left end of chat input, F10 right end, F12 VALIDER. Flags automatic."
            else:
                notice = "4. Press Go to start position. The app finds the start, travels there, and AUTO starts after map confirmation."
            self.readiness_text.set(notice)
            if notice != self.last_readiness:
                self.last_readiness = notice
                logging.info("READINESS | %s", notice)
        with self.lock:
            state = dict(self.states.get(self.flow.get(), {}))
        shown = state.get("hunt") and state["hunt"].total
        if shown and self.total.get() != str(shown):
            self.total.set(str(shown))  # Show the packet's stage count as soon as it is known.
        ready = bool(
            self.sniffer
            and self.sniffer.running
            and state.get("hunt")
            and not state["hunt"].combat
            and not state.get("error")
            and not self.fatal
            and {"chat_tl", "chat_br", "validate"} <= set(self.points)
        )
        self.go_button.configure(
            state="normal" if ready and not self.active() else "disabled"
        )
        refresh_ui(self)
        self.root.after(100, self.tick)

    def shutdown(self):
        self.stop.set()
        self.unbind_keys()
        if self.sniffer:
            try:
                self.sniffer.stop(join=False)
            except Exception:
                pass
            self.sniffer = None

    def close(self):
        self.shutdown()
        if not self.embedded:
            try:
                keyboard.unhook_all_hotkeys()
            except Exception:
                pass
            self.root.destroy()


if __name__ == "__main__":
    App().root.mainloop()
