"""Signed HTTP helpers for Skip Enutrosor."""

import hashlib
import hmac
import json

HTTP_PORT = 8766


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
