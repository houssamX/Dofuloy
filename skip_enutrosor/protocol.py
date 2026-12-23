"""Signed UDP/HTTP helpers for Skip Enutrosor."""

import hashlib
import hmac
import json
import time

HTTP_PORT = 8766
UDP_PORT = 8767


def dump(data):
    return json.dumps(data, separators=(",", ":")).encode("utf-8")


def sign_envelope(token, data):
    raw = dump(data)
    signature = hmac.new(token.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return dump({"data": data, "signature": signature})


def open_envelope(token, raw):
    envelope = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    data = envelope.get("data", {})
    expected = hmac.new(token.encode("utf-8"), dump(data), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(envelope.get("signature", ""))):
        raise ValueError("Bad signature")
    return data


def make_run_packet(token, command_id, sequence):
    return sign_envelope(token, {
        "type": "run",
        "command_id": int(command_id),
        "sequence": sequence,
        "ts": int(time.time()),
    })


def read_run_packet(token, raw):
    data = open_envelope(token, raw)
    if data.get("type") != "run":
        raise ValueError("Not a run packet")
    if abs(int(data.get("ts", 0)) - int(time.time())) > 30:
        raise ValueError("Expired packet")
    return int(data["command_id"]), data.get("sequence") or []
