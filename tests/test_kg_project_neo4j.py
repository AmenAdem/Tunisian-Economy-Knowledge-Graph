"""Integration test for write_neo4j. Needs a throwaway Neo4j: it wipes the whole graph. Set NEO4J_TEST_URI to run."""

import os

import pytest

from backend.kg.project import write_neo4j

URI = os.environ.get("NEO4J_TEST_URI")
pytestmark = pytest.mark.skipif(not URI, reason="NEO4J_TEST_URI not set")

CONN = {
    "uri": URI,
    "user": os.environ.get("NEO4J_TEST_USER", "neo4j"),
    "password": os.environ.get("NEO4J_TEST_PASSWORD", ""),
}

NODES = [
    {"id": "article:1", "labels": ["Article"], "name": "Titre", "type": "Article", "props": {"url": "https://n/1", "title": "Titre"}},
    {"id": "person:a", "labels": ["Person"], "name": "A", "type": "Person", "props": {"needs_review": True, "meta": {"k": [1]}}},
    {"id": "ticker:BIAT", "labels": ["Company", "Bank"], "name": "BIAT", "type": "Bank", "props": {}},
]
EDGES = [
    {"source": "article:1", "rel": "MENTIONS", "target": "ticker:BIAT", "key": "", "props": {"count": 2, "sources": ["https://n/1"], "evidence": ["e"], "methods": ["gazetteer"]}},
    {
        "source": "person:a", "rel": "HOLDS_ROLE_AT", "target": "ticker:BIAT", "key": "PDG@2026-10-17",
        "props": {"first_seen": "2026-10-17", "ended_before": None, "current": True, "sources": ["https://u/2", "https://u/1"], "evidence": ["x"], "methods": ["m"]},
    },
]


@pytest.fixture
def session():
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(CONN["uri"], auth=(CONN["user"], CONN["password"]))
    with driver.session() as s:
        yield s
    driver.close()


def counts(s) -> dict:
    nodes = {r["l"]: r["c"] for r in s.run("MATCH (n:Entity) UNWIND labels(n) AS l RETURN l, count(*) AS c")}
    rels = {r["t"]: r["c"] for r in s.run("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c")}
    return {"nodes": nodes, "rels": rels}


def test_write_and_rebuild(session):
    write_neo4j(NODES, EDGES, **CONN, reset_graph=True)
    first = counts(session)
    assert first["nodes"] == {"Entity": 3, "Article": 1, "Person": 1, "Company": 1, "Bank": 1}
    assert first["rels"] == {"MENTIONS": 1, "HOLDS_ROLE_AT": 1}

    assert session.run("SHOW CONSTRAINTS YIELD name, type WHERE name = 'entity_id' RETURN type").single()["type"] == "UNIQUENESS"
    assert session.run("MATCH (n:Entity) WHERE n.type IS NULL RETURN count(n) AS c").single()["c"] == 0
    person = session.run("MATCH (n:Entity {id: 'person:a'}) RETURN n").single()["n"]
    assert person["needs_review"] is True
    assert person["meta"] == '{"k": [1]}'  # maps are stored as JSON strings

    r = session.run("MATCH (:Person)-[r:HOLDS_ROLE_AT]->(:Bank) RETURN r").single()["r"]
    assert r["sources"] == ["https://u/2", "https://u/1"]  # list order survives
    assert r["current"] is True and r["key"] == "PDG@2026-10-17"
    assert "ended_before" not in r  # null props are not stored

    write_neo4j(NODES, EDGES, **CONN)  # a second full rebuild gives the same graph
    assert counts(session) == first


def test_rejects_unknown_label_and_relation():
    bad_node = [{"id": "x:1", "labels": ["Evil`) DETACH DELETE n //"], "name": "x", "type": "x", "props": {}}]
    with pytest.raises(ValueError, match="unknown label"):
        write_neo4j(bad_node, [], **CONN)
    bad_edge = [{"source": "a", "rel": "KNOWS", "target": "b", "key": "", "props": {}}]
    with pytest.raises(ValueError, match="unknown relation"):
        write_neo4j([], bad_edge, **CONN)
