"""The gate in front of every tool call: approvals, your rules, Countersign and receipts.

``pre_tool_call`` fires before EVERY tool Hermes runs (built-in and other plugins' tools too):

1. **Your rules** (the ``rules`` setting, plain words, see gate.py) can ``block`` a call, or ``ask``.
2. **Phone Senses' own risky tools** always ask: sending, calling, photos, OTP reveal, removing a
   watch rule; and in some modes (``CONDITIONAL``): reading the clipboard, an identity-check SMS,
   texting the guardian, marking an alert as a false alarm.
3. **Asking** returns ``{"action": "approve", ...}``, so Hermes shows its own approval prompt (once /
   session / always / deny; fails closed when nobody answers). With **Countersign** on, the approval
   happens instead on the phone's fingerprint prompt, a separate device an agent on this computer
   cannot answer for you; a failure, cancel or timeout blocks the call.
4. Every decision, and then what actually ran (``post_tool_call``), goes into hash-chained **receipts**
   without message text.

There is no auto-approve path in this plugin. The hook never raises (Hermes would block every tool).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import time
from typing import Any, Callable

from . import client, gate, storage

log = logging.getLogger("phone_senses")

NEEDS_APPROVAL = frozenset({"phone_sms_send", "phone_call", "phone_photo", "phone_otp_reveal", "phone_watch_remove"})
COUNTERSIGN_SECONDS = 22          # Hermes gives a pre_tool_call hook 30 s before it fails closed
PHONE_PROMPT_MAX = 200            # the longest text the helper puts on the fingerprint prompt
GUARDIAN_KEY = "phone_guardian_alert"


def _flag(args: dict, key: str) -> bool:
    value = args.get(key)
    return value.strip().lower() in ("1", "true", "yes", "on") if isinstance(value, str) else bool(value)


# tool -> (needs approval for these args?, rule_key). A shared rule_key lets "always" cover cron runs.
CONDITIONAL: dict[str, tuple[Callable[[dict], bool], str]] = {
    "phone_clipboard": (lambda a: str(a.get("action") or "get").lower() == "get", "phone_clipboard_read"),
    "phone_verify": (lambda a: str(a.get("action") or "start").lower() == "start", "phone_verify"),
    "phone_scam_guard": (lambda a: _flag(a, "notify_guardian"), GUARDIAN_KEY),
    "phone_watch_check": (lambda a: _flag(a, "notify_guardian"), GUARDIAN_KEY),
    "phone_incident_mark": (lambda a: str(a.get("verdict") or "").lower() == "false_alarm", "phone_mark_safe"),
}


def summary(tool_name: str, args: dict) -> str:
    """Human-readable description of exactly what the tool call will do (shown in the prompt)."""
    if tool_name == "phone_sms_send":
        to, text = str(args.get("to") or "").strip(), str(args.get("text") or "")
        return f'Send SMS from your phone to {to or "(no recipient)"} ({len(text)} chars): "{text}"'
    if tool_name == "phone_call":
        return f"Place a phone call from your SIM to {str(args.get('to') or '').strip() or '(no number)'}"
    if tool_name == "phone_photo":
        return f"Take a photo with the phone's {args.get('camera') or 'back'} camera and show it to the assistant"
    if tool_name == "phone_otp_reveal":
        purpose = str(args.get("purpose") or "").strip()
        return ("Reveal the latest one-time code (OTP) from your phone to the assistant"
                + (f", to: {purpose}" if purpose else " (no purpose given)"))
    if tool_name == "phone_watch_remove":
        return f"Remove Phone Senses watch rule #{args.get('id')} (a scam_guard rule is your automatic scam protection)"
    if tool_name == "phone_clipboard":
        return "Read your phone's clipboard and show it to the assistant (it may hold a password you copied)"
    if tool_name == "phone_verify":
        return (f'Send an identity-check SMS from your SIM to the saved number of "{args.get("who") or "?"}", '
                "asking them to reply YES with a code if they are really the person contacting you")
    if tool_name in ("phone_scam_guard", "phone_watch_check"):
        return ("If a scam in progress is found, text your guardian (from the Phone Senses settings) from your SIM: "
                "the alert level and signals only, never message text or codes")
    if tool_name == "phone_incident_mark":
        return ("Mark the latest scam alert as a false alarm: the same pattern will need more evidence next time, "
                "and the callers in it will count as known")
    bits = [f"Run {tool_name}"]
    if (amts := gate.amounts(args)):
        bits.append(f"amount {max(amts):,.2f}")
    if (who := gate.payee(args)):
        bits.append(f"to {who}")
    return ", ".join(bits)


def receipt_what(tool_name: str, args: dict) -> str:
    """What happened, for the receipt: never message text, clipboard text or codes."""
    if tool_name == "phone_sms_send":
        return f"SMS to {str(args.get('to') or '').strip()} ({len(str(args.get('text') or ''))} chars)"
    if tool_name == "phone_otp_reveal":
        return f"OTP revealed for: {str(args.get('purpose') or 'no purpose given')[:80]}"
    if tool_name == "phone_clipboard":
        return "Clipboard read"
    if tool_name == "phone_verify":
        return f"Identity-check SMS to the saved contact {str(args.get('who') or '?')[:40]}"
    if tool_name in ("phone_scam_guard", "phone_watch_check"):
        return "Guardian alert allowed if a scam is found"
    return summary(tool_name, args)   # calls, photos, rule removal, other tools: no free text in these


def needs_approval(tool_name: str, args: dict) -> str | None:
    """The rule_key when this Phone Senses call needs the user's approval, else None."""
    if tool_name in NEEDS_APPROVAL:
        return tool_name
    rule = CONDITIONAL.get(tool_name)
    return rule[1] if rule and rule[0](args) else None


def _setting_bool(key: str, default: bool) -> bool:
    value = client.setting(key, default)
    return value.strip().lower() in ("1", "true", "yes", "on") if isinstance(value, str) else bool(value)


def user_rules() -> tuple[list[dict], list[str]]:
    raw = client.setting("rules", []) or []
    if isinstance(raw, str):
        raw = [r for r in raw.replace(";", "\n").splitlines() if r.strip()]
    return gate.parse_rules(list(raw))


def _known_payees() -> set[str]:
    now = int(time.time())
    return {str(t["counterparty"]).lower() for t in storage.transactions(now - 365 * 86400, now + 1, "debit")
            if t.get("counterparty")}


def _now() -> dt.datetime:
    off = client.phone_tz_offset()
    return dt.datetime.now(dt.timezone(dt.timedelta(seconds=off)) if off is not None else None)


def countersign(what: str) -> tuple[bool, str]:
    """Ask for the fingerprint on the phone. (approved, reason if not)."""
    try:
        data = client.get_client().post("/v1/fingerprint", {"reason": what, "seconds": COUNTERSIGN_SECONDS - 2},
                                        timeout=COUNTERSIGN_SECONDS)
    except client.PhoneError as exc:
        return False, f"the phone could not take the fingerprint check ({exc.code})"
    if isinstance(data, dict) and data.get("ok"):
        return True, ""
    return False, "the fingerprint check on the phone was cancelled or failed"


# Calls the gate acted on, waiting for post_tool_call to record what actually ran.
_pending: dict[str, dict] = {}


def _key(tool_name: str, args: dict, task_id: str) -> str:
    return f"{task_id}|{tool_name}|{json.dumps(args, sort_keys=True, default=str)[:2000]}"


def _receipt(record: dict) -> None:
    try:
        storage.add_receipt(record)
    except Exception as exc:   # no storage (e.g. outside Hermes): the decision itself still stands
        log.warning("phone-senses: could not write a receipt: %s", type(exc).__name__)


def _decide(tool_name: str, args: dict, task_id: str) -> dict | None:
    key = needs_approval(tool_name, args)
    rules, _ = user_rules()
    hit = None
    if rules:
        cats = gate.categories(tool_name)
        needs_payees = any(r["new_payee"] for r in rules) and "money" in cats
        hit = gate.evaluate(rules, tool_name, args, _now(), _known_payees() if needs_payees else None)
    if hit is None and key is None:
        return None
    base = {"tool": tool_name, "what": receipt_what(tool_name, args), "session": str(task_id or "")[:40]}
    if (amts := gate.amounts(args)):
        base["amount"] = max(amts)
    if hit and hit["action"] == "block":
        _receipt({**base, "decision": "blocked_by_rule", "rule": hit["rule"]})
        return {"action": "block",
                "message": f"Blocked by your Phone Senses rule \"{hit['rule']}\": {hit['reason']}. Nothing was done. "
                           "Only the user can change rules, in the Phone Senses settings."}
    message = summary(tool_name, args) + (f"\nYour rule: {hit['reason']}" if hit else "")
    if hit:
        base["rule"] = hit["rule"]
    if _setting_bool("countersign", False) and key != GUARDIAN_KEY:
        if len(message) > PHONE_PROMPT_MAX:   # a cut-off prompt would approve words the user never saw
            _receipt({**base, "decision": "refused_on_phone"})
            return {"action": "block",
                    "message": f"Not sent: this is too long to show in full on the phone's fingerprint prompt "
                               f"({len(message)} of at most {PHONE_PROMPT_MAX} characters, with the description). "
                               "Nothing was done. Send it as shorter messages, each approved on its own."}
        ok, why = countersign(message)
        _receipt({**base, "decision": "countersigned" if ok else "refused_on_phone"})
        if not ok:
            return {"action": "block", "message": f"Not approved on the phone: {why}. Nothing was done."}
        _pending[_key(tool_name, args, task_id)] = base
        return None
    _receipt({**base, "decision": "asked"})
    _pending[_key(tool_name, args, task_id)] = base
    return {"action": "approve", "message": message,
            "rule_key": key or f"phone_rule:{tool_name}:{hit['rule'] if hit else ''}"[:120]}


def on_pre_tool_call(tool_name: str = "", args: dict | None = None, task_id: str = "", **kwargs: Any):
    args = args if isinstance(args, dict) else {}
    try:
        if len(_pending) > 500:
            _pending.clear()
        return _decide(tool_name, args, task_id)
    except Exception as exc:   # never break Hermes; risky calls fall back to asking the human
        log.warning("phone-senses: gate error on %s: %s", tool_name, type(exc).__name__)
        if needs_approval(tool_name, args) or gate.categories(tool_name):
            return {"action": "approve", "message": summary(tool_name, args) +
                    "\n(Phone Senses could not check your rules, so it asks you.)", "rule_key": None}
        return None


def on_post_tool_call(tool_name: str = "", args: dict | None = None, result: Any = "", task_id: str = "",
                      **kwargs: Any) -> None:
    """Receipt for what actually ran after the gate let it through."""
    try:
        base = _pending.pop(_key(tool_name, args if isinstance(args, dict) else {}, task_id), None)
        if base is None:
            return
        try:
            data = json.loads(result) if isinstance(result, str) else result
            ok = bool(data.get("ok", "error" not in data)) if isinstance(data, dict) else True
        except ValueError:
            ok = True
        _receipt({**base, "decision": "done" if ok else "failed"})
    except Exception as exc:
        log.warning("phone-senses: receipt error on %s: %s", tool_name, type(exc).__name__)
