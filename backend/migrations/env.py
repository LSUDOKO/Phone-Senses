"""Alembic environment. Always called with a live connection (see db.migrate); never reads an ini file,
so a database URL with %-escapes or a password never passes through ConfigParser."""
from alembic import context

from backend.db import metadata

connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=metadata, render_as_batch=True,  # batch: SQLite ALTERs
                  compare_type=True)
with context.begin_transaction():
    context.run_migrations()
