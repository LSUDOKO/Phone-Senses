"""Tables (SQLAlchemy Core: SQLite in dev, Postgres in prod). No message text, screenshot or OTP is ever stored:
OTPs as a keyed hash, checks not at all, verifications and webhook ids only for RETENTION_HOURS."""
from __future__ import annotations

from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, create_engine
from sqlalchemy.engine import Engine

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True),
    Column("phone", String(20), unique=True, nullable=False),
    Column("name", String(40)),                  # what family calls them ("Mummy"), shown in Kin Verify
    Column("lang", String(5), nullable=False, default="en"),
    Column("consent_at", Integer),               # server processing disclosed and agreed
    Column("wa_last_at", Integer),               # last message from them to the bot (WhatsApp 24 h window)
    Column("created_at", Integer, nullable=False),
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
seen_messages = Table(
    "seen_messages", metadata,
    Column("id", String(128), primary_key=True),
    Column("at", Integer, nullable=False),
)


def connect(url: str) -> Engine:
    # ponytail: create_all, no migrations; add Alembic before the first schema change in prod
    engine = create_engine(url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
    metadata.create_all(engine)
    return engine


def purge(conn, now: int, retention_hours: int) -> None:
    """Delete what is only kept briefly (DPDP: keep data no longer than needed)."""
    cutoff = now - retention_hours * 3600
    conn.execute(verifications.delete().where(verifications.c.started_at < cutoff))
    conn.execute(seen_messages.delete().where(seen_messages.c.at < cutoff))
    conn.execute(otp_challenges.delete().where(otp_challenges.c.window_start < now - 3600,
                                               otp_challenges.c.expires_at < now))
