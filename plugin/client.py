"""HTTP client for the phone helper: HMAC signing, timeouts and friendly errors.

Settings come from the plugin's ``config_schema`` (``helper_url``); the pairing secret comes from
Hermes secret storage via ``agent.secret_scope.get_secret("PHONE_SENSES_TOKEN")``. Nothing is
read at import time, so ``register()`` stays I/O-free.

The secret can be the one-line pairing code the helper prints, ``ps1|<url>|<secret>|<fingerprint>``:
it then also sets the phone's address and, for HTTPS, the certificate fingerprint to pin.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

SECRET_ENV = "PHONE_SENSES_TOKEN"
DEFAULT_URL = "http://127.0.0.1:8765"
DEFAULT_TIMEOUT = 10

HINTS = {
    "phone_unreachable": "Open Termux on the phone and run: python phone_helper/helper.py --host 0.0.0.0. "
                         "Check that helper_url matches the address it prints and that both devices are "
                         "on the same Wi-Fi or Tailscale network.",
    "not_paired": "Run 'python phone_helper/helper.py --pair' in Termux, then paste the pairing code into "
                  "the Phone Senses setting 'helper_token'. Type /phone pair for help.",
    "unauthorized": "The pairing code does not match the phone, or the clocks differ by over a minute. "
                    "Run /phone pair for help.",
    "permission_denied": "Grant the permission in Android Settings > Apps > Termux:API > Permissions "
                         "(for notifications: Settings > Notification access > Termux:API).",
    "termux_api_missing": "Install the Termux:API app from F-Droid and run 'pkg install termux-api' in Termux.",
    "timeout": "The phone took too long. A missing Android permission often causes this.",
    "rate_limited": "Too many requests to the phone. Wait a moment and try again.",
    "not_supported": "This phone does not support that feature.",
    "busy": "The phone is already speaking or ringing. Try again in a few seconds.",
    "bad_config": "Paste the whole pairing line the helper printed ('ps1|...') into the setting 'helper_token'. "
                  "Run /phone pair for help.",
}


class PhoneError(Exception):
    """A helper or network failure with a stable code and a user-facing hint."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code

    def to_result(self) -> dict:
        out = {"ok": False, "error": self.code, "message": self.message}
        if self.code in HINTS:
            out["hint"] = HINTS[self.code]
        return out


def sign(secret: str, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> str:
    """Must stay identical to ``phone_helper/helper.py:sign``."""
    msg = "\n".join([method.upper(), path, timestamp, nonce, hashlib.sha256(body).hexdigest()])
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def parse_pairing(raw: str) -> tuple[str, str | None, str | None]:
    """``ps1|url|secret|fingerprint`` -> (secret, url, fingerprint); a bare secret -> (secret, None, None)."""
    raw = (raw or "").strip()
    if not raw.startswith("ps1|"):
        return raw, None, None
    parts = raw.split("|")
    if len(parts) != 4 or not parts[2]:
        raise PhoneError("bad_config", "the pairing code looks cut off: copy the whole line the helper printed")
    fp = parts[3].strip().lower()
    return parts[2].strip(), parts[1].strip() or None, None if fp in ("", "-") else fp


_tls_cache: dict[tuple[str, str], ssl.SSLContext] = {}
_tz_offset: int | None = None   # the phone's UTC offset in seconds, from the latest helper reply


def phone_tz_offset() -> int | None:
    """UTC offset of the phone (None until a helper reply said so, or with an old helper)."""
    return _tz_offset


def _pinned_context(host: str, port: int, fp: str, timeout: float) -> ssl.SSLContext:
    """Trust exactly the certificate whose SHA-256 matches the pairing code."""
    key = (f"{host}:{port}", fp)
    if key not in _tls_cache:
        try:
            pem = ssl.get_server_certificate((host, port), timeout=timeout)
        except (OSError, ssl.SSLError) as exc:
            raise PhoneError("phone_unreachable", f"phone not reachable at https://{host}:{port} "
                                                  f"({type(exc).__name__})")
        got = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
        if not hmac.compare_digest(got, fp):
            raise PhoneError("unauthorized", "the phone's certificate does not match the pairing code: someone "
                                             "may be intercepting, or the helper was paired again")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False   # the pinned certificate is the only trust anchor
        ctx.load_verify_locations(cadata=pem)
        _tls_cache[key] = ctx
    return _tls_cache[key]


class PhoneClient:
    """Signed JSON requests to the phone helper."""

    def __init__(self, base_url: str, secret: str, timeout: float = DEFAULT_TIMEOUT,
                 opener: Callable[..., Any] = urllib.request.urlopen, fingerprint: str | None = None):
        parts = urlsplit((base_url or "").strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise PhoneError("bad_config", f"helper_url must look like {DEFAULT_URL}")
        if parts.scheme == "https" and not fingerprint:
            raise PhoneError("bad_config", "an https helper needs the pairing code with its certificate fingerprint")
        self.base_url = f"{parts.scheme}://{parts.netloc}"
        self._host, self._port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
        self.secret = secret
        self.timeout = timeout
        self.fingerprint = fingerprint
        self._open = opener

    @property
    def encrypted(self) -> bool:
        return self.fingerprint is not None

    def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None,
                timeout: float | None = None) -> Any:
        """Send a signed request and return the response ``data``; raise PhoneError on failure."""
        query = urlencode(sorted((k, str(v)) for k, v in (params or {}).items() if v is not None))
        full_path = f"{path}?{query}" if query else path
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        ts, nonce = str(int(time.time())), secrets.token_hex(16)
        headers = {
            "X-PS-Timestamp": ts, "X-PS-Nonce": nonce,
            "X-PS-Signature": sign(self.secret, method, full_path, ts, nonce, raw),
            "Content-Type": "application/json", "User-Agent": "phone-senses-plugin/0.1",
        }
        req = urllib.request.Request(self.base_url + full_path, data=raw if method == "POST" else None,
                                     headers=headers, method=method)
        kwargs: dict[str, Any] = {"timeout": timeout or self.timeout}
        if self.fingerprint:
            kwargs["context"] = _pinned_context(self._host, self._port, self.fingerprint, self.timeout)
        try:
            with self._open(req, **kwargs) as resp:
                payload = json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8") or "{}")
            except (ValueError, OSError):
                payload = {}
            raise PhoneError(payload.get("error") or "internal",
                             payload.get("message") or f"helper returned HTTP {exc.code}")
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, ssl.SSLError):   # e.g. re-paired with a new certificate: re-check next time
                _tls_cache.pop((f"{self._host}:{self._port}", self.fingerprint or ""), None)
            raise PhoneError("phone_unreachable",
                             f"phone not reachable at {self.base_url}: is Termux running and on the same "
                             f"network? ({type(reason).__name__})")
        except ValueError:
            raise PhoneError("internal", "the helper sent a response that is not JSON")
        _note_offset(payload)
        if not isinstance(payload, dict) or not payload.get("ok"):
            raise PhoneError(str(payload.get("error") or "internal"), str(payload.get("message") or ""))
        return payload.get("data")

    def get(self, path: str, params: dict | None = None, timeout: float | None = None) -> Any:
        return self.request("GET", path, params=params, timeout=timeout)

    def post(self, path: str, body: dict | None = None, timeout: float | None = None) -> Any:
        return self.request("POST", path, body=body or {}, timeout=timeout)


def _note_offset(payload: Any) -> None:
    global _tz_offset
    off = payload.get("tz_offset_s") if isinstance(payload, dict) else None
    if isinstance(off, int) and not isinstance(off, bool) and abs(off) <= 14 * 3600:
        _tz_offset = off


# ---------------------------------------------------------------------------
# Runtime wiring: set by register(); tests inject a client directly.

_ctx: Any = None
_client_override: PhoneClient | None = None


def configure(ctx: Any) -> None:
    global _ctx
    _ctx = ctx


def set_client(client: PhoneClient | None) -> None:
    """Test hook: use this client instead of building one from settings."""
    global _client_override
    _client_override = client


def setting(key: str, default: Any = None) -> Any:
    """Read a plugin setting (``plugins.entries.phone-senses.settings.<key>``)."""
    if _ctx is None:
        return default
    try:
        value = _ctx.get_config(key, default)
    except Exception:
        return default
    return default if value is None else value


def _secret() -> str | None:
    try:
        from agent.secret_scope import get_secret
    except ImportError:   # outside Hermes (unit tests inject a client instead)
        return None
    try:
        return get_secret(SECRET_ENV)
    except Exception:
        return None


def get_client() -> PhoneClient:
    """Build a client from the current settings (they can change between calls)."""
    if _client_override is not None:
        return _client_override
    secret, code_url, fp = parse_pairing(_secret() or "")
    if not secret:
        raise PhoneError("not_paired", "Phone Senses is not paired with a phone yet.")
    url = str(setting("helper_url", DEFAULT_URL) or DEFAULT_URL)
    if code_url and url.rstrip("/") == DEFAULT_URL:   # an explicit helper_url wins over the code's address
        url = code_url
    if fp and not url.startswith("https://"):
        url = "https://" + url.split("://", 1)[-1]
    return PhoneClient(url, secret, fingerprint=fp)
