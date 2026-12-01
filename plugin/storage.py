"""Durable storage in Hermes's plugin data folder (``plugin_db("phone-senses")``).

Stores parsed transactions (no SMS text), budgets, watch rules, "last seen" cursors, the scam
tripwire's incident memory (signal kinds and numbers, never message text), the family's verdicts on
past alerts, numbers marked safe, and pending identity checks.
Amounts are integer paise. A connection is opened per operation, because ``plugin_db`` follows
the active Hermes profile and must not be cached across profile switches.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import time
from typing import Any, Callable, Iterator

PLUGIN = "phone-senses"

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
  id TEXT PRIMARY KEY,
  ts INTEGER NOT NULL,
  amount_paise INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'INR',
  direction TEXT NOT NULL CHECK (direction IN ('debit','credit')),
  account_last4 TEXT,
  counterparty TEXT,
  channel TEXT,
  bank TEXT,
  ref TEXT,
  category TEXT NOT NULL DEFAULT 'other'
);
CREATE INDEX IF NOT EXISTS transactions_ts ON transactions(ts);
CREATE TABLE IF NOT EXISTS budgets (category TEXT PRIMARY KEY, monthly_limit_paise INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS watch_rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
  params_json TEXT NOT NULL, created_ts INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS cursors (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (key TEXT PRIMARY KEY, ts INTEGER NOT NULL, kind TEXT NOT NULL,
  detail_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS labels (id INTEGER PRIMARY KEY AUTOINCREMENT, incident TEXT, signature TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('scam','false_alarm')), ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trusted_numbers (number TEXT PRIMARY KEY, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS verifications (id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT NOT NULL, name TEXT,
  code TEXT NOT NULL, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, record_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""
EVENT_KEEP_DAYS = 30

TX_COLUMNS = ("id", "ts", "amount_paise", "currency", "direction", "account_last4", "counterparty",
              "channel", "bank", "ref", "category")

_connect_override: Callable[[], sqlite3.Connection] | None = None


def set_connector(factory: Callable[[], sqlite3.Connection] | None) -> None:
    """Test hook: supply connections (e.g. a temp-file database)."""
    global _connect_override
    _connect_override = factory


def _open() -> sqlite3.Connection:
    if _connect_override is not None:
        return _connect_override()
    from plugins.plugin_storage import plugin_db   # Hermes public storage helper
    return plugin_db(PLUGIN)


@contextlib.contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    conn = _open()
    try:
        conn.executescript(SCHEMA)
        with conn:   # commit on success, roll back on error
            yield conn
    finally:
        conn.close()


# --- transactions -----------------------------------------------------------

def add_transactions(txs: list[dict]) -> int:
    """Insert new transactions; duplicates (same id) are skipped. Returns how many were new."""
    if not txs:
        return 0
    with connect() as conn:
        before = conn.total_changes
        conn.executemany(
            f"INSERT OR IGNORE INTO transactions ({', '.join(TX_COLUMNS)}) "
            f"VALUES ({', '.join('?' * len(TX_COLUMNS))})",
            [tuple(tx.get(c) for c in TX_COLUMNS) for tx in txs],
        )
        return conn.total_changes - before


def transactions(start_ts: int, end_ts: int, direction: str = "both") -> list[dict]:
    sql = f"SELECT {', '.join(TX_COLUMNS)} FROM transactions WHERE ts >= ? AND ts < ?"
    args: list[Any] = [start_ts, end_ts]
    if direction in ("debit", "credit"):
        sql += " AND direction = ?"
        args.append(direction)
    with connect() as conn:
        rows = conn.execute(sql + " ORDER BY ts DESC", args).fetchall()
    return [dict(zip(TX_COLUMNS, row)) for row in rows]


def recent_debits(counterparty: str | None, since_ts: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {', '.join(TX_COLUMNS)} FROM transactions WHERE direction='debit' AND ts >= ? "
            "AND (counterparty IS ? OR counterparty = ?) ORDER BY ts DESC LIMIT 200",
            (since_ts, counterparty, counterparty)).fetchall()
    return [dict(zip(TX_COLUMNS, row)) for row in rows]


def median_debit(since_ts: int) -> int | None:
    with connect() as conn:
        rows = [r[0] for r in conn.execute(
            "SELECT amount_paise FROM transactions WHERE direction='debit' AND ts >= ? ORDER BY amount_paise",
            (since_ts,))]
    return rows[len(rows) // 2] if len(rows) >= 5 else None


# --- budgets ----------------------------------------------------------------

def set_budget(category: str, monthly_limit_paise: int) -> None:
    with connect() as conn:
        if monthly_limit_paise <= 0:
            conn.execute("DELETE FROM budgets WHERE category = ?", (category,))
        else:
            conn.execute("INSERT INTO budgets (category, monthly_limit_paise) VALUES (?, ?) "
                         "ON CONFLICT(category) DO UPDATE SET monthly_limit_paise = excluded.monthly_limit_paise",
                         (category, monthly_limit_paise))


def budgets() -> dict[str, int]:
    with connect() as conn:
        return dict(conn.execute("SELECT category, monthly_limit_paise FROM budgets").fetchall())


# --- watch rules ------------------------------------------------------------

def add_rule(kind: str, params: dict) -> int:
    with connect() as conn:
        cur = conn.execute("INSERT INTO watch_rules (kind, params_json, created_ts) VALUES (?, ?, ?)",
                           (kind, json.dumps(params, ensure_ascii=False), int(time.time())))
        return int(cur.lastrowid)


def rules(enabled_only: bool = False) -> list[dict]:
    sql = "SELECT id, kind, params_json, created_ts, enabled FROM watch_rules"
    if enabled_only:
        sql += " WHERE enabled = 1"
    with connect() as conn:
        rows = conn.execute(sql + " ORDER BY id").fetchall()
    return [{"id": r[0], "kind": r[1], "params": json.loads(r[2]), "created_ts": r[3], "enabled": bool(r[4])}
            for r in rows]


def remove_rule(rule_id: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM watch_rules WHERE id = ?", (rule_id,)).rowcount > 0


# --- cursors ----------------------------------------------------------------

def get_cursor(name: str, default: str | None = None) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM cursors WHERE name = ?", (name,)).fetchone()
    return row[0] if row else default


def set_cursor(name: str, value: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO cursors (name, value) VALUES (?, ?) "
                     "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (name, value))


# --- scam tripwire memory -----------------------------------------------------

def add_events(events: list[dict]) -> None:
    """Remember tripwire events (kind, time, detail without message text); older than 30 days are dropped."""
    now = int(time.time())
    with connect() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO events (key, ts, kind, detail_json) VALUES (?, ?, ?, ?)",
            [(f"{e['kind']}:{e['ts']}:{json.dumps(e['detail'], sort_keys=True)}", int(e["ts"]), e["kind"],
              json.dumps(e["detail"], ensure_ascii=False)) for e in events])
        conn.execute("DELETE FROM events WHERE ts < ?", (now - EVENT_KEEP_DAYS * 86400,))


def events(since_ts: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT ts, kind, detail_json FROM events WHERE ts >= ? ORDER BY ts", (since_ts,)).fetchall()
    return [{"ts": r[0], "kind": r[1], "detail": json.loads(r[2])} for r in rows]


def add_label(incident: str | None, signature: str, verdict: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO labels (incident, signature, verdict, ts) VALUES (?, ?, ?, ?)",
                     (incident, signature, verdict, int(time.time())))


def labels() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT incident, signature, verdict, ts FROM labels ORDER BY id").fetchall()
    return [{"incident": r[0], "signature": r[1], "verdict": r[2], "ts": r[3]} for r in rows]


def trust_numbers(numbers: list[str]) -> None:
    """Numbers (last 10 digits) the family marked as safe, e.g. the courier who always calls."""
    with connect() as conn:
        conn.executemany("INSERT OR REPLACE INTO trusted_numbers (number, ts) VALUES (?, ?)",
                         [(n, int(time.time())) for n in numbers if n])


def trusted_numbers() -> set[str]:
    with connect() as conn:
        return {r[0] for r in conn.execute("SELECT number FROM trusted_numbers")}


def add_verification(number: str, name: str | None, code: str) -> int:
    with connect() as conn:
        cur = conn.execute("INSERT INTO verifications (number, name, code, ts) VALUES (?, ?, ?, ?)",
                           (number, name, code, int(time.time())))
        return int(cur.lastrowid)


def verification(vid: int | None = None) -> dict | None:
    """One verification by id, or the newest one."""
    sql = "SELECT id, number, name, code, ts FROM verifications "
    with connect() as conn:
        row = (conn.execute(sql + "WHERE id = ?", (vid,)) if vid is not None
               else conn.execute(sql + "ORDER BY id DESC LIMIT 1")).fetchone()
    return dict(zip(("id", "number", "name", "code", "ts"), row)) if row else None


# --- receipts (hash-chained, so an edit or a deleted row shows) ---------------

GENESIS = "0" * 64


def _chain_hash(prev: str, ts: int, record_json: str) -> str:
    return hashlib.sha256(f"{prev}\n{ts}\n{record_json}".encode("utf-8")).hexdigest()


def add_receipt(record: dict) -> dict:
    """Append one receipt; its hash covers the previous receipt's hash."""
    ts = int(time.time())
    body = json.dumps(record, ensure_ascii=False, sort_keys=True)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")   # take the write lock before reading the last hash
        row = conn.execute("SELECT hash FROM receipts ORDER BY id DESC LIMIT 1").fetchone()
        prev = row[0] if row else GENESIS
        digest = _chain_hash(prev, ts, body)
        cur = conn.execute("INSERT INTO receipts (ts, record_json, prev_hash, hash) VALUES (?, ?, ?, ?)",
                           (ts, body, prev, digest))
        return {"id": int(cur.lastrowid), "ts": ts, "hash": digest, **record}


def receipts(since_ts: int = 0, limit: int = 200) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT id, ts, record_json, hash FROM receipts WHERE ts >= ? ORDER BY id DESC LIMIT ?",
                            (since_ts, limit)).fetchall()
    return [{"id": r[0], "ts": r[1], "hash": r[3], **json.loads(r[2])} for r in rows]


def verify_receipts() -> tuple[bool, int | None]:
    """(intact, first broken id). Recomputes the whole chain."""
    prev = GENESIS
    with connect() as conn:
        for rid, ts, body, prev_hash, digest in conn.execute(
                "SELECT id, ts, record_json, prev_hash, hash FROM receipts ORDER BY id"):
            if prev_hash != prev or _chain_hash(prev, ts, body) != digest:
                return False, rid
            prev = digest
    return True, None
