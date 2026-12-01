"""Sign-in codes by SMS, behind one small interface so a real provider can plug in.

Indian SMS needs DLT registration (entity, sender ID and the exact message template) before any
provider will deliver it; see backend/README.md. The message ends with the app's SMS Retriever hash, so the
Android app reads the code itself without the READ_SMS permission.
"""
from __future__ import annotations

import json
import os
from typing import Protocol


class OtpProvider(Protocol):
    def send(self, phone: str, text: str) -> None: ...


class DevOtpProvider:
    """Dev and tests only: keeps messages in memory and sends nothing. Refused when ENV=prod."""

    def __init__(self) -> None:
        self.outbox: list[tuple[str, str]] = []

    def send(self, phone: str, text: str) -> None:
        self.outbox.append((phone, text))
        del self.outbox[:-50]


class FileOtpProvider:
    """Dev and staging only (refused in prod): stands in for the SMS network. Each message is appended to a
    private file (mode 600) that only the test harness reads, to deliver it to an emulator as a real SMS
    (`adb emu sms send`), so the SMS Retriever path is tested end to end. It is not a log."""

    def __init__(self, path: str) -> None:
        self.path = path

    def send(self, phone: str, text: str) -> None:
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps({"to": phone, "text": text}) + "\n")


def make_provider(name: str, path: str = "") -> OtpProvider | None:
    if name == "none":                       # SMS sign-in switched off (the pilot uses invite codes)
        return None
    if name == "dev":
        return DevOtpProvider()
    if name == "file":
        return FileOtpProvider(path)
    raise ValueError(f"unknown OTP provider {name!r}: add MSG91 or Firebase here")


def sms_text(code: str, app_hash: str) -> str:
    """Under 140 bytes, as the SMS Retriever API requires."""
    return f"{code} is your Phone Senses code. Don't share it with anyone.\n{app_hash}".strip()
