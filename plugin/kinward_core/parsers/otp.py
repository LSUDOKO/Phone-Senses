"""Detect and mask one-time codes (OTPs) in text.

A 4 to 8 digit number (also written "482 913", "482-913" or "4 8 2 9 1 3") is treated as an OTP
when an OTP-style keyword (OTP, code, verification, passcode, PIN, log in, or the Hindi ओटीपी,
कोड, पासवर्ड ...) appears near it. Amounts (Rs 1250), dates (08/11/26), times, account fragments
(XX1111) and long numbers (order or phone numbers) are left alone. When in doubt we mask: hiding
a harmless number is better than showing a real code.
"""
from __future__ import annotations

import re
from typing import Any

MASK = "[OTP hidden]"

KEYWORDS = re.compile(
    r"\b(otp|one[\s-]?time|passcode|pass\s?code|verification|verify|code|pin|2fa|"
    r"security\s+key|login\s+key|auth(?:entication)?|log\s?-?in|sign\s?-?in)\b"
    # Indian scripts: words end in vowel signs that are not \w, so \b cannot frame them. "OTP" and "code"
    # as written in Devanagari (Hindi, Marathi), Bengali, Tamil, Telugu, Gujarati, Kannada and Malayalam.
    r"|ओटीपी|कोड|पासवर्ड|सत्यापन|पिन|ওটিপি|কোড|ஓடிபி|கடவுச்சொல்|குறியீடு|ఓటీపీ|కోడ్|ઓટીપી|ಒಟಿಪಿ|ഒടിപി",
    re.IGNORECASE,
)
# A standalone code (not glued to letters or other digits): 4-8 digits, "482 913"/"482-913", or "4 8 2 9 1 3".
CANDIDATE = re.compile(r"(?<![\w])(\d{4,8}|\d{3}[ -]\d{3}|\d(?: \d){3,7})(?![\w])")
CURRENCY_BEFORE = re.compile(r"(rs\.?|inr|₹|\$|usd|amount|amt)\s*$", re.IGNORECASE)
# Numbers that sit next to OTP words but are not codes: an account or card's last digits, a postal PIN
# code, a year after a month ("30 Nov 2026").
ACCOUNT_BEFORE = re.compile(r"(?:ending(?:\s+with)?|a/?c(?:\s*no\.?)?|acct|account(?:\s*no\.?)?|card(?:\s*no\.?)?)"
                            r"\s*[:#.]?\s*$", re.IGNORECASE)
POSTAL_BEFORE = re.compile(r"(?:pin\s?code|pincode|postal\s+code|zip(?:\s+code)?)\s*[:#.]?\s*$", re.IGNORECASE)
POSTAL_WORD = re.compile(r"(?:pincode|postal\s+code|zip(?:\s+code)?)\s*[:#.]?\s*$", re.IGNORECASE)
ADDRESS_NEAR = re.compile(r"\b(?:deliver\w*|address|ship\w*|courier|parcel|area|city|district|state|serviceable|location|road|nagar)\b", re.IGNORECASE)
MONTH_BEFORE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s*$", re.IGNORECASE)
WINDOW = 60


def _is_otp_at(text: str, start: int, end: int) -> bool:
    before, after = text[max(0, start - WINDOW):start], text[end:end + WINDOW]
    if not (KEYWORDS.search(before) or KEYWORDS.search(after)):
        return False
    if CURRENCY_BEFORE.search(text[max(0, start - 8):start]):
        return False
    before = text[max(0, start - 20):start]
    digits = re.sub(r"\D", "", text[start:end])
    if len(digits) == 4 and ACCOUNT_BEFORE.search(before):
        return False
    # A 6-digit Indian postal code. "PIN code" alone is ambiguous, so it needs address words nearby: when in
    # doubt the number is masked.
    if len(digits) == 6 and POSTAL_BEFORE.search(before) and (
            POSTAL_WORD.search(before) or ADDRESS_NEAR.search(text[max(0, start - WINDOW):end + WINDOW])):
        return False
    if len(digits) == 4 and digits[:2] in ("19", "20") and MONTH_BEFORE.search(before):
        return False
    prev_c = text[start - 1] if start > 0 else ""
    next2 = text[end:end + 2]
    # Part of a date, time, decimal or grouped number: 08/11, 14:02, 1,250.50, 1800-000-0001
    if prev_c in "/:.,-" and start > 1 and text[start - 2].isdigit():
        return False
    if len(next2) == 2 and next2[0] in "/:.,-" and next2[1].isdigit():
        return False
    return True


def find_otps(text: str) -> list[str]:
    """Return the OTP-like codes found in ``text`` (in order)."""
    if not text:
        return []
    return [re.sub(r"\D", "", m.group(1)) for m in CANDIDATE.finditer(text)
            if _is_otp_at(text, m.start(1), m.end(1))]


def mask_text(text: str) -> str:
    """Replace every OTP-like code in ``text`` with ``[OTP hidden]``."""
    if not text or not isinstance(text, str):
        return text
    out, last = [], 0
    for m in CANDIDATE.finditer(text):
        if _is_otp_at(text, m.start(1), m.end(1)):
            out.append(text[last:m.start(1)])
            out.append(MASK)
            last = m.end(1)
    out.append(text[last:])
    return "".join(out)


def mask_obj(obj: Any) -> Any:
    """Mask OTPs in every string inside a JSON-like structure (dicts, lists, strings)."""
    if isinstance(obj, str):
        return mask_text(obj)
    if isinstance(obj, list):
        return [mask_obj(v) for v in obj]
    if isinstance(obj, dict):
        return {k: mask_obj(v) for k, v in obj.items()}
    return obj


if __name__ == "__main__":
    assert mask_text("Your OTP is 482913. Do not share.") == "Your OTP is [OTP hidden]. Do not share."
    assert mask_text("Rs.1250 debited on 08/11/26") == "Rs.1250 debited on 08/11/26"
    assert mask_text("Your OTP is 4 8 2 9 1 3") == "Your OTP is [OTP hidden]"
    assert mask_text("आपका ओटीपी 482913 है") == "आपका ओटीपी [OTP hidden] है"
    assert find_otps("code 482-913") == ["482913"]
    print("otp ok")
