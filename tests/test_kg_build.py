"""End-to-end build (ingest + project) on small files, no network, no Neo4j."""

import json
import sqlite3

from backend.extraction.gazetteer import GAZETTEER
from backend.kg import db
from backend.kg.build import build
from tests.test_kg_ingest import ARTICLE, COMPANIES


def inputs(tmp_path) -> dict:
    companies, articles = tmp_path / "companies.jsonl", tmp_path / "articles.jsonl"
    companies.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in COMPANIES), encoding="utf-8")
    articles.write_text(json.dumps(ARTICLE, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"companies": companies, "articles": articles, "extracted": tmp_path / "none",
            "curated": tmp_path / "none", "gazetteer": GAZETTEER}


def test_build_projects_snapshot_history_and_records_the_run(tmp_path):
    nodes, edges, stats = build(tmp_path / "kg.db", inputs(tmp_path))
    roles = {e["source"]: e["props"] for e in edges if e["rel"] == "HOLDS_ROLE_AT"}
    # the CEO changed between the two snapshots: the old one ended, the interim one is current
    assert roles["person:feriel-chabrak"]["ended_before"] == "2026-12-16" and roles["person:feriel-chabrak"]["current"] is False
    assert roles["person:taoufik-khemissi"]["current"] is True and roles["person:taoufik-khemissi"]["interim"] is True
    # unchanged ownership across both snapshots is one edge, seen from the first to the last
    own = [e["props"] for e in edges if e["rel"] == "OWNS_SHARES"]
    assert {(p["first_seen"], p["last_seen"], p["current"]) for p in own} == {("2026-10-17", "2026-12-16", True)}
    assert stats["projection"]["with_evidence"] == 1.0 and stats["projection"]["with_method"] == 1.0
    assert stats["ingest"]["claims_without_evidence"] == 0
    with sqlite3.connect(tmp_path / "kg.db") as conn:
        (n_runs, recorded) = conn.execute("SELECT COUNT(*), MAX(stats) FROM runs").fetchone()
    assert n_runs == 1 and json.loads(recorded)["projection"]["edges"] == stats["projection"]["edges"]
    assert {n["id"] for n in nodes} >= {"ticker:BIAT", "person:feriel-chabrak", "person:taoufik-khemissi"}


def test_two_builds_give_identical_ledger_and_projection(tmp_path):
    first = build(tmp_path / "a.db", inputs(tmp_path))
    second = build(tmp_path / "b.db", inputs(tmp_path))
    assert first[:2] == second[:2]
    dumps = [db.dump(db.connect(tmp_path / name)) for name in ("a.db", "b.db")]
    assert dumps[0] == dumps[1]
