"""
Build kg.db from the clean corpus, the LLM fragments and the curated files (docs/design-claims-ledger.md).

    python -m backend.kg.ingest [--db data/kg.db]     # resets the db, ingests, prints the stats as JSON

Each adapter only inserts rows; the one upsert is the entity registry (curated > ilboursa-table > gazetteer > llm).
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

from backend.ingestion import articles_loader, ilboursa_loader
from backend.kg import db, registry
from backend.ontology_v2 import Label, Rel, norm

EXTRACTED = Path("scraper/data/extracted")
CURATED = Path("backend/registry/curated")
GAZETTEER = Path("backend/registry/gazetteer.json")
VERSIONS = {"ilboursa-table": "1", "gazetteer": "1"}
PAGE_KINDS = [("/marches/societe/", "company_page"), ("/marches/secteur/", "sector_page"), ("news_valeur", "news_listing")]
SITES = ("ilboursa", "businessnews", "webmanagercenter")


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def day(stamp: str | None) -> str | None:
    return stamp[:10] if stamp else None


def article_doc(id: str, url: str, title: str | None, source: str | None, published_at: str | None) -> dict:
    source = source or next((s for s in SITES if s in url), re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", url))
    return {"id": id, "kind": "article", "source": source, "url": url, "title": title if title != url else None,
            "published_at": published_at, "as_of": None}


def institutions(gazetteer: dict) -> list[dict]:
    """Gazetteer institutions are curated entities: the first alias is the display name."""
    return [{"id": i, "type": "Institution", "name": a[0], "aliases": a[1:], "source": "gazetteer.json"}
            for i, a in gazetteer["institutions"].items()]


def claim(edge, *, document_id: str, as_of: str | None, evidence: str, method: str, version: str, qualifiers: dict) -> dict:
    return {"subject": edge.source, "predicate": edge.rel.value, "object": edge.target, "key": edge.key, "qualifiers": qualifiers,
            "as_of": as_of, "valid_from": None, "valid_to": None, "document_id": document_id, "source_url": edge.sources[0],
            "evidence": evidence, "method": method, "method_version": version, "status": "auto"}


def page_doc(url: str, as_of: str) -> dict:
    kind = next(k for part, k in PAGE_KINDS if part in url)
    return {"id": f"page:{sha1(url)}:{as_of}", "kind": kind, "source": "ilboursa", "url": url, "title": None, "published_at": None, "as_of": as_of}


def ilboursa_adapter(conn, companies: list[dict], articles: list[dict], docs: dict, claims: list[dict]) -> None:
    nodes, edges = ilboursa_loader.build(companies, articles)
    for n in sorted(nodes.values(), key=lambda n: n.id):
        if Label.ARTICLE in n.labels:  # articles are documents; the node's name is its title
            docs.setdefault(n.id, article_doc(n.id, n.props["url"], n.name, n.props.get("source"), n.props.get("published_at")))
            continue
        props = {k: v for k, v in n.props.items() if k != "needs_review"}
        registry.upsert_entity(conn, id=n.id, type=n.labels[-1].value, labels=[lbl.value for lbl in n.labels], name=n.name, props=props,
                               status="needs_review" if n.props.get("needs_review") else "active", origin="ilboursa-table")
        for scheme, value in (("ticker", n.props.get("ticker")), ("isin", n.props.get("isin"))):
            if value:
                conn.execute("INSERT OR IGNORE INTO external_ids (entity_id, scheme, value) VALUES (?, ?, ?)", (n.id, scheme, value))
    for e in edges:
        ticker = next((x for x in (e.source, e.target) if x.startswith("ticker:")), None)
        as_of = e.props.get("as_of") or nodes[ticker].props["as_of"]  # IN_SECTOR, HAS_FINANCIALS, ABOUT: the company's latest snapshot
        doc = page_doc(e.sources[0], as_of)
        docs.setdefault(doc["id"], doc)
        q = {k: v for k, v in e.props.items() if k not in ("evidence", "as_of")}
        claims.append(claim(e, document_id=doc["id"], as_of=as_of, evidence=e.props["evidence"], method="ilboursa-table",
                            version=VERSIONS["ilboursa-table"], qualifiers=q))


def gazetteer_adapter(conn, companies: list[dict], articles: list[dict], gazetteer: dict, docs: dict, claims: list[dict]) -> None:
    for ticker, aliases in sorted(gazetteer["companies"].items()):  # only for tickers that ilboursa created
        if conn.execute("SELECT 1 FROM entities WHERE id = ?", (f"ticker:{ticker}",)).fetchone():
            for alias in aliases:
                registry.add_alias(conn, f"ticker:{ticker}", alias, "gazetteer")
    nodes, edges = articles_loader.build(articles, companies)
    for n in nodes.values():
        if Label.ARTICLE in n.labels:
            docs.setdefault(n.id, article_doc(n.id, n.props["url"], n.name, n.props.get("source"), n.props.get("published_at")))
    for e in edges:
        title = docs[e.source]["title"] or docs[e.source]["url"]
        q = {"count": e.props["count"]} if e.rel == Rel.MENTIONS else {}
        claims.append(claim(e, document_id=e.source, as_of=day(docs[e.source]["published_at"]), evidence=e.props.get("evidence") or title,
                            method="gazetteer", version=VERSIONS["gazetteer"], qualifiers=q))


def llm_adapter(conn, extracted_dir: Path | None, articles: list[dict], docs: dict, claims: list[dict], queue: list[dict],
                rejected_names: frozenset[str] = frozenset()) -> None:
    """Fragments never create entities: an edge whose endpoints are not both known goes to the review queue."""
    exists = lambda i: conn.execute("SELECT 1 FROM entities WHERE id = ? AND status != 'rejected'", (i,)).fetchone() is not None  # noqa: E731
    clean = {"article:" + a["id"]: a for a in articles}
    files = sorted(p for p in Path(extracted_dir).glob("*.jsonl") if p.stem != "review_queue") if extracted_dir and Path(extracted_dir).exists() else []
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            f = json.loads(line) if line.strip() else None
            if not f:
                continue
            method, version = f"llm:{path.stem}/{f.get('model', 'unknown')}", str(f.get("prompt_version", "0"))
            a = clean.get(f["article_id"], {})
            doc = docs.setdefault(f["article_id"], article_doc(f["article_id"], f["url"], a.get("title"), a.get("source"), a.get("published_at")))
            for q in f.get("queue", []):
                is_entity = q.get("kind") == "entity"
                if is_entity and norm(q["name"]) in rejected_names:  # a human said this name is not an entity
                    continue
                queue.append({"kind": "entity" if is_entity else "claim", "name": q.get("name"), "norm": norm(q["name"]) if is_entity else None,
                              "type_guess": q.get("type"), "payload": q, "document_id": doc["id"], "evidence": q.get("evidence"), "method": method})
            for e in f.get("edges", []):
                props = {k: v for k, v in e["props"].items() if k != "evidence"}
                for evidence in e["props"].get("evidence") or [""]:
                    c = {"subject": e["source"], "predicate": e["rel"], "object": e["target"], "key": e.get("key", ""), "qualifiers": props,
                         "as_of": day(doc["published_at"]), "valid_from": None, "valid_to": None, "document_id": doc["id"],
                         "source_url": e["sources"][0], "evidence": evidence, "method": method, "method_version": version, "status": "auto"}
                    if evidence and exists(e["source"]) and exists(e["target"]):
                        claims.append(c)
                    else:
                        queue.append({"kind": "claim", "name": None, "norm": None, "type_guess": None, "payload": c,
                                      "document_id": doc["id"], "evidence": evidence, "method": method})


def stats(conn) -> dict:
    out: dict = {}
    for (method,) in conn.execute("SELECT DISTINCT method FROM claims ORDER BY method"):
        by_status = dict(conn.execute("SELECT status, COUNT(*) FROM claims WHERE method = ? GROUP BY status ORDER BY status", (method,)).fetchall())
        (docs,) = conn.execute("SELECT COUNT(DISTINCT document_id) FROM claims WHERE method = ?", (method,)).fetchone()
        origin = method.split(":")[0]
        ents = dict(conn.execute("SELECT status, COUNT(*) FROM entities WHERE origin = ? GROUP BY status ORDER BY status", (origin,)).fetchall())
        out[method] = {"documents": docs, "entities": ents, "claims": by_status}
    out["curated"] = {"entities": dict(conn.execute("SELECT status, COUNT(*) FROM entities WHERE origin = 'curated' GROUP BY status ORDER BY status").fetchall())}
    out["review_queue"] = conn.execute("SELECT COUNT(*) FROM review_queue").fetchone()[0]
    out["claims_without_evidence"] = conn.execute("SELECT COUNT(*) FROM claims WHERE TRIM(evidence) = ''").fetchone()[0]
    out["entities_by_type_status"] = {f"{t}/{s}": n for t, s, n in conn.execute("SELECT type, status, COUNT(*) FROM entities GROUP BY type, status ORDER BY 1, 2")}
    return out


def run(conn, *, companies: list[dict], articles: list[dict], extracted_dir: Path | None, curated_dir: Path | None, gazetteer: dict) -> dict:
    """companies/articles are clean records; the db must be freshly reset."""
    curated = registry.load_curated(curated_dir)
    registry.upsert_curated(conn, institutions(gazetteer) + curated.entities)  # curated first: it outranks every adapter
    latest = list(ilboursa_loader.latest(sorted((r for r in companies if r["kind"] == "company"), key=lambda r: r["scraped_at"]), "ticker").values())
    docs: dict[str, dict] = {}
    claims: list[dict] = []
    queue: list[dict] = []
    ilboursa_adapter(conn, companies, articles, docs, claims)
    gazetteer_adapter(conn, latest, articles, gazetteer, docs, claims)
    rejected_names = frozenset(r["norm"] for r in curated.rejections if r["kind"] == "name")
    llm_adapter(conn, extracted_dir, articles, docs, claims, queue, rejected_names)
    claims.sort(key=lambda c: json.dumps(c, sort_keys=True, ensure_ascii=False))  # claim ids must not depend on input order
    queue.sort(key=lambda q: json.dumps(q, sort_keys=True, ensure_ascii=False))
    db.insert(conn, "documents", [docs[i] for i in sorted(docs)])
    db.insert(conn, "claims", claims)
    db.insert(conn, "review_queue", queue)
    registry.apply(conn, curated)
    conn.commit()
    return stats(conn)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=Path("data/kg.db"))
    ap.add_argument("--companies", type=Path, default=ilboursa_loader.COMPANIES)
    ap.add_argument("--articles", type=Path, default=ilboursa_loader.ARTICLES)
    ap.add_argument("--extracted", type=Path, default=EXTRACTED)
    ap.add_argument("--curated", type=Path, default=CURATED)
    ap.add_argument("--gazetteer", type=Path, default=GAZETTEER)
    args = ap.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(args.db)
    db.reset(conn)
    result = run(conn, companies=ilboursa_loader.read(args.companies), articles=ilboursa_loader.read(args.articles) if args.articles.exists() else [],
                 extracted_dir=args.extracted, curated_dir=args.curated, gazetteer=json.loads(args.gazetteer.read_text(encoding="utf-8")))
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
