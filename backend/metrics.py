"""Pilot metrics, counts only: `uv run --extra backend python -m backend.metrics [--days 30]` (reads DATABASE_URL).

Nothing here touches message text, notes or phone numbers. Definitions:
- scams_flagged: checks that ended danger or caution (app and WhatsApp bot).
- false_alarms_reported: "Was this right? No" on a danger or caution result.
- possible_misses_reported: "No" on a safe result (a scam we may have missed). "No" on unsure is listed apart.
- kin_verify: started, confirmed (green), denied (red), no_answer (still amber when deleted after RETENTION_HOURS).
- protections: among people whose app reported its settings, how many have each optional protection on.
- retention_7d / retention_30d: of the people who started at least 7 (30) days ago, how many used Phone Senses
  again 7 (30) or more days after starting. "Used" = any signed app request or a message to the bot.
"""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict

from sqlalchemy import func, select

from . import db
from .config import Settings
from .db import metrics_daily, users

DAY = 86400


def _retention(conn, now: int, days: int) -> dict:
    started = conn.execute(select(users.c.created_at, users.c.last_active_at)
                           .where(users.c.created_at <= now - days * DAY)).all()
    kept = sum(1 for created, last in started if last is not None and last >= created + days * DAY)
    return {"eligible": len(started), "retained": kept, "rate": round(kept / len(started), 3) if started else None}


def report(conn, now: int | None = None, days: int = 30) -> dict:
    now = int(now if now is not None else time.time())
    since = time.strftime("%Y-%m-%d", time.gmtime(now - (days - 1) * DAY))
    totals: dict[str, int] = defaultdict(int)
    for name, n in conn.execute(select(metrics_daily.c.name, func.sum(metrics_daily.c.count))
                                .where(metrics_daily.c.day >= since).group_by(metrics_daily.c.name)):
        totals[name] = int(n)
    reported = conn.execute(select(users.c.auto_protect, users.c.call_warnings, users.c.payment_warnings)
                            .where(users.c.auto_protect.is_not(None))).all()
    wrong = sorted(((k.split(":", 1)[1], v) for k, v in totals.items() if k.startswith("wrong_reason:")),
                   key=lambda kv: -kv[1])
    return {
        "window_days": days,
        "checks": {v: totals[f"check:{v}"] for v in ("danger", "caution", "unsure", "safe")},
        "checks_by_channel": {c: totals[f"check_channel:{c}"] for c in ("app", "bot")},
        "scams_flagged": totals["check:danger"] + totals["check:caution"],
        "feedback": {k.split(":", 1)[1]: v for k, v in sorted(totals.items()) if k.startswith("feedback:")},
        "false_alarms_reported": totals["feedback:danger:wrong"] + totals["feedback:caution:wrong"],
        "possible_misses_reported": totals["feedback:safe:wrong"],
        "unsure_marked_wrong": totals["feedback:unsure:wrong"],
        "reasons_marked_wrong": dict(wrong[:10]),
        "kin_verify": {k: totals[f"verify:{k}"] for k in ("started", "confirmed", "denied", "no_answer")},
        "people": {
            "total": conn.execute(select(func.count()).select_from(users)).scalar(),
            "active_last_7_days": conn.execute(select(func.count()).select_from(users)
                                               .where(users.c.last_active_at >= now - 7 * DAY)).scalar(),
            "settings_reported": len(reported),
            "auto_protect_on": sum(1 for r in reported if r.auto_protect),
            "call_warnings_on": sum(1 for r in reported if r.call_warnings),
            "payment_warnings_on": sum(1 for r in reported if r.payment_warnings),
        },
        "retention_7d": _retention(conn, now, 7),
        "retention_30d": _retention(conn, now, 30),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Phone Senses pilot metrics (counts only)")
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    engine = db.connect(Settings.from_env().database_url)
    with engine.connect() as conn:
        print(json.dumps(report(conn, days=args.days), indent=2))


if __name__ == "__main__":
    main()
