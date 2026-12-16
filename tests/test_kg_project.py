import json
import sqlite3
from pathlib import Path

import pytest

from backend.kg.project import project, redirects

SCHEMA = Path(__file__).parent.parent / "backend" / "kg" / "schema.sql"
D1, D2 = "2026-10-17", "2026-12-16"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(SCHEMA.read_text())
    return c


def entity(c, eid, type_="Company", status="active", origin="ilboursa-table", merged_into=None, props=None):
    labels = ["Company", type_] if type_ in ("Bank",) else [type_]
    c.execute(
        "INSERT INTO entities VALUES (?,?,?,?,?,?,?,?)",
        (eid, type_, json.dumps(labels), eid.split(":")[1], json.dumps(props or {}), status, merged_into, origin),
    )


def doc(c, did, kind="company_page", as_of=None, **kw):
    c.execute(
        "INSERT INTO documents VALUES (?,?,?,?,?,?,?)",
        (did, kind, "ilboursa", kw.get("url", f"https://x/{did}"), kw.get("title"), kw.get("published_at"), as_of),
    )


def claim(c, s, p, o, document, key="", q=None, as_of=None, status="auto", evidence="ev", method="ilboursa-table", url=None):
    c.execute(
        "INSERT INTO claims (subject,predicate,object,key,qualifiers,as_of,document_id,source_url,evidence,method,method_version,status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (s, p, o, key, json.dumps(q or {}), as_of, document, url or f"https://x/{document}", evidence, method, "1", status),
    )


@pytest.fixture
def bte(conn):
    """Two snapshots of one company page."""
    entity(conn, "ticker:BTE")
    for pid in ("person:a", "person:b", "person:h"):
        entity(conn, pid, "Person")
    doc(conn, "p1", as_of=D1)
    doc(conn, "p2", as_of=D2)
    return conn


def by_rel(edges, rel):
    return [e for e in edges if e["rel"] == rel]


def test_status_filtering_and_needs_review(conn):
    entity(conn, "ticker:A")
    entity(conn, "person:x", "Person", status="needs_review")
    entity(conn, "person:r", "Person", status="rejected")
    entity(conn, "person:ok", "Person")
    doc(conn, "d", as_of=D1)
    claim(conn, "person:x", "HOLDS_ROLE_AT", "ticker:A", "d", q={"role": "PDG"}, key=f"PDG@{D1}")
    claim(conn, "person:r", "HOLDS_ROLE_AT", "ticker:A", "d", q={"role": "PDG"}, key=f"PDG@{D1}")
    claim(conn, "person:ok", "HOLDS_ROLE_AT", "ticker:A", "d", q={"role": "DG"}, key=f"DG@{D1}", status="rejected")
    claim(conn, "person:ok", "HOLDS_ROLE_AT", "ticker:A", "d", q={"role": "CFO"}, key=f"CFO@{D1}", status="needs_review")
    claim(conn, "person:ok", "HOLDS_ROLE_AT", "ticker:A", "d", q={"role": "CTO"}, key=f"CTO@{D1}", status="accepted")
    nodes, edges, stats = project(conn)
    assert {e["source"] for e in edges} == {"person:x", "person:ok"}
    assert [e["props"]["role"] for e in edges if e["source"] == "person:ok"] == ["CTO"]
    byid = {n["id"]: n for n in nodes}
    assert byid["person:x"]["props"]["needs_review"] is True
    assert "person:r" not in byid
    assert stats["entities_by_status"] == {"active": 2, "needs_review": 1, "rejected": 1}


def test_merge_chain_and_dangling(conn):
    entity(conn, "ticker:A")
    entity(conn, "person:old", "Person", status="merged", merged_into="person:mid")
    entity(conn, "person:mid", "Person", status="merged", merged_into="person:new")
    entity(conn, "person:new", "Person")
    entity(conn, "person:gone", "Person", status="merged", merged_into="person:missing")
    doc(conn, "d", kind="sector_page")
    claim(conn, "person:old", "PART_OF_GROUP", "ticker:A", "d")
    claim(conn, "person:gone", "PART_OF_GROUP", "ticker:A", "d")
    nodes, edges, _ = project(conn)
    assert [(e["source"], e["target"]) for e in edges] == [("person:new", "ticker:A")]
    assert {n["id"] for n in nodes} == {"person:new", "ticker:A"}  # merged ids are never nodes


def test_merge_cycle_raises(conn):
    entity(conn, "person:a", "Person", status="merged", merged_into="person:b")
    entity(conn, "person:b", "Person", status="merged", merged_into="person:a")
    with pytest.raises(ValueError, match="merge cycle"):
        project(conn)
    with pytest.raises(ValueError, match="person:a -> person:b -> person:a"):
        redirects({"person:a": {"status": "merged", "merged_into": "person:b"}, "person:b": {"status": "merged", "merged_into": "person:a"}})


def test_merge_to_rejected_drops_claims(conn):
    entity(conn, "ticker:A")
    entity(conn, "person:bad", "Person", status="rejected")
    entity(conn, "person:dup", "Person", status="merged", merged_into="person:bad")
    doc(conn, "d")
    claim(conn, "person:dup", "PART_OF_GROUP", "ticker:A", "d")
    assert project(conn)[1] == []


def test_role_change_becomes_two_intervals(bte):
    c = bte
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p1", key=f"Directeur Général@{D1}", q={"role": "Directeur Général", "role_type": "CEO", "interim": False})
    role_b = "Directeur Général par intérim"
    claim(c, "person:b", "HOLDS_ROLE_AT", "ticker:BTE", "p2", key=f"{role_b}@{D2}", q={"role": role_b, "role_type": "CEO", "interim": True})
    _, edges, stats = project(c)
    a, b = by_rel(edges, "HOLDS_ROLE_AT")
    assert (a["source"], a["props"]["ended_before"], a["props"]["current"]) == ("person:a", D2, False)
    assert (a["props"]["first_seen"], a["props"]["last_seen"]) == (D1, D1)
    assert (b["source"], b["props"]["ended_before"], b["props"]["current"], b["props"]["interim"]) == ("person:b", None, True, True)
    assert b["key"] == f"directeur general par interim@{D2}"
    assert stats["snapshot_facts"] == {"current": 1, "ended": 1, "unknown": 0}


def test_unchanged_ownership_is_one_edge(bte):
    c = bte
    for d in ("p1", "p2"):
        claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", d, key=D1 if d == "p1" else D2, q={"pct": 12.5}, evidence=f"row {d}")
    _, edges, _ = project(c)
    (e,) = by_rel(edges, "OWNS_SHARES")
    p = e["props"]
    assert (p["first_seen"], p["last_seen"], p["ended_before"], p["current"], p["pct"]) == (D1, D2, None, True, 12.5)
    assert e["key"] == D1
    assert p["evidence"] == ["row p1", "row p2"]


def test_pct_change_gives_two_edges(bte):
    c = bte
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p1", key=D1, q={"pct": 10})
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p2", key=D2, q={"pct": 11})
    _, edges, _ = project(c)
    e1, e2 = by_rel(edges, "OWNS_SHARES")
    assert (e1["props"]["pct"], e1["props"]["ended_before"], e1["props"]["current"]) == (10, D2, False)
    assert (e2["props"]["pct"], e2["props"]["first_seen"], e2["props"]["current"]) == (11, D2, True)


def test_gap_snapshot_splits_the_run(conn):
    entity(conn, "ticker:BTE")
    entity(conn, "person:h", "Person")
    for i, d in enumerate(("2026-10-01", "2026-11-01", "2026-12-01")):
        doc(conn, f"p{i}", as_of=d)
    claim(conn, "person:h", "OWNS_SHARES", "ticker:BTE", "p0", key="2026-10-01", q={"pct": 5})
    claim(conn, "person:h", "OWNS_SHARES", "ticker:BTE", "p2", key="2026-12-01", q={"pct": 5})
    claim(conn, "person:h", "HOLDS_ROLE_AT", "ticker:BTE", "p1", key="x@2026-11-01", q={"role": "x"})  # p1 is a snapshot day
    _, edges, _ = project(conn)
    own = by_rel(edges, "OWNS_SHARES")
    assert [(e["props"]["first_seen"], e["props"]["ended_before"]) for e in own] == [("2026-10-01", "2026-11-01"), ("2026-12-01", None)]


def test_duplicate_holder_stays_separate(bte):
    c = bte
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p1", key=D1, q={"pct": 3})
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p1", key=f"{D1}#2", q={"pct": 4})
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p2", key=D2, q={"pct": 3})
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p2", key=f"{D2}#2", q={"pct": 4})
    _, edges, _ = project(c)
    first, second = by_rel(edges, "OWNS_SHARES")
    assert (first["key"], first["props"]["pct"]) == (D1, 3)
    assert (second["key"], second["props"]["pct"]) == (f"{D1}#2", 4)
    assert second["props"]["last_seen"] == D2


def test_grouping_lists_and_newest_qualifier(conn):
    entity(conn, "ticker:A")
    entity(conn, "ticker:B")
    doc(conn, "d1", kind="article", as_of=None)
    doc(conn, "d2", kind="article")
    claim(conn, "ticker:A", "HAS_FINANCIALS", "ticker:B", "d1", key="2025", q={"v": 1}, as_of="2026-01-01", evidence="z", method="m2", url="https://u/2")
    claim(conn, "ticker:A", "HAS_FINANCIALS", "ticker:B", "d2", key="2025", q={"v": 2}, as_of="2026-03-01", evidence="a", method="m1", url="https://u/1")
    claim(conn, "ticker:A", "HAS_FINANCIALS", "ticker:B", "d2", key="2025", q={"v": 0}, as_of="2025-01-01", evidence="a", method="m1", url="https://u/1")
    _, edges, _ = project(conn)
    (e,) = edges
    assert e["props"] == {"v": 2, "sources": ["https://u/1", "https://u/2"], "evidence": ["a", "z"], "methods": ["m1", "m2"]}


def test_article_nodes_and_orphans(conn):
    entity(conn, "ticker:A")
    entity(conn, "institution:bct", "Institution", origin="curated")
    entity(conn, "institution:other", "Institution", origin="gazetteer")  # not curated, no edge: no node
    entity(conn, "person:p", "Person", status="needs_review", origin="curated")  # curated but not active: no node
    doc(conn, "article:1", kind="article", title="Titre", published_at="2026-12-01", url="https://n/1")
    doc(conn, "article:2", kind="article", url="https://n/2")  # no projected claim
    claim(conn, "article:1", "MENTIONS", "ticker:A", "article:1", q={"count": 2})
    claim(conn, "article:2", "MENTIONS", "person:missing", "article:2")
    nodes, edges, stats = project(conn)
    byid = {n["id"]: n for n in nodes}
    assert set(byid) == {"article:1", "ticker:A", "institution:bct"}
    art = byid["article:1"]
    assert art["labels"] == ["Article"] and art["type"] == "Article" and art["name"] == "Titre"
    assert art["props"] == {"url": "https://n/1", "source": "ilboursa", "published_at": "2026-12-01", "title": "Titre"}
    assert stats["orphans"] == 1
    assert stats["nodes"] == {"Article": 1, "Company": 1, "Institution": 1}
    assert stats["edges"] == {"MENTIONS": 1}
    assert edges[0]["props"]["count"] == 2


def test_stats_provenance_and_queue(bte):
    c = bte
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p1", key=D1, q={"pct": 3})
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p1", key=f"x@{D1}", q={"role": "x"}, evidence="")
    c.execute("INSERT INTO review_queue (kind, payload) VALUES ('entity', '{}')")
    _, _, stats = project(c)
    assert stats["review_queue"] == 1
    assert stats["with_evidence"] == 0.5 and stats["with_method"] == 1.0


def test_deterministic(bte):
    c = bte
    for i, pid in enumerate(("person:a", "person:b", "person:h")):
        claim(c, pid, "OWNS_SHARES", "ticker:BTE", "p1", key=D1, q={"pct": i})
    first = project(c)
    assert project(c) == first
    nodes, edges, _ = first
    assert nodes == sorted(nodes, key=lambda n: n["id"])
    assert edges == sorted(edges, key=lambda e: (e["source"], e["rel"], e["target"], e["key"]))


def art_doc(c, did, published_at=None):
    doc(c, did, kind="article", published_at=published_at)


def test_article_claim_attaches_inside_interval(bte):
    c = bte
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p1", key=f"DG@{D1}", q={"role": "DG"})
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p2", key=f"DG@{D2}", q={"role": "DG"})
    art_doc(c, "a1", "2026-11-05T10:00:00")  # no claim as_of: dated by published_at
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "a1", q={"role": "DG"}, evidence="art", method="llm:x", url="https://n/a1")
    _, edges, _ = project(c)
    (e,) = by_rel(edges, "HOLDS_ROLE_AT")
    p = e["props"]
    assert (p["first_seen"], p["last_seen"], p["current"]) == (D1, D2, True)
    assert "art" in p["evidence"] and "llm:x" in p["methods"] and "https://n/a1" in p["sources"]


def test_article_claim_outside_intervals_is_unknown(bte):
    c = bte
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p1", key=f"DG@{D1}", q={"role": "DG"})
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p2", key=D2, q={"pct": 1})  # makes D2 a snapshot day where person:a is absent
    for d in ("a1", "a2", "a3"):
        art_doc(c, d)
    claim(c, "person:b", "HOLDS_ROLE_AT", "ticker:BTE", "a1", q={"role": "Administrateur"}, as_of="2026-12-20")
    claim(c, "person:b", "HOLDS_ROLE_AT", "ticker:BTE", "a2", q={"role": "administrateur"}, as_of="2026-12-25")
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "a3", q={"role": "DG"}, as_of="2026-12-30")  # after the interval ended at D2
    _, edges, _ = project(c)
    b = [e for e in by_rel(edges, "HOLDS_ROLE_AT") if e["source"] == "person:b"]
    assert len(b) == 1
    p = b[0]["props"]
    assert (p["first_seen"], p["last_seen"], p["ended_before"], p["current"]) == ("2026-12-20", "2026-12-25", None, None)
    assert b[0]["key"] == "administrateur@2026-12-20"
    page = [e for e in by_rel(edges, "HOLDS_ROLE_AT") if e["source"] == "person:a" and e["props"]["current"] is False]
    assert len(page) == 1 and page[0]["props"]["ended_before"] == D2  # the late article did not extend it


def test_article_neither_ends_page_fact_nor_adds_snapshot_day(bte):
    c = bte
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p1", key=D1, q={"pct": 5})
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "p2", key=D2, q={"pct": 5})
    art_doc(c, "a1")
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "a1", q={"role": "Administrateur"}, as_of="2026-11-01")
    claim(c, "person:h", "OWNS_SHARES", "ticker:BTE", "a1", q={"pct": 9}, as_of="2026-11-02")
    _, edges, _ = project(c)
    (own,) = by_rel(edges, "OWNS_SHARES")  # no extra day split the run, and the in-interval article did not change the value
    assert (own["props"]["ended_before"], own["props"]["pct"], own["props"]["current"]) == (None, 5, True)
    (role,) = by_rel(edges, "HOLDS_ROLE_AT")  # a role seen only in an article is never "ended"
    assert role["props"]["ended_before"] is None and role["props"]["current"] is None


def test_role_case_change_is_not_a_change(bte):
    c = bte
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p1", key=f"x@{D1}", q={"role": "DIRECTEUR GÉNÉRAL", "role_type": "CEO"})
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "p2", key=f"x@{D2}", q={"role": "Directeur Général", "role_type": "CEO"})
    _, edges, _ = project(c)
    (e,) = by_rel(edges, "HOLDS_ROLE_AT")
    assert (e["props"]["first_seen"], e["props"]["last_seen"], e["props"]["current"]) == (D1, D2, True)
    assert e["props"]["role"] == "Directeur Général"  # newest claim's raw form
    assert e["key"] == f"directeur general@{D1}"


def test_claim_without_any_date(bte):
    c = bte
    art_doc(c, "a1")
    claim(c, "person:a", "HOLDS_ROLE_AT", "ticker:BTE", "a1", q={"role": "Administrateur"})
    _, edges, stats = project(c)
    (e,) = by_rel(edges, "HOLDS_ROLE_AT")
    p = e["props"]
    assert (p["first_seen"], p["last_seen"], p["ended_before"], p["current"]) == (None, None, None, None)
    assert e["key"] == "administrateur@"
    assert stats["snapshot_facts"]["unknown"] == 1
