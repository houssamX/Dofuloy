"""Passive decoder and hunt planning. No OS or mouse imports."""

from dataclasses import dataclass
import time


class Invalid(ValueError):
    pass


def varint(b, i=0):
    n = 0
    for shift in range(0, 70, 7):
        if i >= len(b):
            raise EOFError()
        v = b[i]
        i += 1
        n |= (v & 127) << shift
        if v < 128:
            return n, i
    raise Invalid("Varint too long")


def fields(b):
    out = []
    i = 0
    while i < len(b):
        key, i = varint(b, i)
        k, w = key >> 3, key & 7
        if not k:
            raise Invalid("Field zero")
        if w == 0:
            v, i = varint(b, i)
        elif w == 2:
            n, i = varint(b, i)
            if n > len(b) - i:
                raise Invalid("Truncated field")
            v = b[i : i + n]
            i += n
        elif w in (1, 5):
            n = 8 if w == 1 else 4
            if n > len(b) - i:
                raise Invalid("Truncated fixed field")
            v = b[i : i + n]
            i += n
        else:
            raise Invalid("Unsupported wire")
        out.append((k, w, v))
    return out


def one(fs, k, wire, default=None):
    values = [v for f, w, v in fs if f == k and w == wire]
    if len(values) > 1:
        raise Invalid("Duplicate scalar")
    return values[0] if values else default


def envelope(frame, depth=0):
    if depth > 4:
        return []
    fs = fields(frame)
    name = one(fs, 1, 2, b"")
    if name.startswith(b"type.ankama.com/"):
        return [(name.decode("ascii").split("/")[-1], one(fs, 2, 2, b""))]
    out = []
    for _, w, v in fs:
        if w == 2:
            try:
                out.extend(envelope(v, depth + 1))
            except (Invalid, EOFError, UnicodeError):
                pass
    return out


class Framer:
    """Length-prefixed frames; only synchronize at a validated Any envelope."""

    def __init__(self):
        self.buf = bytearray()
        self.synced = False

    def feed(self, data):
        self.buf.extend(data)
        out = []
        if len(self.buf) > 4_000_000:
            raise Invalid("Frame buffer overflow")
        while self.buf:
            if not self.synced:
                found = False
                for pos in range(len(self.buf)):
                    try:
                        n, start = varint(self.buf, pos)
                        if not 0 < n <= 2_000_000 or start + n > len(self.buf):
                            continue
                        messages = envelope(bytes(self.buf[start : start + n]))
                        if not messages:
                            continue
                    except (Invalid, EOFError):
                        continue
                    del self.buf[: start + n]
                    out.extend(messages)
                    self.synced = True
                    found = True
                    break
                if not found:
                    break
            else:
                try:
                    n, start = varint(self.buf)
                except EOFError:
                    break
                if not 0 < n <= 2_000_000:
                    raise Invalid("Frame length changed")
                if start + n > len(self.buf):
                    break
                frame = bytes(self.buf[start : start + n])
                del self.buf[: start + n]
                out.extend(envelope(frame))
        return out


class TCPStream:
    def __init__(self):
        self.next = None
        self.pending = {}
        self.gap_at = None
        self.framer = Framer()

    def feed(self, seq, data):
        if self.next is None:
            self.next = seq
        # Signed modular offset also handles 32-bit sequence wrap.
        delta = ((seq - self.next + 2**31) % 2**32) - 2**31
        if delta < 0:
            data = data[-delta:]
            seq = self.next
        if not data:
            return []
        self.pending.setdefault(seq, data)
        if sum(map(len, self.pending.values())) > 4_000_000:
            raise Invalid("TCP gap overflow")
        out = []
        while self.pending:
            usable = []
            for s, b in self.pending.items():
                d = ((s - self.next + 2**31) % 2**32) - 2**31
                if d <= 0:
                    usable.append((d, s, b))
            if not usable:
                break
            d, s, b = max(usable)
            del self.pending[s]
            b = b[-d:]
            if b:
                self.next = (self.next + len(b)) % 2**32
                out.extend(self.framer.feed(b))
        self.gap_at = (self.gap_at or time.monotonic()) if self.pending else None
        if self.gap_at and time.monotonic() - self.gap_at > 5:
            raise Invalid("Missing TCP data: reconnect capture")
        return out


@dataclass(frozen=True)
class Hunt:
    stage: int
    start: int
    clues: tuple
    flags: tuple
    steps: int
    combat: bool = False
    total: int | None = None  # Total stages of the hunt, when the packet carries it.

    def signature(self):
        return (self.stage, self.start, self.clues, self.flags, self.steps, self.combat)


def hunt(body):
    fs = fields(body)
    clues = []
    flags = []
    for k, w, v in fs:
        if k == 1 and w == 2:
            wrapper = fields(v)
            if any(f != 4 for f, _, _ in wrapper):
                clues.append((None, v))
                continue
            raw = one(wrapper, 4, 2)
            if raw is None:
                clues.append((None, v))
                continue
            f = fields(raw)
            poi = one(f, 1, 0)
            direction = one(f, 2, 0, 0)
            if not isinstance(poi, int) or poi <= 0 or direction not in (0, 2, 4, 6):
                raise Invalid("Unknown clue/direction")
            clues.append((poi, direction))
        if k == 5 and w == 2:
            mid = one(fields(v), 1, 0)
            if not mid:
                raise Invalid("Unknown flag map")
            flags.append(mid)
    stage = one(fs, 3, 0, 0)
    start = one(fs, 9, 0)
    steps = one(fs, 7, 0)
    if (
        not start
        or not isinstance(steps, int)
        or not 1 <= steps <= 12
        or not 0 <= stage < 20
    ):
        raise Invalid("Unknown hunt schema")
    if not 1 <= len(clues) <= steps or len(flags) > len(clues):
        raise Invalid("Inconsistent hunt snapshot")
    return Hunt(stage, start, tuple(clues), tuple(flags), steps)


PHORREUR_IDS = {2673, 2674, 2675, 2676}
OFFSETS = {0: (1, 0), 2: (0, 1), 4: (-1, 0), 6: (0, -1)}


@dataclass(frozen=True)
class Protocol:
    hunt: str
    current_map: str
    map_info: str
    steps: int
    stage: int
    start: int
    clues: int
    flags: int
    flag_map: int
    fight: int
    poi_step: int
    poi_direction: int
    npc: int
    map_id: int
    actors: int
    role_play: int


# 3.8.4.9 field numbers and aliases: https://github.com/AerafalDev/Dofus-Protocol/tree/c8c2d2d71a3468e373b041049f3be8f655368c00/3.8.4.9
LEGACY = Protocol(
    "hfn", "jow", "jnj", steps=2, stage=7, start=9, clues=3, flags=1,
    flag_map=2, fight=3, poi_step=2, poi_direction=3, npc=2,
    map_id=10, actors=3, role_play=1,
)
V3849 = Protocol(
    "chbq", "csaf", "crzr", steps=1, stage=6, start=10, clues=5, flags=7,
    flag_map=1, fight=2, poi_step=5, poi_direction=1, npc=3,
    map_id=11, actors=14, role_play=3,
)
PROTOCOLS = {
    alias: protocol
    for protocol in (LEGACY, V3849)
    for alias in (protocol.hunt, protocol.current_map, protocol.map_info)
}


def phorreur_clue(wrapper, protocol=LEGACY):
    """Recognize an NPC step only in its build's layout. East defaults to 0."""
    try:
        outer = fields(wrapper)
        if len(outer) != 1 or outer[0][:2] != (1, 2):
            return None
        clue = fields(outer[0][2])
        if any(w != 0 or k not in (1, protocol.npc) for k, w, _ in clue):
            return None
        npc = one(clue, protocol.npc, 0)
        direction = one(clue, 1, 0, 0)
    except (Invalid, EOFError):
        return None
    if npc in PHORREUR_IDS and direction in OFFSETS:
        return npc, direction
    return None


def map_has_phorreur(body, npc, protocol=LEGACY):
    """Only match the dedicated treasure_hunt_npc_id on a role-play actor."""
    actors = [v for k, w, v in fields(body) if (k, w) == (protocol.actors, 2)]
    if not actors or npc not in PHORREUR_IDS:
        raise Invalid("Cannot verify Phorreur on this map")
    for actor in actors:
        details = one(fields(actor), 3, 2)
        kind = one(fields(details), protocol.role_play, 2) if details else None
        if not kind:
            raise Invalid("Unknown map actor layout during Phorreur search")
        if fields(kind) == [(1, 0, npc)]:
            return True
    return False


def hunt_current(body, protocol=LEGACY):
    """Decode a hunt using the envelope's build. Unknown clues stay manual."""
    fs = fields(body)
    clues, flags = [], []
    combat = False
    for k, w, v in fs:
        if k == protocol.clues and w == 2:
            wrapper = fields(v)
            if wrapper == [(protocol.fight, 2, b"")]:
                combat = True
                continue
            raw = one(wrapper, protocol.poi_step, 2)
            if raw is None or len(wrapper) != 1:
                clues.append((None, v))
                continue
            f = fields(raw)
            if any(wire != 0 or key not in (2, protocol.poi_direction) for key, wire, _ in f):
                raise Invalid("Unexpected POI field")
            poi, direction = one(f, 2, 0), one(f, protocol.poi_direction, 0, 0)
            if not isinstance(poi, int) or poi <= 0 or direction not in (0, 2, 4, 6):
                raise Invalid("Unknown clue/direction")
            clues.append((poi, direction))
        elif k == protocol.flags and w == 2:
            flag = fields(v)
            mid = one(flag, protocol.flag_map, 0)
            if not mid:
                raise Invalid("Unknown flag map")
            if protocol == V3849 and one(flag, 2, 0, 0) not in (0, 1):
                raise Invalid("Wrong or unknown flag state")
            flags.append(mid)
    stage = one(fs, protocol.stage, 0, 0)
    start = one(fs, protocol.start, 0)
    steps = one(fs, protocol.steps, 0, 0)
    if not start or not 0 <= stage < 20:
        raise Invalid("Unknown hunt schema")
    # Field 4 matched the panel's "ÉTAPE n/total" in the November 2026 captures.
    total = one(fs, 4, 0)
    if total is not None and not stage < total <= 20:
        total = None  # Implausible: leave the stage count to the user.
    if combat:
        if clues or flags or steps:
            raise Invalid("Inconsistent combat snapshot")
        return Hunt(stage, start, (), (), 0, combat=True, total=total)
    if not 1 <= steps <= 12 or not 1 <= len(clues) <= steps or len(flags) > len(clues):
        raise Invalid("Inconsistent hunt snapshot")
    return Hunt(stage, start, tuple(clues), tuple(flags), steps, total=total)


def destination(rows, x, y, direction, poi):
    candidates = []
    for r in rows:
        if not any(p.get("id") == poi for p in r.get("pois", [])):
            continue
        xx, yy, mid = r.get("posX"), r.get("posY"), r.get("id")
        if not all(type(n) is int for n in (xx, yy, mid)):
            continue
        dx, dy = xx - x, yy - y
        along = {
            0: dy == 0 and dx > 0,
            2: dx == 0 and dy > 0,
            4: dy == 0 and dx < 0,
            6: dx == 0 and dy < 0,
        }[direction]
        if along:
            candidates.append((abs(dx) + abs(dy), mid, xx, yy))
    if not candidates:
        raise Invalid("No matching clue in API results")
    candidates.sort()
    best = [r for r in candidates if r[0] == candidates[0][0]]
    if len({r[1:] for r in best}) != 1:
        raise Invalid("Ambiguous maps at same coordinates")
    _, mid, xx, yy = best[0]
    return mid, xx, yy


def position(data, mid):
    """Coordinates of exactly one map id in a DofusDB map-positions answer."""
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise Invalid("Unexpected API response")
    matches = [r for r in rows if isinstance(r, dict) and r.get("id") == mid]
    if len(matches) != 1:
        raise Invalid(f"Map {mid} not found")
    x, y = matches[0].get("posX"), matches[0].get("posY")
    if type(x) is not int or type(y) is not int:
        raise Invalid(f"Map {mid} has no coordinates")
    return x, y


def flag_point(points, index):
    if index < 0:
        raise Invalid("Invalid flag index")
    x, y = points["flag1"]
    if index == 0:
        return x, y
    if "flag2" not in points:
        raise Invalid("This stage has multiple rows: STOP and calibrate F10 on row 2")
    x2, y2 = points["flag2"]
    spacing = y2 - y
    if not 15 <= spacing <= 60 or abs(x2 - x) > 8:
        raise Invalid("F9/F10 must be adjacent flag rows")
    return x, y + index * spacing


def readiness(state):
    if state.get("error"):
        return False, "Decode error: " + state["error"]
    h = state.get("hunt")
    if not h:
        return False, (
            "Map packets OK, but no chasse snapshot. Reconnect this character with capture ON."
            if state.get("map")
            else "Waiting for game map and chasse packets. Capture must stay ON during character login."
        )
    anchor = h.flags[-1] if h.flags else h.start
    if state.get("map") != anchor:
        return (
            False,
            f'Go to Depart / last flag: expected map {anchor}, current map {state.get("map")}',
        )
    return (
        True,
        f"Ready: stage {h.stage+1}, {len(h.flags)}/{h.steps} flags. Check X,Y and total stages, then START AUTO.",
    )
