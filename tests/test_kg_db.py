"""kg.db helpers: connection, reset, insert and the canonical dump."""

import sqlite3

import pytest

from backend.kg import db


def doc(i="d1"):
    return {"id": i, "kind": "article", "source": "ilboursa", "url": "https://x/" + i, "title": None, "published_at": None, "as_of": None}


def claim(**kw):
    return {"subject": "a", "predicate": "MENTIONS", "object": "b", "key": "", "qualifiers": {"count": 1}, "as_of": None, "valid_from": None,
            "valid_to": None, "document_id": "d1", "source_url": "https://x", "evidence": "e", "method": "gazetteer", "method_version": "1",
            "status": "auto", **kw}


def fresh(path=":memory:"):
    conn = db.connect(path)
    db.reset(conn)
    return conn


def test_connect_memory_and_file(tmp_path):
    conn = fresh()
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1 and conn.row_factory is sqlite3.Row
    f = db.connect(tmp_path / "kg.db")
    assert f.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_reset_drops_everything():
    conn = fresh()
    db.insert(conn, "documents", [doc()])
    db.insert(conn, "claims", [claim()])
    db.reset(conn)
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0 and conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0


def test_insert_encodes_json_and_enforces_foreign_key():
    conn = fresh()
    db.insert(conn, "documents", [doc()])
    db.insert(conn, "claims", [claim(qualifiers={"role": "Président", "interim": False})])
    assert conn.execute("SELECT qualifiers FROM claims").fetchone()[0] == '{"interim": false, "role": "Président"}'
    with pytest.raises(sqlite3.IntegrityError):
        db.insert(conn, "claims", [claim(document_id="missing")])


def test_dump_ignores_row_order_and_autoincrement_ids():
    a, b = fresh(), fresh()
    for conn, order in ((a, [1, 2]), (b, [2, 1])):
        db.insert(conn, "documents", [doc()])
        db.insert(conn, "claims", [claim(object=f"o{i}") for i in order])
    assert db.dump(a) == db.dump(b)
    db.insert(b, "claims", [claim(object="o3")])
    assert db.dump(a) != db.dump(b)
