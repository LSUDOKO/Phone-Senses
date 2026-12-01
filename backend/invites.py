"""Pilot invite codes, for the owner only (reads DATABASE_URL and SERVER_KEY like the server):

    uv run --group backend python -m backend.invites create --count 5 --label "Sharma family" [--hours 72]
    uv run --group backend python -m backend.invites list
    uv run --group backend python -m backend.invites revoke ID

Codes are printed ONCE, at creation; only a keyed hash is stored. Give each code to one organiser, privately
(in person, a call, or a WhatsApp message to them). A code makes one new account and can't be used again.
"""
from __future__ import annotations

import argparse
import time

from sqlalchemy import select

from . import auth, db
from .config import Settings
from .db import invite_codes


def create(conn, server_key: str, count: int, hours: int, label: str | None, now: int | None = None) -> list[str]:
    now = int(now if now is not None else time.time())
    codes = [auth.new_invite() for _ in range(count)]
    for code in codes:
        conn.execute(invite_codes.insert().values(code_hash=auth.invite_hash(server_key, code), label=label,
                                                  created_at=now, expires_at=now + hours * 3600))
    return codes


def listing(conn, now: int | None = None) -> list[dict]:
    now = int(now if now is not None else time.time())
    rows = conn.execute(select(invite_codes).order_by(invite_codes.c.id)).mappings()
    return [{"id": r["id"], "label": r["label"],
             "state": "used" if r["used_at"] else "expired" if r["expires_at"] < now else "unused",
             "expires": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(r["expires_at"]))} for r in rows]


def revoke(conn, invite_id: int, now: int | None = None) -> bool:
    """An unused code stops working at once (it is marked expired)."""
    now = int(now if now is not None else time.time())
    return conn.execute(invite_codes.update().where(invite_codes.c.id == invite_id, invite_codes.c.used_at.is_(None))
                        .values(expires_at=now - 1)).rowcount == 1


def main() -> None:
    p = argparse.ArgumentParser(description="Phone Senses pilot invite codes")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create"); c.add_argument("--count", type=int, default=1); c.add_argument("--label")
    c.add_argument("--hours", type=int, default=None)
    sub.add_parser("list")
    r = sub.add_parser("revoke"); r.add_argument("id", type=int)
    a = p.parse_args()
    settings = Settings.from_env()
    engine = db.connect(settings.database_url)
    with engine.begin() as conn:
        if a.cmd == "create":
            if not 1 <= a.count <= 50:
                p.error("--count must be between 1 and 50")
            for code in create(conn, settings.server_key, a.count, a.hours or settings.invite_ttl_hours, a.label):
                print(code)
            print(f"(valid {a.hours or settings.invite_ttl_hours} h, single use; shown only now)")
        elif a.cmd == "list":
            for row in listing(conn):
                print(row)
        else:
            print("revoked" if revoke(conn, a.id) else "not found or already used")


if __name__ == "__main__":
    main()
