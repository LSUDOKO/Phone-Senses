"""WhatsApp Cloud API: the transport (real or mock), webhook signature checks and webhook parsing.

Business-initiated messages (outside the 24 h window after the person last wrote to us) must be
templates approved by Meta; see docs/WHATSAPP_TEMPLATES.md. The bot never writes first to anyone who
has not opted in.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.request
from dataclasses import dataclass
from typing import Protocol


class Transport(Protocol):
    def send_text(self, to: str, text: str) -> None: ...
    def send_template(self, to: str, name: str, lang: str, params: list[str], buttons: list[str] = ()) -> None: ...
    def fetch_media(self, media_id: str) -> bytes: ...


class MockTransport:
    """Records what would be sent. Dev, staging and tests only (refused when ENV=prod). With [path] (staging) it
    also appends each message to a private file (mode 600), so a test harness can play the family member
    without anything being exposed through the server."""

    def __init__(self, path: str = "") -> None:
        self.outbox: list[dict] = []
        self.media: dict[str, bytes] = {}
        self.path = path

    def _record(self, message: dict) -> None:
        self.outbox.append(message)
        if self.path:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(json.dumps(message) + "\n")

    def send_text(self, to: str, text: str) -> None:
        self._record({"to": to, "type": "text", "text": text})

    def send_template(self, to: str, name: str, lang: str, params: list[str], buttons: list[str] = ()) -> None:
        self._record({"to": to, "type": "template", "name": name, "lang": lang, "params": list(params),
                      "buttons": list(buttons)})

    def fetch_media(self, media_id: str) -> bytes:
        return self.media[media_id]


class CloudTransport:
    """The real Cloud API over HTTPS (standard library only)."""

    def __init__(self, token: str, phone_number_id: str, version: str, timeout: int = 15) -> None:
        self.base, self.token, self.number_id, self.timeout = f"https://graph.facebook.com/{version}", token, phone_number_id, timeout

    def _request(self, url: str, body: dict | None = None) -> bytes:
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read()

    def _send(self, to: str, message: dict) -> None:
        self._request(f"{self.base}/{self.number_id}/messages",
                      {"messaging_product": "whatsapp", "to": to.lstrip("+"), **message})

    def send_text(self, to: str, text: str) -> None:
        self._send(to, {"type": "text", "text": {"body": text, "preview_url": False}})

    def send_template(self, to: str, name: str, lang: str, params: list[str], buttons: list[str] = ()) -> None:
        components = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}]
        components += [{"type": "button", "sub_type": "quick_reply", "index": str(i),
                        "parameters": [{"type": "payload", "payload": b}]} for i, b in enumerate(buttons)]
        self._send(to, {"type": "template", "template": {"name": name, "language": {"code": lang},
                                                          "components": components}})

    def fetch_media(self, media_id: str) -> bytes:
        url = json.loads(self._request(f"{self.base}/{media_id}"))["url"]
        return self._request(url)


def signature_ok(app_secret: str, body: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256: 'sha256=' + HMAC-SHA256(app secret, raw body). No secret: nothing passes."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), header[7:].encode("utf-8", "replace"))


@dataclass(frozen=True)
class Incoming:
    id: str
    sender: str          # +E.164
    ts: int
    kind: str            # text | image | button | other
    text: str = ""
    media_id: str = ""
    payload: str = ""    # a quick-reply button's payload


def parse(payload: dict) -> list[Incoming]:
    """Messages from a webhook call; status updates and unknown shapes are skipped."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            for m in (change.get("value") or {}).get("messages") or []:
                kind, base = m.get("type"), {"id": str(m.get("id") or ""), "sender": "+" + str(m.get("from") or "").lstrip("+"),
                                             "ts": int(m.get("timestamp") or 0)}
                if not base["id"] or base["sender"] == "+":
                    continue
                if kind == "text":
                    out.append(Incoming(kind="text", text=str((m.get("text") or {}).get("body") or ""), **base))
                elif kind == "image":
                    out.append(Incoming(kind="image", media_id=str((m.get("image") or {}).get("id") or ""), **base))
                elif kind == "button":          # quick reply on a template
                    b = m.get("button") or {}
                    out.append(Incoming(kind="button", payload=str(b.get("payload") or ""), text=str(b.get("text") or ""), **base))
                elif kind == "interactive":     # reply button on a session message
                    r = (m.get("interactive") or {}).get("button_reply") or {}
                    out.append(Incoming(kind="button", payload=str(r.get("id") or ""), text=str(r.get("title") or ""), **base))
                else:
                    out.append(Incoming(kind="other", **base))
    return out
