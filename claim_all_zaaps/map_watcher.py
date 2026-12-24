"""Independent Dofus map-arrival packet watcher for Claim All Zaaps."""

import threading
import time

import psutil
import win32process
from scapy.config import conf
from scapy.layers.inet import IP, TCP
from scapy.layers.inet6 import IPv6
from scapy.packet import Raw
from scapy.sendrecv import AsyncSniffer

from network_capture import capture_interfaces


# MapCurrentEvent and MapComplementaryInformationEvent for both client builds.
# 3.8.4.9 field numbers and aliases: https://github.com/AerafalDev/Dofus-Protocol/tree/c8c2d2d71a3468e373b041049f3be8f655368c00/3.8.4.9
MAP_EVENTS = {
    "jow": ("entered", 1),
    "jnj": ("map", 10),
    "csaf": ("entered", 1),
    "crzr": ("map", 11),
}


class DecodeError(ValueError):
    pass


def _varint(data, index=0):
    value = 0
    for shift in range(0, 70, 7):
        if index >= len(data):
            raise EOFError()
        byte = data[index]
        index += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, index
    raise DecodeError("Varint too long")


def _fields(data):
    result = []
    index = 0
    while index < len(data):
        key, index = _varint(data, index)
        field, wire = key >> 3, key & 7
        if not field:
            raise DecodeError("Field zero")
        if wire == 0:
            value, index = _varint(data, index)
        elif wire == 2:
            size, index = _varint(data, index)
            if size > len(data) - index:
                raise DecodeError("Truncated field")
            value = data[index:index + size]
            index += size
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            if size > len(data) - index:
                raise DecodeError("Truncated fixed field")
            value = data[index:index + size]
            index += size
        else:
            raise DecodeError("Unsupported wire type")
        result.append((field, wire, value))
    return result


def _one(fields, number, wire, default=None):
    values = [value for field, kind, value in fields if field == number and kind == wire]
    if len(values) > 1:
        raise DecodeError("Duplicate scalar")
    return values[0] if values else default


def _envelope(data, depth=0):
    if depth > 4:
        return []
    fields = _fields(data)
    name = _one(fields, 1, 2, b"")
    if name.startswith(b"type.ankama.com/"):
        return [(name.decode("ascii").split("/")[-1], _one(fields, 2, 2, b""))]
    found = []
    for _, wire, value in fields:
        if wire == 2:
            try:
                found.extend(_envelope(value, depth + 1))
            except (DecodeError, EOFError, UnicodeError):
                continue
    return found


class _Framer:
    def __init__(self):
        self.buffer = bytearray()
        self.synced = False

    def feed(self, data):
        self.buffer.extend(data)
        if len(self.buffer) > 4_000_000:
            raise DecodeError("Frame buffer overflow")
        output = []
        while self.buffer:
            if not self.synced:
                found = False
                for position in range(len(self.buffer)):
                    try:
                        size, start = _varint(self.buffer, position)
                        if not 0 < size <= 2_000_000 or start + size > len(self.buffer):
                            continue
                        messages = _envelope(bytes(self.buffer[start:start + size]))
                        if not messages:
                            continue
                    except (DecodeError, EOFError):
                        continue
                    del self.buffer[:start + size]
                    output.extend(messages)
                    self.synced = found = True
                    break
                if not found:
                    break
            else:
                try:
                    size, start = _varint(self.buffer)
                except EOFError:
                    break
                if not 0 < size <= 2_000_000:
                    raise DecodeError("Invalid frame length")
                if start + size > len(self.buffer):
                    break
                frame = bytes(self.buffer[start:start + size])
                del self.buffer[:start + size]
                output.extend(_envelope(frame))
        return output


class _TCPStream:
    def __init__(self):
        self.next_sequence = None
        self.pending = {}
        self.framer = _Framer()

    def feed(self, sequence, data):
        if self.next_sequence is None:
            self.next_sequence = sequence
        delta = ((sequence - self.next_sequence + 2**31) % 2**32) - 2**31
        if delta < 0:
            data = data[-delta:]
            sequence = self.next_sequence
        if not data:
            return []
        self.pending.setdefault(sequence, data)
        if sum(map(len, self.pending.values())) > 4_000_000:
            raise DecodeError("TCP gap buffer overflow")
        messages = []
        while self.pending:
            available = []
            for seq, payload in self.pending.items():
                offset = ((seq - self.next_sequence + 2**31) % 2**32) - 2**31
                if offset <= 0:
                    available.append((offset, seq, payload))
            if not available:
                break
            offset, seq, payload = max(available)
            del self.pending[seq]
            payload = payload[-offset:]
            if payload:
                self.next_sequence = (self.next_sequence + len(payload)) % 2**32
                messages.extend(self.framer.feed(payload))
        return messages


class MapWatcher:
    """Captures the selected Dofus process and reports confirmed map packets."""

    def __init__(self, hwnd, notify=None):
        self.hwnd = hwnd
        self.notify = notify or (lambda *_: None)
        self.lock = threading.RLock()
        self.ports = set()
        self.streams = {}
        self.states = {}
        self.sniffer = None
        self.fatal = None
        self._last_port_scan = 0.0

    @property
    def running(self):
        return self.sniffer is not None and self.sniffer.running

    def flows(self):
        with self.lock:
            return list(self.states)

    def snapshot(self, flow):
        with self.lock:
            state = dict(self.states.get(flow, {}))
            if state.get("error"):
                raise DecodeError(state["error"])
            return state

    def _refresh_ports(self, force=False):
        if not force and time.monotonic() - self._last_port_scan < 1:
            return
        try:
            pid = win32process.GetWindowThreadProcessId(self.hwnd)[1]
            process_ids = {pid}
            try:
                process_ids.update(child.pid for child in psutil.Process(pid).children(recursive=True))
            except psutil.Error:
                pass
            game_connections = [
                connection for connection in psutil.net_connections(kind="tcp")
                if connection.pid in process_ids and connection.raddr
                and connection.raddr.port == 5555
            ]
        except Exception as error:
            self.notify("status", f"Could not inspect Dofus connections: {error}")
            game_connections = []
        ports = {connection.laddr.port for connection in game_connections}
        with self.lock:
            vanished = self.ports - ports
            for flow in list(self.states):
                try:
                    port = int(flow.rsplit(":", 1)[1])
                except (IndexError, ValueError):
                    continue
                if port in vanished:
                    self.states.pop(flow, None)
                    for key in list(self.streams):
                        if key[0] == flow:
                            self.streams.pop(key, None)
            self.ports = ports
            self._last_port_scan = time.monotonic()
        return {connection.laddr.ip for connection in game_connections}

    def start(self):
        if self.running:
            return
        addresses = self._refresh_ports(force=True)
        interfaces, notice = capture_interfaces(addresses, conf.ifaces.values())
        self.sniffer = AsyncSniffer(
            iface=interfaces, filter="tcp port 5555", prn=self._packet, store=False
        )
        self.sniffer.start()
        self.notify("status", f"Map capture ON · {notice}")

    def _packet(self, packet):
        try:
            if TCP not in packet or (IP not in packet and IPv6 not in packet):
                return
            tcp = packet[TCP]
            self._refresh_ports(force=bool(tcp.flags & 2))
            incoming = tcp.sport == 5555
            local_port = tcp.dport if incoming else tcp.sport
            with self.lock:
                if local_port not in self.ports:
                    return
            network = packet[IP] if IP in packet else packet[IPv6]
            server = network.src if incoming else network.dst
            flow = f"{server} / local:{local_port}"
            key = (flow, incoming)
            if tcp.flags & (2 | 1 | 4):
                with self.lock:
                    self.streams.pop((flow, True), None)
                    self.streams.pop((flow, False), None)
                    self.states.pop(flow, None)
                if tcp.flags & (1 | 4):
                    return
            if not incoming or Raw not in packet:
                return
            payload = bytes(packet[Raw].load)
            with self.lock:
                stream = self.streams.setdefault(key, _TCPStream())
                messages = stream.feed(int(tcp.seq), payload)
                for alias, body in messages:
                    event = MAP_EVENTS.get(alias)
                    if event is None:
                        continue
                    state_key, id_field = event
                    map_id = _one(_fields(body), id_field, 0)
                    if not map_id:
                        raise DecodeError(f"Missing map ID in {alias}")
                    state = self.states.setdefault(flow, {
                        "map": None, "map_at": 0.0,
                        "entered": None, "entered_at": 0.0,
                    })
                    state[state_key] = map_id
                    state[f"{state_key}_at"] = time.monotonic()
                    self.notify("map", flow)
        except Exception as error:
            self.notify("status", f"Map packet read error: {error}")

    def stop(self):
        sniffer, self.sniffer = self.sniffer, None
        if sniffer:
            try:
                if sniffer.running:
                    sniffer.stop(join=False)
            except Exception:
                pass
