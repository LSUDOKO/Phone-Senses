"""Pause rules: when to stop a payment for a moment and call family first.

A pause is cheap (a minute) and a scam payment is not, so any one reason pauses; two or more make it
``danger``. The thresholds are hand-set, not learned from data.
"""
from __future__ import annotations

import datetime as dt
import statistics
from typing import Iterable

from .decision import Decision, reason_code
from .parsers import scam

NIGHT = (23, 6)                       # 11 pm to 6 am, the phone's local time
FRESH_COLLECT_S = 15 * 60             # a collect request this recent is part of the same story
NO_HISTORY_PAISE = 10_000 * 100       # with no payment history, Rs 10,000 counts as unusual
UNUSUAL_FLOOR_PAISE = 2_000 * 100     # never call a payment under Rs 2,000 unusual
URGENT = {"urgency", "police_authority_threat", "keeps_you_isolated_secret", "electricity_disconnection",
          "hindi_account_kyc_threat", "hindi_electricity_cut_threat"}


def _unusual(amount_paise: int, past_paise: list[int]) -> bool:
    # ponytail: 3 x median of past payments; a per-payee or per-weekday baseline when there is data for it
    if len(past_paise) < 3:
        return amount_paise >= NO_HISTORY_PAISE
    return amount_paise >= UNUSUAL_FLOOR_PAISE and amount_paise > 3 * statistics.median(past_paise)


def _urgent(text: str) -> bool:
    return any(reason_code(r) in URGENT for r in scam.score(text)["reasons"])


def check_payment(amount_paise: int, payee: str | None, now: dt.datetime, *, known_payees: Iterable[str] = (),
                  past_amounts_paise: Iterable[int] = (), recent_texts: Iterable[str] = (),
                  collect_request_at: int | None = None) -> Decision:
    """Should this payment pause? ``now`` must carry the phone's time zone (a naive time once made a live
    scam read as 'clear', see SECURITY_FIXES.md #2)."""
    if now.tzinfo is None:
        raise ValueError("now must be time-zone aware")
    reasons = []
    if (payee or "").strip().lower() not in {p.strip().lower() for p in known_payees}:
        reasons.append("new_payee")
    if _unusual(int(amount_paise), [int(a) for a in past_amounts_paise]):
        reasons.append("unusual_amount")
    if now.hour >= NIGHT[0] or now.hour < NIGHT[1]:
        reasons.append("night_time")
    if any(_urgent(t) for t in recent_texts):
        reasons.append("urgent_language")
    if collect_request_at is not None and 0 <= now.timestamp() - collect_request_at <= FRESH_COLLECT_S:
        reasons.append("fresh_collect_request")
    if not reasons:
        return Decision("safe", (), 0.7, "nothing_to_do")
    return Decision("danger" if len(reasons) > 1 else "caution", tuple(reasons), 0.8 if len(reasons) > 1 else 0.7,
                    "pause")
