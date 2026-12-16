"""kg.db access: schema, connection, bulk insert and a canonical dump (stdlib sqlite3 only)."""

import json
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
DUMPED = {  # table -> columns left out of the dump (autoincrement ids)
    "entities": (), "aliases": (), "external_ids": (), "documents": (), "claims": ("id",), "review_queue": ("id",)}


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def reset(conn: sqlite3.Connection) -> None:
    """Drop every table and recreate the schema."""
    conn.commit()  # the pragma is a no-op inside a transaction
    conn.execute("PRAGMA foreign_keys=OFF")  # tables are dropped in any order
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
        conn.execute(f'DROP TABLE "{name}"')
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute("PRAGMA foreign_keys=ON")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else value


def insert(conn: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    """Insert dicts (all with the keys of the first one); dict and list values are stored as JSON."""
    if not rows:
        return
    cols = list(rows[0])
    sql = f'INSERT INTO "{table}" ({", ".join(cols)}) VALUES ({", ".join("?" * len(cols))})'
    conn.executemany(sql, [[encode(r[c]) for c in cols] for r in rows])


def dump(conn: sqlite3.Connection) -> str:
    """Canonical text of the content tables, row order independent: equal text means equal builds."""
    lines = []
    for table, skip in DUMPED.items():
        rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
        lines.append(f"## {table}")
        lines += sorted(json.dumps([r[k] for k in r.keys() if k not in skip], ensure_ascii=False) for r in rows)
    return "\n".join(lines) + "\n"
