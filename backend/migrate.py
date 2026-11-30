"""Migrations by hand (they also run on every start):

    uv run --extra backend python -m backend.migrate             # upgrade the DATABASE_URL database to head
    uv run --extra backend python -m backend.migrate revision "add x"   # new revision from the model changes
"""
from __future__ import annotations

import sys

from sqlalchemy import create_engine

from . import db
from .config import Settings


def main(argv: list[str]) -> None:
    url = Settings.from_env().database_url
    if argv[:1] == ["revision"]:
        from alembic import command
        engine = create_engine(url)
        with engine.begin() as conn:
            cfg = db.alembic_config(conn)
            command.revision(cfg, message=" ".join(argv[1:]) or "change", autogenerate=True)
        return
    db.connect(url)
    print("database is at the latest migration")


if __name__ == "__main__":
    main(sys.argv[1:])
