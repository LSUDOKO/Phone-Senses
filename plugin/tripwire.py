"""Scam tripwire: spot a phone scam while it is happening, from several signals at once.

Phone frauds ("KYC update", "digital arrest", fake bank support, "Hi Mum, new number") follow a
sequence:

    unknown caller (SIM, WhatsApp or video)  ->  remote-access app, APK or Accessibility takeover
    ->  OTP SMS  ->  money leaves

No single message gives it away; the order and timing do. This module turns call-log entries,
notifications, SMS and parsed transactions into timeline events and decides, in four steps:

1. **Evidence.** Events inside the window count fully. Strong signals (a screen-sharing app, a
   sideloaded app, a scam text, a long call with a stranger) are remembered for days with a
   one-day half-life, because real scams run over days, not 30 minutes.
2. **Probability.** A small, explainable logistic score turns the evidence into P(scam). The weights
   are hand-set; the family's own verdicts on past alerts shift it (``labels``).
3. **Level.** clear / low / watch (unsure: keep watching, no alarm) / high / critical.
4. **Action** by what is at stake: stay quiet, keep watching, verify first, a trusted pause (bring in
   the guardian), or recover (money already left).

Pure functions only (no I/O); tools.py fetches the data and decides how to alert.
"""
from __future__ import annotations

import math
import re

from .parsers import otp, scam

I = re.IGNORECASE

# Apps a scammer asks the victim to install so they can watch the screen and read OTPs.
REMOTE_APPS = {
    "com.anydesk.anydeskandroid": "AnyDesk",
    "com.teamviewer.quicksupport.market": "TeamViewer QuickSupport",
    "com.teamviewer.teamviewer.market.mobile": "TeamViewer",
    "com.teamviewer.host.market": "TeamViewer Host",
    "com.carriez.flutter_hbb": "RustDesk",
    "com.sand.airdroid": "AirDroid",
    "com.sand.airdroidbiz": "AirDroid Business",
    "com.zoho.assist.agent": "Zoho Assist",
    "com.splashtop.streamer.addon.knox": "Splashtop",
    "com.rsupport.mobizen.mirroring": "Mobizen",
    "net.screenmeet.support": "ScreenMeet",
}
REMOTE_TEXT = re.compile(
    r"\b(anydesk|teamviewer|quick ?support|rustdesk|airdroid|zoho assist|splashtop|screenmeet)\b|"
    r"screen (?:is being )?shar(?:e|ed|ing)|sharing your screen|screen ?cast(?:ing)?|"
    r"start(?:ed)? (?:recording or )?casting|remote (?:access|control|support|session)|"
    r"(?:is )?(?:viewing|controlling) (?:your|this) (?:screen|device)", I)
# Sideloaded apps and Accessibility takeovers: the "Smart Meter.apk" sent on WhatsApp, or an app
# that asks to "see and control your screen" so it can read OTPs and approve payments itself.
RISKY_APP = re.compile(
    r"\.apk\b|install(?:ing)? unknown apps|unknown sources|allow from this source|"
    r"accessibility (?:service|permission|access|settings)|(?:can|wants to|will) (?:see|view) and control (?:your|the) screen|"
    r"full control (?:of|over) (?:your|this) (?:phone|device)", I)
INSTALLER_PACKAGES = {"com.google.android.packageinstaller", "com.android.packageinstaller",
                      "com.miui.packageinstaller", "com.samsung.android.packageinstaller"}
# The installer's "installed" notification, e.g. Play Store: "AnyDesk installed".
INSTALLED = re.compile(r"\binstalled\b", I)
# A UPI collect request: approving it *sends* money (the classic "enter PIN to receive" trick).
COLLECT = re.compile(r"collect request|requested (?:rs\.?|inr|₹) ?[\d,]+|has requested (?:money|a payment)|"
                     r"payment request (?:of|for)|request(?:ed)? you to pay|approve (?:the )?(?:payment )?request", I)
AMOUNT = re.compile(r"(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", I)
# A delivery OTP is meant to be read out to the courier; it is not a sign of a scam.
DELIVERY_OTP = re.compile(
    r"\b(?:share|give|tell)\b.{0,40}\b(?:delivery|courier|agent|rider|executive|partner)\b|"
    r"\bdeliver(?:y|ing)\s+(?:otp|code|pin)\b|\b(?:otp|code|pin)\b.{0,40}\b(?:to\s+receive|for\s+(?:your\s+)?delivery|"
    r"at\s+the\s+time\s+of\s+delivery|with\s+the\s+delivery)\b", I | re.S)
CHAT_PACKAGES = {"com.whatsapp", "com.whatsapp.w4b", "org.telegram.messenger", "com.google.android.apps.messaging",
                 "com.google.android.gm", "com.instagram.android", "com.discord", "com.slack"}
# Calls inside these apps never reach the SIM call log; their call notifications do reach us.
VOIP_APPS = {"com.whatsapp": "WhatsApp", "com.whatsapp.w4b": "WhatsApp Business", "org.telegram.messenger": "Telegram",
             "org.thoughtcrime.securesms": "Signal", "com.skype.raider": "Skype", "us.zoom.videomeetings": "Zoom",
             "com.google.android.apps.tachyon": "Google Meet", "com.microsoft.teams": "Teams",
             "com.imo.android.imoim": "imo", "com.viber.voip": "Viber"}
VOIP_CALL = re.compile(r"\b(ongoing|incoming|missed|calling|ringing)\b.{0,20}\b(voice|video)?\s*call\b|"
                       r"\b(voice|video) call(?:ing)?\b", I)
NUMBERISH = re.compile(r"\+?\d[\d\s\-()]{6,}\d")
LONG_CALL_SECONDS = 30          # a call this long with a stranger means they talked
MEMORY_CALL_SECONDS = 300       # a 5-minute stranger call is remembered for days
HELPLINE = "1930"
REPORT_URL = "https://cybercrime.gov.in"

# The decision engine's weights (log-odds). Hand-set and explainable; see assess().
BIAS = -5.0
WEIGHTS = {"otp": 1.0, "debit": 1.0, "collect_request": 2.0, "unknown_ring": 1.0, "unknown_call": 2.0,
           "scam_text": 2.0, "remote_access": 5.5, "risky_app": 4.5}
# Remembered for days: the *setup* of a scam. Codes, collect requests and debits count only while fresh.
STRONG = {"remote_access", "risky_app", "scam_text"}
LEVELS = ((0.9, "critical"), (0.6, "high"), (0.3, "watch"))
BIG_AMOUNT_PAISE = 10_000 * 100   # Rs 10,000: worth calling the guardian before paying


def _seconds(duration) -> int:
    """'04:12' / '1:02:03' / '252' -> seconds."""
    text = str(duration or "").strip()
    if not text:
        return 0
    try:
        parts = [int(p) for p in text.split(":")]
    except ValueError:
        return 0
    total = 0
    for p in parts:
        total = total * 60 + p
    return total


def _digits10(number: str) -> str:
    return re.sub(r"\D", "", number or "")[-10:]


def call_event(call: dict, trusted: set[str] | frozenset = frozenset()) -> dict | None:
    """An unsaved number that talked to the user (or rang them). Contacts and numbers the family
    marked safe are ignored."""
    if call.get("name") or not call.get("ts"):
        return None
    ctype = str(call.get("type") or "").lower()
    if ctype not in ("incoming", "outgoing", "missed", "rejected"):
        return None
    number = str(call.get("number") or "")
    if number and _digits10(number) in trusted:
        return None
    secs = _seconds(call.get("duration"))
    talked = ctype in ("incoming", "outgoing") and secs >= LONG_CALL_SECONDS
    detail = {"number": number, "type": ctype, "seconds": secs, "channel": "SIM",
              "international": number.startswith("+") and not number.startswith("+91")}
    return {"kind": "unknown_call" if talked else "unknown_ring", "ts": call["ts"], "detail": detail}


def _voip_event(item: dict, trusted: set[str] | frozenset) -> dict | None:
    """A WhatsApp/Telegram/Zoom... call notification from a number that is not a saved contact
    (apps show the contact's name when it is saved, the bare number when it is not)."""
    app = VOIP_APPS.get(item.get("package") or "")
    title, text = str(item.get("title") or ""), str(item.get("text") or "")
    if not app or not VOIP_CALL.search(f"{title} {text}"):
        return None
    m = NUMBERISH.search(title) or NUMBERISH.search(text)
    if not m or _digits10(m.group(0)) in trusted:
        return None
    blob = f"{title} {text}".lower()
    talked = "ongoing" in blob
    detail = {"number": re.sub(r"[\s\-()]", "", m.group(0)), "type": "incoming" if talked else "missed",
              "channel": app, "video": "video" in blob}
    return {"kind": "unknown_call" if talked else "unknown_ring", "ts": item["ts"], "detail": detail}


def notification_events(item: dict, trusted: set[str] | frozenset = frozenset()) -> list[dict]:
    """item: normalised notification {"app", "package", "title", "text", "ts"} (OTPs already masked)."""
    if not item.get("ts"):
        return []
    pkg = item.get("package") or ""
    text = f"{item.get('title') or ''} {item.get('text') or ''}"
    out = []
    if (voip := _voip_event(item, trusted)):
        out.append(voip)
    app = REMOTE_APPS.get(pkg)
    # Chat apps only count via the app itself: a friend writing "anydesk" is not a session.
    hit = None if pkg in CHAT_PACKAGES else REMOTE_TEXT.search(text)
    if app or hit:
        out.append({"kind": "remote_access", "ts": item["ts"],
                    "detail": {"app": app or (hit.group(0).strip() if hit and hit.group(1) else item.get("app")),
                               "state": "installed" if INSTALLED.search(text) else "active"}})
    # An APK arriving in a chat *is* the attack, so chat apps count here.
    risky = RISKY_APP.search(text)
    if risky or (pkg in INSTALLER_PACKAGES and INSTALLED.search(text)):
        out.append({"kind": "risky_app", "ts": item["ts"],
                    "detail": {"app": item.get("app"),
                               "what": "accessibility" if risky and "access" in risky.group(0).lower()
                               or (risky and "control" in risky.group(0).lower()) else "sideloaded app"}})
    if COLLECT.search(text):
        out.append({"kind": "collect_request", "ts": item["ts"], "detail": {"app": item.get("app"), **_amount(text)}})
    if pkg in CHAT_PACKAGES:   # scam scripts now arrive on WhatsApp as often as by SMS
        risk = scam.score(text)
        if risk["level"] == "high":
            out.append({"kind": "scam_text", "ts": item["ts"],
                        "detail": {"from": item.get("app"), "why": _rule_names(risk)}})
    return out


def _amount(text: str) -> dict:
    m = AMOUNT.search(text)
    try:
        return {"amount_paise": int(round(float(m.group(1).replace(",", "")) * 100))} if m else {}
    except ValueError:
        return {}


def _rule_names(risk: dict) -> list[str]:
    """Rule names only ('police / authority threat'), never the quoted message text."""
    return [r.split(":")[0] for r in risk["reasons"][:3]]


def sms_events(m: dict) -> list[dict]:
    """m: normalised SMS with "_full_body". The OTP itself never leaves this function."""
    if not m.get("ts"):
        return []
    body = m.get("_full_body") or m.get("body") or ""
    out = []
    if otp.find_otps(body):
        purpose = "delivery" if DELIVERY_OTP.search(body) else "account"
        out.append({"kind": "otp", "ts": m["ts"], "detail": {"from": m.get("from"), "purpose": purpose}})
    if COLLECT.search(body):
        out.append({"kind": "collect_request", "ts": m["ts"], "detail": {"from": m.get("from"), **_amount(body)}})
    if RISKY_APP.search(body):
        out.append({"kind": "risky_app", "ts": m["ts"], "detail": {"from": m.get("from"), "what": "app link by SMS"}})
    risk = scam.score(body)
    if risk["level"] == "high":
        out.append({"kind": "scam_text", "ts": m["ts"], "detail": {"from": m.get("from"), "why": _rule_names(risk)}})
    return out


def debit_event(tx: dict) -> dict | None:
    if tx.get("direction") != "debit" or not tx.get("ts"):
        return None
    return {"kind": "debit", "ts": tx["ts"],
            "detail": {"amount_paise": int(tx.get("amount_paise") or 0), "counterparty": tx.get("counterparty"),
                       "channel": tx.get("channel")}}


def is_strong(e: dict) -> bool:
    """Signals worth remembering for days (stored in the incident memory)."""
    d = e.get("detail") or {}
    return e["kind"] in STRONG or (e["kind"] == "unknown_call" and
                                   (int(d.get("seconds") or 0) >= MEMORY_CALL_SECONDS or bool(d.get("video"))))


LABELS = {
    "unknown_call": "Call with an unsaved number",
    "unknown_ring": "Missed or rejected call from an unsaved number",
    "remote_access": "Screen-sharing / remote-access app",
    "risky_app": "Sideloaded app or Accessibility access",
    "otp": "OTP SMS arrived",
    "collect_request": "UPI payment (collect) request",
    "scam_text": "Scam-style message",
    "debit": "Money debited",
}


def signature(kinds) -> str:
    return "+".join(sorted(kinds))


def _evidence(e: dict, now: int, since: int, horizon: int) -> float:
    """1 inside the window; strong signals fade with a one-day half-life after it, up to the horizon."""
    ts = e["ts"]
    if ts > now + 60:
        return 0.0
    if ts >= since:
        weight = 1.0
    elif ts >= horizon and is_strong(e):
        weight = 0.5 ** ((since - ts) / 86400)
    else:
        return 0.0
    d = e.get("detail") or {}
    if e["kind"] == "otp" and d.get("purpose") == "delivery":
        weight *= 0.2
    return weight


def assess(events: list[dict], now: int, window_minutes: int = 30, *, history_days: float = 7,
           context: dict | None = None, labels: list[dict] | None = None) -> dict:
    """Decide how likely a scam is in progress, and what to do about it.

    ``context``: {"delivery_expected": bool (a parcel is out for delivery, so a stranger's call is
    probably the courier), "guardian": name or None}. ``labels``: the family's past verdicts,
    [{"signature", "verdict": "scam"|"false_alarm"}]: a pattern marked as a false alarm before needs
    more evidence now, one marked as a scam needs less.
    """
    ctx = context or {}
    since = now - window_minutes * 60
    horizon = now - int(history_days * 86400)
    scored = sorted(((e, _evidence(e, now, since, horizon)) for e in events), key=lambda x: x[0]["ts"])
    scored = [(e, w) for e, w in scored if w > 0]
    ev = {k: 0.0 for k in WEIGHTS}
    for e, w in scored:
        ev[e["kind"]] = max(ev[e["kind"]], w)

    call = ev["unknown_call"] * (0.75 if ctx.get("delivery_expected") else 1.0)
    stranger = max(call, ev["unknown_ring"])
    takeover = max(ev["remote_access"], ev["risky_app"])
    codes, text = ev["otp"], ev["scam_text"]
    debit, collect = ev["debit"], ev["collect_request"]
    money = max(debit, collect)

    logit = BIAS + sum(WEIGHTS[k] * (call if k == "unknown_call" else v) for k, v in ev.items())
    logit += 2.5 * call * max(codes, money, text)          # a stranger talks, then codes, money or a script
    logit += 3.5 * takeover * max(codes, money)            # someone else can read the codes or approve payments
    logit += 2.0 * stranger * text * max(codes, money)
    logit += 2.0 * call * money * max(codes, takeover, text)
    kinds = {e["kind"] for e, _ in scored}
    sig = signature(kinds)
    if labels:
        same = [lb["verdict"] for lb in labels if lb.get("signature") == sig]
        logit += -1.5 * min(same.count("false_alarm"), 2) + 0.5 * min(same.count("scam"), 2)
    p = 1 / (1 + math.exp(-logit))

    if not scored:
        level = "clear"
    else:
        level = next((name for cut, name in LEVELS if p >= cut), "low")
    alert = level in ("high", "critical")

    amount = sum(int((e.get("detail") or {}).get("amount_paise") or 0)
                 for e, _ in scored if e["kind"] in ("debit", "collect_request"))
    authority = any("police / authority threat" in ((e.get("detail") or {}).get("why") or [])
                    for e, _ in scored if e["kind"] == "scam_text")
    coercion = ("likely" if takeover or authority or (text and stranger) else
                "possible" if stranger or text else "none")
    guardian = ctx.get("guardian")
    if level in ("clear", "low"):
        action = "stay_quiet"
    elif level == "watch":
        action = "keep_watching"
    elif debit and level == "critical":
        action = "recover"
    elif guardian and (level == "critical" or amount >= BIG_AMOUNT_PAISE):
        action = "trusted_pause"
    else:
        action = "verify_first"

    advice: list[str] = []
    if alert:
        if stranger:
            advice.append("If you are on a call with someone claiming to be a bank, police, courier or KYC team: hang up.")
            advice.append("Check who it really is: hang up and call the person's saved number or ask your family "
                          "safe word; for a bank, call the number on your card or in the bank's own app.")
        if authority:
            advice.append("No police, CBI or customs officer arrests anyone over a video call or asks for money "
                          "to clear your name. There is no 'digital arrest'.")
        advice.append("Never share an OTP, UPI PIN, CVV or your screen with anyone. Banks never ask for them.")
        if ev["remote_access"]:
            advice.append("Stop screen sharing and uninstall the remote-access app now.")
        if ev["risky_app"]:
            advice.append("Uninstall any app you installed because someone asked you to (an .apk file or a 'KYC', "
                          "'smart meter' or 'support' app) and turn off its Accessibility access in Settings.")
        if "collect_request" in kinds:
            advice.append("Decline the payment request: entering your UPI PIN sends money, it never receives it.")
        if action in ("trusted_pause", "verify_first"):
            who = guardian or "someone you trust"
            advice.append(f"Do not pay, approve or share anything right now. Take ten minutes and talk to {who} first.")
    elif level == "watch":
        advice.append("Nothing certain yet. While a stranger is on the line, do not share codes or approve payments.")
    if level == "critical":
        advice.append(f"If money left your account, call {HELPLINE} (National Cyber Crime Helpline) and your bank "
                      f"right away to block UPI and cards, and report at {REPORT_URL}.")

    timeline = [{**{k: v for k, v in e["detail"].items() if v not in (None, "", False, [])},
                 "kind": e["kind"], "what": LABELS[e["kind"]], "ts": e["ts"],
                 **({"earlier": True} if w < 1 and e["ts"] < since else {})} for e, w in scored]
    incident = f"{scored[0][0]['ts']}" if alert else None
    return {"level": level, "alert": alert, "p_scam": round(p, 3), "unsure": level == "watch",
            "signals": sorted(kinds), "signature": sig, "coercion": coercion,
            "payment_pressure": bool(collect or (money and stranger)),
            "amount_at_risk_paise": amount, "expected_loss_paise": int(round(p * amount)),
            "action": action, "timeline": timeline, "advice": advice, "incident": incident,
            "window_minutes": window_minutes, "history_days": history_days}


def spoken_warning(result: dict) -> str:
    """Short, calm text for the phone to say out loud."""
    pause = " Do not pay or approve anything now. Wait, and call someone you trust."
    if result["level"] == "critical":
        extra = (" Stop screen sharing." if "remote_access" in result["signals"] else "") + \
                (" Uninstall the app you were asked to install." if "risky_app" in result["signals"] else "") + \
                f" If money left your account, call {' '.join(HELPLINE)} and your bank now."
        return "Warning. This looks like a scam in progress. Do not share any O T P or U P I PIN." + extra
    return ("Careful. This looks like a scam call. Never share an O T P, PIN or your screen. "
            "Banks never ask for them. Hang up if in doubt." + pause)
