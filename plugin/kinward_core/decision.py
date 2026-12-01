"""Typed decisions, the cascade rule, and "Check anything".

Every check ends in a ``Decision``: a verdict a person can act on (safe, caution, danger, unsure), the
reasons as stable codes (``say("reason.<code>")`` gives the sentence), how sure the rules are, and one
suggested action. Confidence is the strength of hand-set rules, not a measured probability: there is
no labelled data yet to calibrate it.

The cascade rule: act when confident, escalate when unsure. Cheap on-device checks run first; a later,
costlier step (the server, then a family member) runs only when every earlier one was unsure.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable

from . import say
from .parsers import otp, scam
from .tripwire import COLLECT

VERDICTS = ("safe", "caution", "danger", "unsure")
ACTIONS = ("nothing_to_do", "be_careful", "do_not_pay", "ask_family", "keep_watching", "verify_first",
           "pause_and_call_family", "recover", "pause")
MIN_CONFIDENCE = 0.7
# Notes the scorers add that LOWER a score (scam_cn): never shown to a person as a reason for alarm.
NOT_RISK = {"official_domain_25", "advisory", "public_service_advisory_not_a_scam"}


@dataclass(frozen=True)
class Decision:
    verdict: str
    reasons: tuple[str, ...] = ()
    confidence: float = 0.0
    suggested_action: str = "ask_family"

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS or self.suggested_action not in ACTIONS or not 0 <= self.confidence <= 1:
            raise ValueError(f"bad decision: {self}")

    def to_dict(self) -> dict:
        return {"verdict": self.verdict, "reasons": list(self.reasons), "confidence": self.confidence,
                "suggested_action": self.suggested_action}


def _reason(code: str, lang: str) -> str:
    """A reason in plain words. Rule sets without their own sentences in every language (the Chinese rules,
    scam_cn) fall back to a general one rather than failing."""
    try:
        return say(f"reason.{code}", lang)
    except KeyError:
        return say("reason.other", lang)


def explain(d: Decision, lang: str = "en") -> dict:
    """The decision in plain words: one headline, the reasons, one action."""
    reasons = list(dict.fromkeys(_reason(r, lang) for r in d.reasons))
    return {"headline": say(f"verdict.{d.verdict}", lang), "reasons": reasons,
            "action": say(f"action.{d.suggested_action}", lang)}


Step = Decision | Callable[[], "Decision | None"] | None


def cascade(steps: Iterable[Step], min_confidence: float = MIN_CONFIDENCE) -> Decision:
    """The first confident decision wins. Callables run only when reached, so a server check or a family
    question happens only after the cheaper steps were unsure. A step that cannot run returns None."""
    reasons: list[str] = []
    best = 0.0
    for step in steps:
        d = step() if callable(step) else step
        if d is None:
            continue
        if d.verdict != "unsure" and d.confidence >= min_confidence:
            return d
        reasons += [r for r in d.reasons if r not in reasons]
        best = max(best, d.confidence)
    return Decision("unsure", tuple(reasons), best, "ask_family")


def reason_code(reason: str) -> str:
    """'urgency: ...' / 'Hindi: asks for OTP: ...' / 'link shortener: bit.ly' -> 'urgency' / 'hindi_asks_for_otp' /
    'link_shortener'. Rule names may contain a colon, the quoted text after them too."""
    name = next((n for n, _, _ in scam.RULES if reason == n or reason.startswith(n + ":")), reason.split(":")[0])
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def check_text(text: str) -> Decision:
    """Check anything: a message, a link, or the text read from a screenshot. On-device rules only."""
    text = (text or "").strip()
    if not text:
        return Decision("unsure", ("empty",), 0.0, "ask_family")
    risk = scam.score(text)
    codes = [c for c in dict.fromkeys(reason_code(r) for r in risk["reasons"]) if c not in NOT_RISK]
    if COLLECT.search(text):
        codes.append("collect_request")
    if otp.find_otps(text):
        codes.append("has_otp")
    if risk["level"] == "high":
        return Decision("danger", tuple(codes), round(min(0.95, 0.45 + risk["score"] / 200), 2), "do_not_pay")
    if risk["level"] == "medium" or "collect_request" in codes or "has_otp" in codes:
        return Decision("caution", tuple(codes), 0.7, "be_careful")
    # Nothing matched, but a link or a number can hide what the rules cannot see: escalate.
    if scam.URL.search(text):
        codes.append("has_link")
    if re.search(r"\+?\d[\d\s-]{8,14}\d", text):
        codes.append("has_number")
    if codes:
        return Decision("unsure", tuple(codes), 0.4, "ask_family")
    return Decision("safe", (), 0.7, "nothing_to_do")


TRIPWIRE_VERDICT = {"clear": "safe", "low": "safe", "watch": "unsure", "high": "danger", "critical": "danger"}
TRIPWIRE_ACTION = {"stay_quiet": "nothing_to_do", "keep_watching": "keep_watching", "verify_first": "verify_first",
                   "trusted_pause": "pause_and_call_family", "recover": "recover"}


def from_tripwire(result: dict) -> Decision:
    """A ``tripwire.assess`` result as a Decision. Reasons are the signal kinds (``reason.unknown_call``...)."""
    verdict, p = TRIPWIRE_VERDICT[result["level"]], float(result["p_scam"])
    confidence = min(0.95, 1 - p if verdict == "safe" else p)
    return Decision(verdict, tuple(result["signals"]), round(confidence, 2), TRIPWIRE_ACTION[result["action"]])
