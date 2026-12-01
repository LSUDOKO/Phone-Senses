"""A real encrypted backup and restore against throwaway PostgreSQL servers (pgserver). Skipped when pgserver or
pyrage is not installed:
    uv run --group backend --group postgres --group backup --group dev --with pgserver python -m pytest tests/test_backup.py
"""
from __future__ import annotations

import json
import secrets
import time

import pytest

pgserver = pytest.importorskip("pgserver")
pytest.importorskip("pyrage")
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient                                   # noqa: E402
from sqlalchemy import create_engine, select, text                          # noqa: E402

from backend import auth, backup, main                                      # noqa: E402
from backend.config import Settings                                         # noqa: E402
from backend.db import metadata                                             # noqa: E402

BIN = None


@pytest.fixture(scope="module")
def pg(tmp_path_factory):
    global BIN
    srv = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
    from pgserver import _commands
    BIN = _commands.POSTGRES_BIN_PATH
    srv.psql("CREATE DATABASE source;")
    srv.psql("CREATE DATABASE restored;")
    uri = srv.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)     # ...@/postgres?host=/socket/dir
    yield {name: uri.replace("/postgres?", f"/{name}?", 1) for name in ("source", "restored")}


def _signed(client, device, method, path, body=b""):
    ts, nonce = str(int(time.time())), secrets.token_hex(16)
    return client.request(method, path, content=body, headers={
        "X-PS-Device": device[0], "X-PS-Timestamp": ts, "X-PS-Nonce": nonce, "Content-Type": "application/json",
        "X-PS-Signature": auth.sign(device[1], method, path, ts, nonce, body)})


def test_encrypted_backup_restores_completely(pg, tmp_path):
    key = "k" * 40
    app = main.create_app(Settings(server_key=key, database_url=pg["source"]))
    client = TestClient(app)
    code = client.post("/v1/auth/start", json={"phone": "9000000501"}).json()["dev_code"]
    out = client.post("/v1/auth/verify", json={"phone": "9000000501", "code": code}).json()
    device = (out["device_id"], out["device_secret"])
    _signed(client, device, "POST", "/v1/consent", json.dumps({"agree": True, "name": "Mummy"}).encode())
    _signed(client, device, "POST", "/v1/family", json.dumps({"name": "Raju", "phone": "9000000502"}).encode())
    _signed(client, device, "POST", "/v1/check", json.dumps({"text": "Your KYC expired, account blocked today"}).encode())
    _signed(client, device, "POST", "/v1/feedback", json.dumps({"verdict": "danger", "right": True}).encode())

    public = backup.keygen(tmp_path / "backup.key")
    assert oct((tmp_path / "backup.key").stat().st_mode & 0o777) == "0o600"
    file = backup.dump(pg["source"], public, tmp_path / "out", pg_dump=f"{BIN}/pg_dump")
    sealed = file.read_bytes()
    assert sealed.startswith(b"age-encryption.org/v1") and b"9000000501" not in sealed and b"Raju" not in sealed

    other = backup.keygen(tmp_path / "wrong.key")                          # someone else's key cannot open it
    assert other != public
    with pytest.raises(Exception):
        backup.restore(pg["restored"], tmp_path / "wrong.key", file, pg_restore=f"{BIN}/pg_restore")

    backup.restore(pg["restored"], tmp_path / "backup.key", file, pg_restore=f"{BIN}/pg_restore")
    src, dst = create_engine(pg["source"]), create_engine(pg["restored"])
    with src.connect() as a, dst.connect() as b:
        for table in metadata.sorted_tables:
            assert [tuple(r) for r in a.execute(select(table))] == [tuple(r) for r in b.execute(select(table))], table.name
        assert b.execute(text("select version_num from alembic_version")).scalar() == \
            a.execute(text("select version_num from alembic_version")).scalar()

    restored = TestClient(main.create_app(Settings(server_key=key, database_url=pg["restored"])))
    family = _signed(restored, device, "GET", "/v1/family").json()       # the same phone keeps working after a move
    assert family["members"][0]["name"] == "Raju"
