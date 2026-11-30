"""Encrypted database backups: pg_dump, encrypted to an age public key. Only the owner's private key can open them.

    uv run --extra backup python -m backend.backup keygen  --key-out ~/phone-senses-backup.key   # once, offline
    uv run --extra backup python -m backend.backup dump    --url "$DATABASE_URL" --to age1... --out backups/
    uv run --extra backup python -m backend.backup restore --url "$TARGET_URL" --key ~/phone-senses-backup.key FILE

The files are standard age files: `age -d -i KEY FILE | pg_restore ...` works too. Needs `pg_dump`/`pg_restore`
at least as new as the server (Neon: PostgreSQL 17). The private key must never be stored next to the backups.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import time
from pathlib import Path

import pyrage


def _libpq_url(url: str) -> str:
    """SQLAlchemy URL -> libpq URL ('postgresql+psycopg://' -> 'postgresql://')."""
    scheme, rest = url.split("://", 1)
    return "postgresql://" + rest if scheme.startswith("postgres") else url


def keygen(key_out: Path) -> str:
    """Make a key pair; the private key goes to key_out (mode 600). Returns the public key."""
    identity = pyrage.x25519.Identity.generate()
    fd = os.open(key_out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"# public key: {identity.to_public()}\n{identity}\n")
    return str(identity.to_public())


def dump(url: str, recipient: str, out_dir: Path, pg_dump: str = "pg_dump") -> Path:
    # ponytail: the dump is held in memory; stream through age if the database grows past a few hundred MB
    raw = subprocess.run([pg_dump, "--format=custom", "--no-owner", "--no-privileges", "--dbname", _libpq_url(url)],
                         check=True, capture_output=True, timeout=600).stdout
    sealed = pyrage.encrypt(raw, [pyrage.x25519.Recipient.from_str(recipient.strip())])
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"phone-senses-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}.dump.age"
    path.write_bytes(sealed)
    return path


def _identity(key_file: Path):
    lines = [ln.strip() for ln in key_file.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    return pyrage.x25519.Identity.from_str(lines[0])


def restore(url: str, key_file: Path, backup: Path, pg_restore: str = "pg_restore") -> None:
    """Into an EMPTY database (or one you mean to overwrite: existing objects are dropped first)."""
    raw = pyrage.decrypt(backup.read_bytes(), [_identity(key_file)])
    subprocess.run([pg_restore, "--clean", "--if-exists", "--no-owner", "--no-privileges", "--exit-on-error",
                    "--dbname", _libpq_url(url)], input=raw, check=True, capture_output=True, timeout=600)


def main() -> None:
    p = argparse.ArgumentParser(description="Phone Senses encrypted backups")
    sub = p.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen"); k.add_argument("--key-out", type=Path, required=True)
    d = sub.add_parser("dump"); d.add_argument("--url", default=os.environ.get("DATABASE_URL"))
    d.add_argument("--to", default=os.environ.get("BACKUP_AGE_RECIPIENT"), help="age public key (age1...)")
    d.add_argument("--out", type=Path, default=Path("backups"))
    r = sub.add_parser("restore"); r.add_argument("--url", required=True); r.add_argument("--key", type=Path, required=True)
    r.add_argument("file", type=Path)
    a = p.parse_args()
    if a.cmd == "keygen":
        print("public key (put it in the BACKUP_AGE_RECIPIENT secret):", keygen(a.key_out))
        print(f"private key written to {a.key_out}. Keep it offline and never next to the backups.")
    elif a.cmd == "dump":
        if not a.url or not a.to:
            p.error("dump needs --url (or DATABASE_URL) and --to (or BACKUP_AGE_RECIPIENT)")
        print(dump(a.url, a.to, a.out))
    else:
        restore(a.url, a.key, a.file)
        print("restored")


if __name__ == "__main__":
    main()
