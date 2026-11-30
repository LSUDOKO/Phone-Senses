"""Sign-in codes by SMS, behind one small interface so a real provider can plug in.

Indian SMS needs DLT registration (entity, sender ID and the exact message template) before any
provider will deliver it; see backend/README.md. The message ends with the app's SMS Retriever hash, so the
Android app reads the code itself without the READ_SMS permission.
"""
from __future__ import annotations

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


def make_provider(name: str) -> OtpProvider:
    if name == "dev":
        return DevOtpProvider()
    raise ValueError(f"unknown OTP provider {name!r}: add MSG91 or Firebase here")


def sms_text(code: str, app_hash: str) -> str:
    """Under 140 bytes, as the SMS Retriever API requires."""
    return f"{code} is your Phone Senses code. Don't share it with anyone.\n{app_hash}".strip()
