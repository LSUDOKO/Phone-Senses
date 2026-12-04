"""The flows, shared by the app's API and the WhatsApp bot: Check anything, family invite with opt-in,
Kin Verify, Recover (India) and delete-my-data.

Family members see Kin Verify questions only, never the user's messages: no message text, screenshot
or check result is stored or forwarded.
"""
from __future__ import annotations

import re
import urllib.parse

from kinward_core import decision, say, verify
from kinward_core.decision import Decision
from sqlalchemy import select

from . import ocr
from .db import count, devices, family, feedback, otp_challenges, users, verifications

PHONE = re.compile(r"[1-9]\d{7,14}")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
COLOUR_DOT = {"danger": "🔴", "caution": "🟠", "unsure": "🟡", "safe": "🟢"}
RECOVER_STEPS = 6


class FlowError(ValueError):
    """A user mistake with a template key to explain it."""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


def norm_phone(raw: str) -> str:
    """'+91 98765-43210' / '9876543210' / '919876543210' -> '+919876543210'. Ten digits mean India."""
    s = re.sub(r"[\s\-().]", "", str(raw or ""))
    digits = s[1:] if s.startswith("+") else s
    if len(digits) == 10 and not s.startswith("+"):
        digits = "91" + digits
    if not PHONE.fullmatch(digits):
        raise FlowError("error.bad_phone")
    return "+" + digits


def lang_of(text: str, default: str = "en") -> str:
    return "hi" if DEVANAGARI.search(text or "") else default


def user_by_phone(conn, phone: str) -> dict | None:
    row = conn.execute(select(users).where(users.c.phone == phone)).mappings().first()
    return dict(row) if row else None


def user_by_id(conn, user_id: int) -> dict | None:
    row = conn.execute(select(users).where(users.c.id == user_id)).mappings().first()
    return dict(row) if row else None


def get_or_create_user(conn, phone: str, now: int) -> dict:
    if (user := user_by_phone(conn, phone)) is None:
        conn.execute(users.insert().values(phone=phone, lang="en", created_at=now))
        user = user_by_phone(conn, phone)
    return user


def display_name(user: dict) -> str:
    return user.get("name") or user.get("phone") or "Phone Senses"


def delete_data(conn, phone: str | None = None, user_id: int | None = None) -> None:
    """Everything about this person: their account (by id, or by phone for the bot), and their number as someone's
    family member. Invite and Google accounts have no phone number."""
    user = user_by_id(conn, user_id) if user_id is not None else user_by_phone(conn, phone) if phone else None
    if user is not None:
        conn.execute(verifications.delete().where(verifications.c.user_id == user["id"]))
        conn.execute(feedback.delete().where(feedback.c.user_id == user["id"]))
        conn.execute(family.delete().where(family.c.user_id == user["id"]))
        conn.execute(devices.delete().where(devices.c.user_id == user["id"]))
        conn.execute(users.delete().where(users.c.id == user["id"]))
    if not phone:
        return
    as_member = select(family.c.id).where(family.c.phone == phone)
    conn.execute(verifications.delete().where(verifications.c.member_id.in_(as_member)))
    conn.execute(family.delete().where(family.c.phone == phone))
    conn.execute(otp_challenges.delete().where(otp_challenges.c.phone == phone))


# --- Check anything ------------------------------------------------------------------------------

def result(d: Decision, lang: str) -> dict:
    """The verdict in words, plus its reason codes (feedback names them, never the message)."""
    return {**d.to_dict(), "reason_codes": list(d.reasons), **decision.explain(d, lang)}


def counted(conn, res: dict, channel: str, now: int) -> dict:
    count(conn, f"check:{res['verdict']}", now)
    count(conn, f"check_channel:{channel}", now)
    return res


FEEDBACK_VERDICTS = set(decision.VERDICTS)


def save_feedback(conn, user: dict, verdict: str, right: bool, reason_codes: list[str], note: str | None,
                  now: int) -> None:
    """'Was this right?' Counts go to the pilot metrics; the row (with the optional note) is short-lived."""
    if verdict not in FEEDBACK_VERDICTS:
        raise FlowError("error.bad_feedback")
    codes = [c for c in reason_codes if re.fullmatch(r"[a-z0-9_]{1,40}", c)][:10]
    conn.execute(feedback.insert().values(user_id=user["id"], verdict=verdict, right=right,
                                          reason_codes=",".join(codes), note=(note or "").strip()[:500] or None,
                                          created_at=now))
    count(conn, f"feedback:{verdict}:{'right' if right else 'wrong'}", now)
    if not right:
        for c in codes:
            count(conn, f"wrong_reason:{c}", now)


def save_status(conn, user: dict, auto_protect: bool, call_warnings: bool, payment_warnings: bool, now: int) -> None:
    conn.execute(users.update().where(users.c.id == user["id"]).values(
        auto_protect=auto_protect, call_warnings=call_warnings, payment_warnings=payment_warnings, last_active_at=now))


def check_text(text: str, lang: str) -> dict:
    return result(decision.check_text(text), lang)


def check_image(image: bytes, settings, lang: str) -> dict:
    try:
        text = ocr.read_text(image, settings.tesseract_cmd, settings.ocr_langs)
    except ocr.OcrError:
        return result(Decision("unsure", ("unreadable",), 0.0, "ask_family"), lang)
    return result(decision.check_text(text), lang)


def as_message(res: dict) -> str:
    return "\n".join([f"{COLOUR_DOT[res['verdict']]} {res['headline']}", *(f"• {r}" for r in res["reasons"]), res["action"]])


# --- Family invite with opt-in -------------------------------------------------------------------

def members(conn, user_id: int) -> list[dict]:
    rows = conn.execute(select(family).where(family.c.user_id == user_id).order_by(family.c.id)).mappings()
    return [{"id": r["id"], "name": r["name"], "phone": r["phone"], "status": r["status"]} for r in rows]


def invite(conn, user: dict, name: str, phone: str, settings, now: int) -> dict:
    """An invite the USER sends from their own WhatsApp. The bot never writes to the member first: they
    opt in by sending the JOIN message from the link."""
    if settings.whatsapp_transport == "off":         # members join by WhatsApp: not possible yet
        raise FlowError("family.unavailable")
    name, phone = (name or "").strip()[:40], norm_phone(phone)
    if not name:
        raise FlowError("error.no_name")
    if phone == user["phone"]:
        raise FlowError("error.self_invite")
    taken = conn.execute(select(family.c.id).where(family.c.user_id == user["id"], family.c.phone == phone,
                                                   family.c.status != "stopped")).first()
    if taken:
        raise FlowError("error.already_family")
    code = verify.new_code(8)
    conn.execute(family.insert().values(user_id=user["id"], name=name, phone=phone, status="invited",
                                        invite_code=code, created_at=now))
    link = f"https://wa.me/{settings.whatsapp_bot_number}?text={urllib.parse.quote(f'JOIN {code}')}"
    member_id = conn.execute(select(family.c.id).where(family.c.invite_code == code)).scalar()
    return {"id": member_id, "name": name, "phone": phone, "status": "invited", "link": link,
            "share_text": say("family.share", user["lang"], link=link)}


def accept(conn, sender: str, code: str, now: int) -> tuple[str, dict | None]:
    """The member's opt-in. ('joined' | 'wrong_number' | 'unknown_code', the inviting user)."""
    row = conn.execute(select(family).where(family.c.invite_code == code.upper())).mappings().first()
    if not row or row["status"] == "stopped":
        return "unknown_code", None
    if row["phone"] != sender:
        return "wrong_number", None
    if row["status"] == "invited":
        conn.execute(family.update().where(family.c.id == row["id"]).values(status="active", opted_in_at=now))
    return "joined", user_by_id(conn, row["user_id"])


def stop(conn, phone: str) -> None:
    """Opt out: no more messages to this number as a family member."""
    conn.execute(family.update().where(family.c.phone == phone).values(status="stopped"))


def remove_member(conn, user_id: int, member_id: int) -> bool:
    conn.execute(verifications.delete().where(verifications.c.member_id == member_id,
                                              verifications.c.user_id == user_id))
    return conn.execute(family.delete().where(family.c.id == member_id, family.c.user_id == user_id)).rowcount > 0


# --- Kin Verify -----------------------------------------------------------------------------------

def start_verify(conn, user: dict, member_id: int, transport, now: int) -> dict:
    if transport is None:                            # WHATSAPP_TRANSPORT=off
        raise FlowError("verify.unavailable")
    m = conn.execute(select(family).where(family.c.id == member_id, family.c.user_id == user["id"])).mappings().first()
    if not m or m["status"] != "active":
        raise FlowError("verify.no_member")
    code = verify.new_code()
    conn.execute(verifications.insert().values(user_id=user["id"], member_id=member_id, code=code, started_at=now,
                                               state="pending", unclear=False))
    vid = conn.execute(select(verifications.c.id).where(verifications.c.user_id == user["id"])
                       .order_by(verifications.c.id.desc())).scalar()
    transport.send_template(m["phone"], "kin_verify_request", user["lang"], [display_name(user)],
                            [f"KV:{vid}:YES:{code}", f"KV:{vid}:NO"])
    count(conn, "verify:started", now)
    return verify_status(conn, user, vid, now)


def _state(v: dict, now: int) -> dict:
    state = verify.step(v["state"], "timeout") if now - v["started_at"] > verify.TTL_S else v["state"]
    return {"state": state, "colour": verify.COLOUR[state], "unclear_reply": bool(v["unclear"]) and verify.COLOUR[state] == "amber"}


def verify_status(conn, user: dict, vid: int, now: int) -> dict | None:
    row = conn.execute(select(verifications, family.c.name).join(family, family.c.id == verifications.c.member_id)
                       .where(verifications.c.id == vid, verifications.c.user_id == user["id"])).mappings().first()
    if not row:
        return None
    return {"id": vid, "member": row["name"], **verify.card(_state(dict(row), now), row["name"], user["lang"])}


def _open_checks(conn, sender: str, inc, retention_s: int, now: int) -> list[tuple[dict, str]]:
    """[(verification, reply text)] when this message answers Kin Verify questions sent to this number.

    A button names its check. Typed text is matched to the newest open check, unless several people asked
    this number: then only a check code in the text says which question it answers, and without one the
    reply counts as unclear for each of them, so one person's "No" never turns someone else's screen red."""
    q = (select(verifications, family.c.phone, family.c.name).join(family, family.c.id == verifications.c.member_id)
         .where(family.c.phone == sender, family.c.status == "active"))
    if inc.kind == "button" and inc.payload.startswith("KV:"):
        parts = inc.payload.split(":")
        if len(parts) < 3 or not parts[1].isdigit():
            return []
        row = conn.execute(q.where(verifications.c.id == int(parts[1]))).mappings().first()
        if not row:
            return []
        return [(dict(row), ("YES " + parts[3]) if parts[2] == "YES" and len(parts) > 3 else "NO" if parts[2] == "NO" else "")]
    if inc.kind != "text":
        return []
    rows = [dict(r) for r in conn.execute(q.where(verifications.c.state.in_(("pending", "expired")),
                                                  verifications.c.started_at >= now - retention_s)
                                          .order_by(verifications.c.started_at.desc())).mappings()]
    if not rows:
        return []
    words = {w.strip(verify.PUNCT) for w in inc.text.upper().split()}
    coded = [r for r in rows if r["code"] in words]
    if len(coded) == 1:
        return [(coded[0], inc.text)]
    if len({r["user_id"] for r in rows}) > 1:
        return [(r, "") for r in rows]
    return [(rows[0], inc.text)]


def member_reply(conn, inc, transport, retention_s: int, now: int) -> bool:
    """Apply a family member's answer. True when the message was an answer."""
    found = _open_checks(conn, inc.sender, inc, retention_s, now)
    if not found:
        return False
    if len(found) > 1:
        for v, _ in found:
            conn.execute(verifications.update().where(verifications.c.id == v["id"]).values(unclear=True))
        transport.send_text(inc.sender, say("verify.which_check", lang_of(inc.text)))
        return True
    v, text = found[0]
    event = verify.read_reply(text, v["code"])
    before = _state(v, now)["state"]
    after = verify.step(before, event)
    if after != before and after in ("confirmed", "denied"):
        count(conn, f"verify:{after}", now)
    conn.execute(verifications.update().where(verifications.c.id == v["id"])
                 .values(state=after, unclear=bool(v["unclear"]) or event == "unclear"))
    requester = user_by_id(conn, v["user_id"])
    transport.send_text(inc.sender, say("verify.thanks_member", requester["lang"], name=display_name(requester)))
    if after != before and after in ("confirmed", "denied") and requester.get("wa_last_at"):
        if now - requester["wa_last_at"] < 24 * 3600:       # inside WhatsApp's customer-service window
            transport.send_text(requester["phone"], say(f"verify.{after}", requester["lang"], name=v["name"]))
        else:                                               # outside it: a fixed, approved template per answer
            transport.send_template(requester["phone"], f"verification_{after}", requester["lang"], [v["name"]])
    return True


# --- Recover (India) ------------------------------------------------------------------------------

def recover_steps(lang: str) -> dict:
    return {"title": say("recover.title", lang), "steps": [say(f"recover.{i}", lang) for i in range(1, RECOVER_STEPS + 1)]}


def recover_message(lang: str) -> str:
    r = recover_steps(lang)
    return "\n".join([r["title"], *(f"{i}. {s}" for i, s in enumerate(r["steps"], 1))])
