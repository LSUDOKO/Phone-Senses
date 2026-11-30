"""Sign-in by SMS code, and HMAC-signed requests from the app. Fails closed: anything missing or wrong is 401.

A device's secret is HMAC(SERVER_KEY, device id): the server stores only the id, so a database leak
does not leak secrets. Requests are signed the same way the phone helper's are:
``HMAC-SHA256(secret, METHOD \\n path \\n timestamp \\n nonce \\n sha256(body))``.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

MAX_SKEW_S = 60
OTP_TTL_S = 5 * 60
OTP_ATTEMPTS = 5
OTP_SENDS_PER_HOUR = 5


def sign(secret: str, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> str:
    msg = "\n".join([method.upper(), path, timestamp, nonce, hashlib.sha256(body).hexdigest()])
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def device_secret(server_key: str, device_id: str) -> str:
    return hmac.new(server_key.encode(), f"device:{device_id}".encode(), hashlib.sha256).hexdigest()


def code_hash(server_key: str, phone: str, code: str) -> str:
    return hmac.new(server_key.encode(), f"otp:{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def new_otp() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


class Nonces:
    """Nonces seen inside the clock window. ponytail: per process; move to the database or Redis
    before running more than one worker."""

    def __init__(self) -> None:
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def fresh(self, nonce: str, now: float) -> bool:
        with self._lock:
            if len(self._seen) > 10_000:
                self._seen = {n: t for n, t in self._seen.items() if t > now - 2 * MAX_SKEW_S}
            if nonce in self._seen:
                return False
            self._seen[nonce] = now
            return True


def check(server_key: str, nonces: Nonces, method: str, path: str, headers, body: bytes) -> str | None:
    """The device id when the request is signed correctly, else None."""
    device, ts, nonce, sig = (headers.get(h) for h in ("x-ps-device", "x-ps-timestamp", "x-ps-nonce", "x-ps-signature"))
    if not (device and ts and nonce and sig) or len(device) > 32 or len(nonce) > 64:
        return None
    try:
        skew = abs(time.time() - int(ts))
    except ValueError:
        return None
    if skew > MAX_SKEW_S:
        return None
    want = sign(device_secret(server_key, device), method, path, ts, nonce, body)
    if not hmac.compare_digest(want, sig) or not nonces.fresh(nonce, time.time()):
        return None
    return device
