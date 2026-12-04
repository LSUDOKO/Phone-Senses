"""Kin Verify: ask the real person, on the number already saved for them, whether it is really them.

States: ``pending`` -> ``confirmed`` | ``denied`` | ``expired``. Colours, and the rule behind them:

- **red** only for an explicit "No, it's not me" from the saved number;
- **amber** for no reply, an unclear reply, or no reply in time. Silence never makes anyone a
  scammer: a real son may simply be driving;
- **green** for an explicit yes with the check code.

A late reply still counts (expired -> confirmed or denied). A later explicit no overrides a yes (safer);
nothing overrides a no: after a denial, start a new check.
"""
from __future__ import annotations

import re
import secrets
from typing import Iterable

from . import say

STATES = ("pending", "confirmed", "denied", "expired")
COLOUR = {"pending": "amber", "expired": "amber", "confirmed": "green", "denied": "red"}
TTL_S = 30 * 60
NEXT = {("pending", "yes"): "confirmed", ("pending", "no"): "denied", ("pending", "timeout"): "expired",
        ("expired", "yes"): "confirmed", ("expired", "no"): "denied", ("confirmed", "no"): "denied"}

YES = {"YES", "Y", "YEAH", "YEP", "HAAN", "HAN", "HA", "HAA", "JI", "HANJI", "हाँ", "हां", "हा", "जी"}
NO = {"NO", "N", "NOPE", "NAHI", "NAHIN", "NAI", "NA", "नहीं", "नही", "ना"}
# A denial is a bare "no" ("No", "Nahi.", "No no") or one of these phrases. "No problem, it's me" and
# "Nahi yaar, main hi hoon" start with a no-word but confirm, so a leading no-word alone is not enough.
NOT_ME = re.compile(r"\b(?:not|wasn'?t|isn'?t)\s+me\b|\bmain\s+nahi(?:n)?\s+(?:hu|hoon|hun|tha)\b|"
                    r"\bmaine\s+nahi(?:n)?\b|मैं\s+नहीं\s+(?:हूँ|हूं|हु|था)|मैंने\s+नहीं", re.IGNORECASE)
PUNCT = ".,!?;:'\"()[]-।"
LETTERS = "ACDEFHJKMNPRTWXY"      # letters only (no look-alikes), so OTP masking never hides a check code


def new_code(length: int = 4) -> str:
    return "".join(secrets.choice(LETTERS) for _ in range(length))


def step(state: str, event: str) -> str:
    """One transition. Events: 'yes', 'no', 'timeout'; anything else (an unclear reply) changes nothing."""
    return NEXT.get((state, event), state)


def read_reply(text: str, code: str) -> str:
    """'yes', 'no' or 'unclear'. Strict both ways, because each answer turns a screen green or red."""
    tokens = [t.strip(PUNCT) for t in (text or "").upper().split()]
    tokens = [t for t in tokens if t]
    if not tokens:
        return "unclear"
    has_yes = any(t in YES for t in tokens)
    has_code = bool(code) and code.upper() in tokens
    says_no = all(t in NO for t in tokens) or bool(NOT_ME.search(text))
    if says_no and not has_yes and not has_code:     # someone denying has no reason to type the code
        return "no"
    if has_yes and has_code and not says_no:
        return "yes"
    return "unclear"


def replay(replies: Iterable[tuple[int, str]], code: str, started: int, now: int, ttl_s: int = TTL_S) -> dict:
    """The state of one check from the replies received from the saved number: [(epoch, text)].
    Replies from before the check (minus a minute of clock slack) are ignored."""
    state, unclear = "pending", False
    for ts, text in sorted(replies, key=lambda r: r[0]):
        if ts < started - 60:
            continue
        event = read_reply(text, code)
        unclear = unclear or event == "unclear"
        state = step(state, event)
    if now - started > ttl_s:
        state = step(state, "timeout")
    return {"state": state, "colour": COLOUR[state], "unclear_reply": unclear and COLOUR[state] == "amber"}


def card(result: dict, name: str, lang: str = "en") -> dict:
    """What the screen shows: the colour, one headline, and a hint when there is one."""
    state = result["state"]
    hint = ("verify.unclear_hint" if result.get("unclear_reply") else
            "verify.expired_hint" if state == "expired" else None)
    return {"state": state, "colour": COLOUR[state], "headline": say(f"verify.{state}", lang, name=name),
            "hint": say(hint, lang, name=name) if hint else None}
