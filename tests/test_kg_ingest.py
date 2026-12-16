"""Ledger ingest on small in-memory fixtures (the real gazetteer, no network, no Neo4j)."""

import hashlib
import json

from backend.extraction.gazetteer import GAZETTEER
from backend.kg import db, ingest
from tests.test_ilboursa_loader import company

GAZ = json.loads(GAZETTEER.read_text(encoding="utf-8"))
URL = "https://www.ilboursa.com/marches/biat_9"
SENTENCE = "La BIAT a nommé Mr Ali Ben Salah au poste de directeur général."
ARTICLE = {"id": hashlib.sha1(URL.encode()).hexdigest(), "url": URL, "source": "ilboursa", "title": "BIAT : nomination", "lead": "",
           "body_text": SENTENCE, "published_at": "2026-12-01T09:00:00+01:00"}


def snap(day, role, name="Mr Feriel Chabrak", pct=10.0):
    c = company("BIAT", "BIAT", leaders=[{"role": role, "name": name}], shareholders=[{"holder": "SICAV Avenir", "pct": pct}, {"holder": "Groupe Mabrouk", "pct": 5.0}])
    c["scraped_at"] = f"2026-{day}T10:00:00+01:00"
    return c


COMPANIES = [snap("10-17", "Directeur Général"), snap("12-16", "Directeur Général ( Par Intérim )", "Mr Taoufik Khemissi"),
             {"kind": "sector", "ticker": "BIAT", "sector": "BANQUES", "scraped_at": "2026-12-16T10:00:00+01:00"}]


def fragment(**kw):
    edge = {"source": "person:taoufik-khemissi", "rel": "HOLDS_ROLE_AT", "target": "ticker:BIAT", "key": "Président",
            "props": {"role": "Président", "evidence": [SENTENCE]}, "sources": [URL]}
    f = {"article_id": "article:" + ARTICLE["id"], "url": URL, "nodes": [], "edges": [edge, {**edge, "source": "person:unknown-man"}],
         "queue": [{"kind": "entity", "name": "Ali Ben Salah", "type": "Person", "article_id": "x", "url": URL},
                   {"kind": "relation", "source": "Ali", "rel": "HOLDS_ROLE_AT", "target": "BIAT", "evidence": SENTENCE, "url": URL}],
         "dropped": 0, **kw}
    return f


def build(tmp_path, fragments=(), curated=None):
    ext, cur = tmp_path / "extracted", tmp_path / "curated"
    ext.mkdir(exist_ok=True)
    cur.mkdir(exist_ok=True)
    (ext / "claude.jsonl").write_text("".join(json.dumps(f) + "\n" for f in fragments), encoding="utf-8")
    for name, rows in (curated or {}).items():
        (cur / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    conn = db.connect(":memory:")
    db.reset(conn)
    stats = ingest.run(conn, companies=COMPANIES, articles=[ARTICLE], extracted_dir=ext, curated_dir=cur, gazetteer=GAZ)
    return conn, stats


def test_ilboursa_claims_have_documents_evidence_and_qualifiers(tmp_path):
    conn, stats = build(tmp_path)
    roles = conn.execute("SELECT subject, key, qualifiers, as_of, evidence, document_id FROM claims WHERE predicate='HOLDS_ROLE_AT' ORDER BY as_of").fetchall()
    assert [r["subject"] for r in roles] == ["person:feriel-chabrak", "person:taoufik-khemissi"]
    assert json.loads(roles[1]["qualifiers"]) == {"role": "Directeur Général ( Par Intérim )", "role_type": "CEO", "interim": True}
    assert roles[1]["evidence"] == "Dirigeants: Directeur Général ( Par Intérim ) : Mr Taoufik Khemissi" and roles[1]["key"].endswith("@2026-12-16")
    url = "https://www.ilboursa.com/marches/societe/BIAT"
    assert roles[0]["document_id"] == f"page:{hashlib.sha1(url.encode()).hexdigest()}:2026-10-17"
    own = conn.execute("SELECT evidence FROM claims WHERE predicate='OWNS_SHARES' AND as_of='2026-12-16' ORDER BY evidence").fetchall()
    assert [r[0] for r in own] == ["Principaux actionnaires: Groupe Mabrouk*5.0", "Principaux actionnaires: SICAV Avenir*10.0"]
    sector = conn.execute("SELECT as_of, evidence, document_id FROM claims WHERE predicate='IN_SECTOR'").fetchone()
    assert (sector["as_of"], sector["evidence"]) == ("2026-12-16", "Secteur: BANQUES") and conn.execute(
        "SELECT kind FROM documents WHERE id = ?", (sector["document_id"],)).fetchone()[0] == "sector_page"
    assert stats["claims_without_evidence"] == 0
    assert dict(conn.execute("SELECT kind, COUNT(*) FROM documents GROUP BY kind").fetchall())["company_page"] == 2  # one per snapshot day


def test_fund_holder_is_needs_review_entity(tmp_path):
    conn, _ = build(tmp_path)
    e = conn.execute("SELECT type, status, origin FROM entities WHERE id = 'fund:sicav-avenir'").fetchone()
    assert tuple(e) == ("Fund", "needs_review", "ilboursa-table")


def test_gazetteer_claims_and_institutions_as_curated_entities(tmp_path):
    conn, stats = build(tmp_path)
    m = conn.execute("SELECT qualifiers, evidence, document_id, method FROM claims WHERE predicate='MENTIONS' AND object='ticker:BIAT'").fetchone()
    assert json.loads(m["qualifiers"]) == {"count": 2} and m["evidence"].startswith("BIAT") and m["document_id"] == "article:" + ARTICLE["id"]
    a = conn.execute("SELECT evidence FROM claims WHERE method='gazetteer' AND predicate='ABOUT'").fetchone()
    assert a[0] == "BIAT : nomination"
    assert conn.execute("SELECT origin, status, name FROM entities WHERE id='institution:bct'").fetchone()[:] == ("curated", "active", "Banque Centrale de Tunisie")
    assert stats["gazetteer"]["claims"]["auto"] >= 2


def test_llm_fragments_resolve_known_endpoints_and_queue_the_rest(tmp_path):
    before, _ = build(tmp_path)
    ents = db.dump(before).split("## documents")[0]
    conn, stats = build(tmp_path, [fragment(model="claude-x", prompt_version="1")])
    # person:taoufik-khemissi exists (ilboursa leader), person:unknown-man does not
    (c,) = conn.execute("SELECT * FROM claims WHERE method LIKE 'llm:%'").fetchall()
    assert (c["method"], c["method_version"], c["subject"], c["evidence"], c["as_of"]) == ("llm:claude/claude-x", "1", "person:taoufik-khemissi", SENTENCE, "2026-12-01")
    kinds = sorted((r["kind"], r["name"]) for r in conn.execute("SELECT kind, name FROM review_queue"))
    assert kinds == [("claim", None), ("claim", None), ("entity", "Ali Ben Salah")] and stats["review_queue"] == 3
    unknown = [json.loads(r[0]) for r in conn.execute("SELECT payload FROM review_queue WHERE kind='claim'")]
    assert any(p.get("subject") == "person:unknown-man" for p in unknown)
    assert db.dump(conn).split("## documents")[0] == ents  # the fragment created no entity and no alias
    assert conn.execute("SELECT COUNT(*) FROM entities WHERE origin='llm'").fetchone()[0] == 0


def test_old_fragments_without_model_get_defaults(tmp_path):
    conn, _ = build(tmp_path, [fragment()])
    assert conn.execute("SELECT method, method_version FROM claims WHERE method LIKE 'llm:%'").fetchone()[:] == ("llm:claude/unknown", "0")


def test_same_inputs_give_identical_dump(tmp_path):
    frags = [fragment(model="m", prompt_version="1")]
    assert db.dump(build(tmp_path, frags)[0]) == db.dump(build(tmp_path, frags)[0])


def test_curated_merge_and_rejections_apply_at_build(tmp_path):
    curated = {
        "merges": [{"from": "person:feriel-chabrak", "into": "person:f-chabrak", "reason": "r", "date": "d"}],
        "entities": [{"id": "person:f-chabrak", "type": "Person", "name": "Feriel Chabrak"}],
        "rejections": [{"kind": "entity", "id": "group:mabrouk", "reason": "r", "date": "d"},
                       {"kind": "claim", "match": {"subject": "article:" + ARTICLE["id"], "predicate": "ABOUT", "object": "ticker:BIAT"}, "reason": "r", "date": "d"}]}
    conn, _ = build(tmp_path, curated=curated)
    assert conn.execute("SELECT status, merged_into FROM entities WHERE id='person:feriel-chabrak'").fetchone()[:] == ("merged", "person:f-chabrak")
    assert conn.execute("SELECT status FROM entities WHERE id='group:mabrouk'").fetchone()[0] == "rejected"
    assert conn.execute("SELECT status FROM claims WHERE predicate='ABOUT'").fetchone()[0] == "rejected"
    assert conn.execute("SELECT COUNT(*) FROM claims WHERE status='rejected'").fetchone()[0] == 1
