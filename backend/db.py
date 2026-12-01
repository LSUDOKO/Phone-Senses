"""Tables (SQLAlchemy Core: SQLite in dev, Postgres in prod), migrated with Alembic (backend/migrations). No message
text, screenshot or OTP is ever stored: OTPs as a keyed hash, checks not at all, verifications, feedback and webhook
ids only for RETENTION_HOURS."""
from __future__ import annotations

import time
from pathlib import Path

from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, create_engine, func, select
from sqlalchemy.engine import Engine

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True),
    # The phone number is set only when it was verified: by an SMS code, or by WhatsApp (the bot). Accounts
    # made with a pilot invite code or Google have none, so they can never merge with a WhatsApp identity.
    Column("phone", String(20), unique=True),
    Column("google_sub", String(64), unique=True),   # Google's stable account id; no email is stored
    Column("name", String(40)),                  # what family calls them ("Mummy"), shown in Kin Verify
    Column("lang", String(5), nullable=False, default="en"),
    Column("consent_at", Integer),               # server processing disclosed and agreed
    Column("wa_last_at", Integer),               # last message from them to the bot (WhatsApp 24 h window)
    Column("created_at", Integer, nullable=False),
    # Pilot metrics: when they last used Phone Senses (for 7/30-day retention) and which optional protections
    # are on. No content; deleted with the user.
    Column("last_active_at", Integer),
    Column("auto_protect", Boolean),
    Column("call_warnings", Boolean),
    Column("payment_warnings", Boolean),
)
# Pilot sign-in: single-use invite codes, created by the owner (python -m backend.invites). Only a keyed hash
# of each code is stored.
invite_codes = Table(
    "invite_codes", metadata,
    Column("id", Integer, primary_key=True),
    Column("code_hash", String(64), unique=True, nullable=False),
    Column("label", String(60)),                      # who it was given to, e.g. "Sharma family" (optional)
    Column("created_at", Integer, nullable=False),
    Column("expires_at", Integer, nullable=False),
    Column("used_at", Integer),
    Column("user_id", Integer),
)
otp_challenges = Table(
    "otp_challenges", metadata,
    Column("phone", String(20), primary_key=True),
    Column("code_hash", String(64), nullable=False),
    Column("expires_at", Integer, nullable=False),
    Column("attempts", Integer, nullable=False, default=0),
    Column("window_start", Integer, nullable=False),
    Column("sends", Integer, nullable=False, default=0),
)
devices = Table(
    "devices", metadata,
    Column("id", String(32), primary_key=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("created_at", Integer, nullable=False),
)
family = Table(
    "family", metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("name", String(40), nullable=False),
    Column("phone", String(20), nullable=False, index=True),
    Column("status", String(10), nullable=False),          # invited | active | stopped
    Column("invite_code", String(16), unique=True, nullable=False),
    Column("created_at", Integer, nullable=False),
    Column("opted_in_at", Integer),
)
verifications = Table(
    "verifications", metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("member_id", Integer, nullable=False, index=True),
    Column("code", String(8), nullable=False),
    Column("started_at", Integer, nullable=False),
    Column("state", String(10), nullable=False),
    Column("unclear", Boolean, nullable=False, default=False),
)
# "Was this right?" after a verdict: kept RETENTION_HOURS like everything short-lived. The checked message is
# never part of it; the optional note is the person's own words, capped at 500 characters.
feedback = Table(
    "feedback", metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("verdict", String(10), nullable=False),
    Column("right", Boolean, nullable=False),
    Column("reason_codes", String(400), nullable=False, default=""),
    Column("note", String(500)),
    Column("created_at", Integer, nullable=False),
)
# Pilot metrics: one number per day per event name. Not linked to any person, so it outlives deletion.
metrics_daily = Table(
    "metrics_daily", metadata,
    Column("day", String(10), primary_key=True),
    Column("name", String(60), primary_key=True),
    Column("count", Integer, nullable=False, default=0),
)
seen_messages = Table(
    "seen_messages", metadata,
    Column("id", String(128), primary_key=True),
    Column("at", Integer, nullable=False),
)


MIGRATIONS = Path(__file__).with_name("migrations")


def alembic_config(conn):
    from alembic.config import Config
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.attributes["connection"] = conn
    return cfg


def sqlalchemy_url(url: str) -> str:
    """Accept the plain URL Neon or Render shows ('postgresql://' or 'postgres://') and use the psycopg driver."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def connect(url: str) -> Engine:
    """The engine, with the database migrated to the latest revision (on every start, so every deploy)."""
    from alembic import command
    url = sqlalchemy_url(url)
    engine = create_engine(url, pool_pre_ping=True,     # Neon suspends idle compute; reconnect quietly
                           connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
    with engine.begin() as conn:
        command.upgrade(alembic_config(conn), "head")
    return engine


def count(conn, name: str, now: int, by: int = 1) -> None:
    """Add to today's counter (UTC day). Event names only, never content or ids."""
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    hit = conn.execute(metrics_daily.update().where(metrics_daily.c.day == day, metrics_daily.c.name == name)
                       .values(count=metrics_daily.c.count + by)).rowcount
    if not hit:
        conn.execute(metrics_daily.insert().values(day=day, name=name, count=by))


def purge(conn, now: int, retention_hours: int) -> None:
    """Delete what is only kept briefly (DPDP: keep data no longer than needed)."""
    cutoff = now - retention_hours * 3600
    unanswered = conn.execute(select(func.count()).select_from(verifications).where(
        verifications.c.started_at < cutoff, verifications.c.state.in_(("pending", "expired")))).scalar()
    if unanswered:
        count(conn, "verify:no_answer", now, unanswered)
    conn.execute(verifications.delete().where(verifications.c.started_at < cutoff))
    conn.execute(feedback.delete().where(feedback.c.created_at < cutoff))
    conn.execute(seen_messages.delete().where(seen_messages.c.at < cutoff))
    conn.execute(otp_challenges.delete().where(otp_challenges.c.window_start < now - 3600,
                                               otp_challenges.c.expires_at < now))
