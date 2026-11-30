"""Your rules, in plain words, for every tool call any agent makes in Hermes.

The ``rules`` setting is a list of short sentences only the user can edit (the model cannot), e.g.

    ask me before anything over 200
    ask before messages
    no payments after 10 pm
    no new payees between 22:00 and 07:00
    block email

Each becomes ``ask`` (Hermes's approval prompt, or the phone's fingerprint with Countersign on) or
``block``. Tools are matched by what they do, read from the words in their names: *money* (pay,
buy, checkout, transfer...), *messages* (send, reply, post, call...) and *identity* (password,
login, otp...). Amounts are read from the arguments (``amount``, ``price``... or "Rs 500", "$86").
Pure functions; the hook in approvals.py supplies the clock and the known payees.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

CATEGORIES = {
    "money": {"pay", "payment", "payments", "purchase", "buy", "checkout", "order", "transfer", "wallet", "invoice",
              "subscribe", "donate", "tip", "charge", "spend", "withdraw", "remit", "upi", "card"},
    "messages": {"send", "reply", "post", "tweet", "publish", "forward", "compose", "dm", "call", "email", "mail",
                 "sms", "message", "whatsapp", "telegram"},
    "identity": {"password", "passwords", "login", "signin", "otp", "credential", "credentials", "secret", "secrets",
                 "2fa", "totp", "reveal", "auth", "kyc"},
}
# Read-only tools never count as "messages" just because their names mention mail or SMS.
READ_ONLY = {"list", "get", "read", "search", "fetch", "check", "summary", "status", "brief", "calls", "contacts",
             "notifications", "watch", "receipts", "rules", "score", "pack", "sync", "subscriptions", "bills",
             "deliveries", "budget"}
WORDS = {"payments": "money", "payment": "money", "money": "money", "spending": "money", "purchases": "money",
         "buying": "money", "anything": "money", "payees": "money", "transfers": "money",
         "messages": "messages", "messaging": "messages", "sending": "messages", "emails": "messages",
         "texts": "messages", "calls": "messages",
         "logins": "identity", "passwords": "identity", "codes": "identity", "otps": "identity", "identity": "identity"}
AMOUNT_KEYS = re.compile(r"amount|price|total|cost|value|sum|fee|pay", re.I)
PAYEE_KEYS = re.compile(r"payee|recipient|merchant|store|vendor|seller|beneficiary|to|vpa|upi_id", re.I)
MONEY_TEXT = re.compile(r"(?:rs\.?|inr|₹|\$|usd|£|gbp|€|eur)\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.I)
TIME = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"


def _time(h: str, m: str | None, ampm: str | None) -> int | None:
    hour, minute = int(h), int(m or 0)
    if ampm:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ampm.lower() == "pm" else 0)
    return hour * 60 + minute if hour < 24 and minute < 60 else None


def parse_rule(text: str) -> dict | None:
    """One plain-words rule -> {"action", "category"|"keyword", "over", "new_payee", "window", "text"}."""
    raw = re.sub(r"\s+", " ", str(text or "").strip().rstrip(".")).lower()
    if not raw:
        return None
    window = None
    m = re.search(rf"\s+(?:between\s+{TIME}\s+and\s+{TIME}|after\s+{TIME}|at\s+night)$", raw)
    if m:
        g = m.groups()
        if g[0]:
            window = (_time(g[0], g[1], g[2]), _time(g[3], g[4], g[5]))
        elif g[6]:
            window = (_time(g[6], g[7], g[8]), 7 * 60)    # "after 10 pm" lasts until 7 am
        else:
            window = (22 * 60, 7 * 60)
        if None in window:
            return None
        raw = raw[:m.start()]
    amount = None
    m = re.search(r"\s+(?:over|above|more than)\s+(?:rs\.?|inr|₹|\$|£|€)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)$", raw)
    if m:
        amount = float(m.group(1).replace(",", ""))
        raw = raw[:m.start()]
    m = re.match(r"^(ask(?: me)?(?: before| for| about)?|block|never(?: allow| let agents)?|no|deny)\s+(.+)$", raw)
    if not m:
        return None
    action = "ask" if m.group(1).startswith("ask") else "block"
    what = re.sub(r"^(?:agents?\s+)?(?:to\s+)?", "", m.group(2)).strip()
    new_payee = False
    if what.startswith("new "):
        new_payee, what = True, what[4:]
    rule: dict[str, Any] = {"action": action, "text": str(text).strip(), "over": amount, "new_payee": new_payee,
                            "window": window}
    word = what.split()[-1] if what else ""
    if word in WORDS:
        rule["category"] = WORDS[word]
        if word == "payees":
            rule["new_payee"] = rule["new_payee"] or what.startswith("new")
    elif re.fullmatch(r"[a-z0-9_-]{2,40}", word):   # "block email", "never let agents send email"
        rule["keyword"] = word
    else:
        return None
    if word == "anything" and amount is None:
        return None   # "ask before anything" with no amount would ask for every tool
    return rule


def parse_rules(texts: list | None) -> tuple[list[dict], list[str]]:
    rules, unknown = [], []
    for t in texts or []:
        r = parse_rule(t)
        (rules.append(r) if r else unknown.append(str(t)))
    return rules, unknown


def tokens(tool_name: str) -> set[str]:
    return set(re.split(r"[_\-.:/ ]+", (tool_name or "").lower())) - {""}


def categories(tool_name: str) -> set[str]:
    toks = tokens(tool_name)
    if toks & READ_ONLY and not toks & {"send", "pay", "buy", "reveal", "transfer", "checkout"}:
        return set()
    return {cat for cat, words in CATEGORIES.items() if toks & words}


def amounts(args: Any, key: str = "") -> list[float]:
    """Money amounts in the arguments: numbers under amount-like keys, and "Rs 500" / "$86" in text."""
    out: list[float] = []
    if isinstance(args, dict):
        for k, v in args.items():
            out += amounts(v, str(k))
    elif isinstance(args, list):
        for v in args[:50]:
            out += amounts(v, key)
    elif isinstance(args, bool):
        pass
    elif isinstance(args, (int, float)) and AMOUNT_KEYS.search(key) and "limit" not in key.lower():
        out.append(float(args))
    elif isinstance(args, str):
        out += [float(m.replace(",", "")) for m in MONEY_TEXT.findall(args[:4000])]
        if AMOUNT_KEYS.search(key) and re.fullmatch(r"\s*[0-9][0-9,]*(?:\.[0-9]+)?\s*", args):
            out.append(float(args.replace(",", "")))
    return out


def payee(args: Any) -> str | None:
    if isinstance(args, dict):
        for k, v in args.items():
            if isinstance(v, str) and v.strip() and PAYEE_KEYS.fullmatch(str(k)):
                return v.strip()[:80]
    return None


def _in_window(window: tuple[int, int] | None, now: dt.datetime) -> bool:
    if window is None:
        return True
    start, end = window
    minute = now.hour * 60 + now.minute
    return start <= minute < end if start < end else minute >= start or minute < end


def evaluate(rules: list[dict], tool_name: str, args: dict, now: dt.datetime,
             known_payees: set[str] | None = None) -> dict | None:
    """The strictest matching rule as {"action": "block"|"ask", "rule", "reason"}, or None."""
    cats = categories(tool_name)
    toks = tokens(tool_name)
    found: list[dict] = []
    for r in rules:
        if "category" in r and r["category"] not in cats:
            continue
        if "keyword" in r and r["keyword"] not in toks and r["keyword"] not in (tool_name or "").lower():
            continue
        if not _in_window(r["window"], now):
            continue
        reason = r["text"]
        if r["over"] is not None:
            big = [a for a in amounts(args) if a > r["over"]]
            if not big:
                continue
            reason += f" (amount {max(big):,.2f})"
        if r["new_payee"]:
            who = payee(args)
            if not who or any(who.lower() in k or k in who.lower() for k in (known_payees or set()) if k):
                continue
            reason += f" (new payee: {who})"
        found.append({"action": r["action"], "rule": r["text"], "reason": reason})
    found.sort(key=lambda f: f["action"] != "block")
    return found[0] if found else None


if __name__ == "__main__":
    rs, bad = parse_rules(["ask me before anything over 200", "no payments after 10 pm", "block email",
                           "no new payees between 22:00 and 07:00", "ask before messages", "please be nice"])
    assert bad == ["please be nice"] and len(rs) == 5
    assert parse_rule("never let agents send email")["keyword"] == "email"
    noon, night = dt.datetime(2026, 11, 30, 12, 0), dt.datetime(2026, 11, 30, 23, 0)
    assert evaluate(rs, "shop_checkout", {"amount": 86}, noon) is None
    assert evaluate(rs, "shop_checkout", {"total": "$250"}, noon)["action"] == "ask"
    assert evaluate(rs, "shop_checkout", {"amount": 5}, night)["action"] == "block"
    assert evaluate(rs, "gmail_send_email", {}, noon)["action"] == "block"
    assert evaluate(rs, "read_file", {"amount": 9999}, night) is None
    assert evaluate(rs, "phone_sms_list", {}, night) is None
    print("gate ok")
