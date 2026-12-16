"""Registry: precedence, curated decisions, resolve()."""

import json

from backend.kg import db, registry
from backend.kg.registry import Curated


def fresh():
    conn = db.connect(":memory:")
    db.reset(conn)
    return conn


def put(conn, id, name, type="Company", origin="ilboursa-table", props=None, status="active", aliases=()):
    registry.upsert_entity(conn, id=id, type=type, labels=[type], name=name, props=props, status=status, origin=origin, aliases=list(aliases))


def row(conn, id):
    return dict(conn.execute("SELECT * FROM entities WHERE id = ?", (id,)).fetchone())


def test_load_curated_missing_files_are_empty(tmp_path):
    assert registry.load_curated(tmp_path) == Curated()
    assert registry.load_curated(None) == Curated()
    (tmp_path / "merges.jsonl").write_text('{"from": "a", "into": "b", "reason": "r", "date": "d"}\n\n', encoding="utf-8")
    assert registry.load_curated(tmp_path).merges == [{"from": "a", "into": "b", "reason": "r", "date": "d"}]


def test_curated_wins_over_ilboursa_in_either_order():
    curated = [{"id": "company:x", "type": "Bank", "labels": ["Company", "Bank"], "name": "X Bank", "note": "n"}]
    for curated_first in (True, False):
        conn = fresh()
        steps = ["curated", "scraped"] if curated_first else ["scraped", "curated"]
        for step in steps:
            if step == "curated":
                registry.upsert_curated(conn, curated)
            else:
                put(conn, "company:x", "X SA", props={"a": 1, "note": "scraped"}, status="needs_review")
        e = row(conn, "company:x")
        assert (e["name"], e["type"], e["origin"], e["status"]) == ("X Bank", "Bank", "curated", "active")
        assert json.loads(e["labels"]) == ["Company", "Bank"]
        assert json.loads(e["props"]) == {"a": 1, "note": "n"}  # merged, curated value wins


def test_gazetteer_loses_to_ilboursa_but_alias_is_kept():
    conn = fresh()
    put(conn, "ticker:AB", "AMEN BANK")
    put(conn, "ticker:AB", "Amen", origin="gazetteer")
    assert row(conn, "ticker:AB")["name"] == "AMEN BANK"
    assert registry.resolve(conn, "amen")[0] == "ticker:AB"


def test_merge_redirects_and_copies_aliases():
    conn = fresh()
    put(conn, "person:ghandri-neji", "Ghandri Neji", "Person", aliases=["N. Ghandri"])
    put(conn, "person:neji-ghandri", "Neji Ghandri", "Person")
    stats = registry.apply(conn, Curated(merges=[{"from": "person:ghandri-neji", "into": "person:neji-ghandri", "reason": "r", "date": "d"}]))
    old = row(conn, "person:ghandri-neji")
    assert (old["status"], old["merged_into"], stats["merged"]) == ("merged", "person:neji-ghandri", 1)
    assert registry.resolve(conn, "N. Ghandri") == ("person:neji-ghandri", ["person:neji-ghandri"])
    assert registry.resolve(conn, "Ghandri Neji")[0] == "person:neji-ghandri"


def test_merge_chain_and_missing_source():
    conn = fresh()
    for i in "abc":
        put(conn, f"person:{i}", f"Name {i}", "Person")
    registry.apply(conn, Curated(merges=[{"from": "person:a", "into": "person:b"}, {"from": "person:b", "into": "person:c"}, {"from": "person:zz", "into": "person:c"}]))
    assert registry.resolve(conn, "Name a")[0] == "person:c"
    assert registry.redirect(conn, "person:a") == "person:c"
    assert conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 3


def test_entity_and_claim_rejections():
    conn = fresh()
    put(conn, "company:bad", "Bad")
    db.insert(conn, "documents", [{"id": "d", "kind": "article", "source": "s", "url": "u", "title": None, "published_at": None, "as_of": None}])
    base = {"key": "", "qualifiers": {}, "as_of": None, "valid_from": None, "valid_to": None, "document_id": "d", "source_url": "u",
            "evidence": "e", "method": "m", "method_version": "1", "status": "auto"}
    db.insert(conn, "claims", [{**base, "subject": "a", "predicate": "OWNS_SHARES", "object": "b"}, {**base, "subject": "a", "predicate": "MENTIONS", "object": "b"}])
    stats = registry.apply(conn, Curated(rejections=[
        {"kind": "entity", "id": "company:bad", "reason": "r", "date": "d"},
        {"kind": "claim", "match": {"subject": "a", "predicate": "OWNS_SHARES", "object": "b"}, "reason": "r", "date": "d"}]))
    assert row(conn, "company:bad")["status"] == "rejected"
    assert dict(conn.execute("SELECT predicate, status FROM claims").fetchall()) == {"OWNS_SHARES": "rejected", "MENTIONS": "auto"}
    assert (stats["rejected_entities"], stats["rejected_claims"]) == (1, 1)
    assert registry.resolve(conn, "Bad") == (None, [])


def test_resolve_ambiguous_and_types():
    conn = fresh()
    put(conn, "company:sam", "SAM")
    put(conn, "person:sam", "Sam", "Person")
    assert registry.resolve(conn, "sam") == (None, ["company:sam", "person:sam"])
    assert registry.resolve(conn, "SAM", types=["Person"]) == ("person:sam", ["person:sam"])
    assert registry.resolve(conn, "nobody") == (None, [])
