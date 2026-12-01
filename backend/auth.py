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
from collections import deque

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
    if not hmac.compare_digest(want.encode(), sig.encode("utf-8", "replace")) or not nonces.fresh(nonce, time.time()):
        return None
    return device


# --- pilot invite codes ---------------------------------------------------------------------------------------
# 12 characters from 21 that can't be confused when read aloud or typed (no 0/O, 1/I/L, 2/Z, 5/S, 6/G, 8/B, U/V):
# 21^12 ~ 2^52.7. Shown as ACDE-FHJK-MNPQ; dashes, spaces and case are ignored when typed.
INVITE_ALPHABET = "ACDEFHJKMNPQRTWXY3479"
INVITE_LENGTH = 12


def new_invite() -> str:
    raw = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LENGTH))
    return "-".join(raw[i:i + 4] for i in range(0, INVITE_LENGTH, 4))


def normalize_invite(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def invite_hash(server_key: str, code: str) -> str:
    """Keyed: a stolen database alone can't be used to test guesses offline."""
    return hmac.new(server_key.encode(), f"invite:{normalize_invite(code)}".encode(), hashlib.sha256).hexdigest()


class Throttle:
    """Failed sign-in attempts per client and overall, in a sliding window. ponytail: in memory, per process
    (Render free runs one instance; a restart clears it). Move to the database before running several."""

    def __init__(self, per_client: int = 10, overall: int = 200, window_s: int = 15 * 60) -> None:
        self.per_client, self.overall, self.window_s = per_client, overall, window_s
        self._fails: dict[str, deque] = {}
        self._all: deque = deque()
        self._lock = threading.Lock()

    def _trim(self, q: deque, now: float) -> deque:
        while q and q[0] <= now - self.window_s:
            q.popleft()
        return q

    def blocked(self, client: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            return (len(self._trim(self._fails.get(client, deque()), now)) >= self.per_client
                    or len(self._trim(self._all, now)) >= self.overall)

    def fail(self, client: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            if len(self._fails) > 10_000:
                self._fails = {k: q for k, q in self._fails.items() if self._trim(q, now)}
            self._fails.setdefault(client, deque()).append(now)
            self._all.append(now)


# --- optional Google sign-in -----------------------------------------------------------------------------------
GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


class GoogleVerifier:
    """Checks a Google ID token from the app (Android Credential Manager): RS256 signature against Google's
    published keys, audience = our web client ID, issuer, expiry. Returns Google's stable account id ('sub');
    nothing else from the token (email, name, photo) is kept."""

    def __init__(self, client_ids: list[str], jwks_client=None) -> None:
        import jwt
        self.client_ids = client_ids
        self.jwks = jwks_client or jwt.PyJWKClient(GOOGLE_CERTS, cache_keys=True, lifespan=3600)

    def __call__(self, token: str) -> str | None:
        import jwt
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.client_ids, issuer=GOOGLE_ISSUERS,
                                options={"require": ["exp", "iat", "sub", "aud", "iss"]}, leeway=60)
        except Exception:                 # bad signature, wrong audience or issuer, expired, unreachable keys
            return None
        sub = str(claims.get("sub") or "")
        return sub if 0 < len(sub) <= 64 else None
