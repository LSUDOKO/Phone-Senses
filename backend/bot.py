"""The WhatsApp bot: one incoming message in, at most a couple of replies out.

Anyone who writes to the bot has started the conversation, so replying is allowed. Before the first
check the bot explains that checks run on our server and waits for AGREE; the first message is not
processed. Commands are whole messages ("RECOVER") or short and exact ("JOIN ACDEFHJK"), so a
forwarded scam starting with "Verify your account..." is checked, not mistaken for a command.
"""
from __future__ import annotations

import re

from kinward_core import say
from sqlalchemy import select

from . import flows
from .db import family, seen_messages, users
from .flows import FlowError

AGREE = {"AGREE", "YES", "OK", "HAAN", "हाँ", "हां", "सहमत"}
STOP = {"STOP", "रोकें", "रोको"}
DELETE = {"DELETE", "डिलीट", "मिटाएं", "मिटाओ"}
RECOVER = {"RECOVER", "HELP", "FRAUD", "मदद"}
JOIN = re.compile(r"^\s*JOIN\s+([A-Z]{8})\s*$", re.I)
VERIFY = re.compile(r"^\s*VERIFY\s+(\S+(?:\s+\S+)?)\s*$", re.I)
FAMILY = re.compile(r"^\s*FAMILY\s+(.{1,40}?)\s+(\+?[\d\s\-]{10,16})\s*$", re.I)
ENGLISH, HINDI = {"ENGLISH"}, {"HINDI", "हिंदी", "हिन्दी"}


def handle(conn, inc, settings, transport, now: int) -> None:
    if conn.execute(select(seen_messages.c.id).where(seen_messages.c.id == inc.id)).first():
        return                                       # WhatsApp retries webhooks; act once
    conn.execute(seen_messages.insert().values(id=inc.id, at=now))
    sender, text = inc.sender, inc.text.strip()
    word = text.upper() if inc.kind == "text" else ""
    user = flows.user_by_phone(conn, sender)
    lang = flows.lang_of(text, user["lang"] if user else "en")

    def reply(key: str, **values) -> None:
        transport.send_text(sender, say(key, lang, **values))

    if word in STOP:
        flows.stop(conn, sender)
        if user:
            conn.execute(users.update().where(users.c.id == user["id"]).values(consent_at=None))
        return reply("bot.stopped")
    if word in DELETE:
        flows.delete_data(conn, phone=sender)
        return reply("bot.deleted")
    if (m := JOIN.match(text)) and inc.kind == "text":
        outcome, inviter = flows.accept(conn, sender, m.group(1), now)
        if outcome == "joined":
            return reply("family.joined", name=flows.display_name(inviter))
        return reply(f"family.{outcome}")
    if flows.member_reply(conn, inc, transport, settings.retention_hours * 3600, now):
        return

    user = flows.get_or_create_user(conn, sender, now)
    lang = "en" if word in ENGLISH else "hi" if word in HINDI else lang
    conn.execute(users.update().where(users.c.id == user["id"]).values(wa_last_at=now, lang=lang, last_active_at=now))
    user = {**user, "lang": lang, "wa_last_at": now}
    if not user["consent_at"]:
        if word in AGREE:
            conn.execute(users.update().where(users.c.id == user["id"]).values(consent_at=now))
            return reply("bot.help")
        transport.send_text(sender, say("consent.server", lang, hours=settings.retention_hours) + "\n\n" +
                            say("consent.ask", lang))
        return
    if word in RECOVER:
        return transport.send_text(sender, flows.recover_message(lang))
    if word in ENGLISH | HINDI | AGREE:
        return reply("bot.help")
    try:
        if (m := FAMILY.match(text)) and inc.kind == "text":
            out = flows.invite(conn, user, m.group(1), m.group(2), settings, now)
            return reply("family.forward", name=out["name"], share=out["share_text"])
        named = []
        if (m := VERIFY.match(text)) and inc.kind == "text":   # "Verify now" from a scam is not a family name
            rows = conn.execute(select(family.c.id, family.c.name, family.c.status)
                                .where(family.c.user_id == user["id"])).all()
            named = [r for r in rows if r.name.lower() == m.group(1).strip().lower()]
        if named:
            active = [r for r in named if r.status == "active"]
            if len(active) != 1:
                return reply("verify.no_member", name=named[0].name)
            flows.start_verify(conn, user, active[0].id, transport, now)
            return reply("verify.sent", name=active[0].name)
    except FlowError as exc:
        return reply(exc.key, name="")
    if inc.kind == "image":
        try:
            image = transport.fetch_media(inc.media_id)
        except Exception:                             # media gone or unreachable: say so, never crash the webhook
            image = b""
        res = flows.counted(conn, flows.check_image(image, settings, lang), "bot", now)
        return transport.send_text(sender, flows.as_message(res))
    if inc.kind == "text" and text:
        return transport.send_text(sender, flows.as_message(flows.counted(conn, flows.check_text(text, lang), "bot", now)))
    return reply("bot.help")
