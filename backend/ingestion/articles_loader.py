"""
Link cleaned articles to known companies/institutions with the gazetteer (Phase 5 step 1). No LLM.

    python -m backend.ingestion.articles_loader            # dry run: counts
    python -m backend.ingestion.articles_loader --write    # write to Neo4j (run ilboursa_loader first: ticker nodes come from it)
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from backend.extraction.gazetteer import find_mentions, load
from backend.ingestion.ilboursa_loader import write
from backend.ontology_v2 import Edge, Label, Node, Rel

ARTICLES = Path("scraper/data/clean/articles.jsonl")
RAW_ILBOURSA = Path("scraper/data/raw/ilboursa")


def build(articles: list[dict], companies: list[dict]) -> tuple[dict[str, Node], list[Edge]]:
    entities, ambiguous = load(companies)
    nodes: dict[str, Node] = {}
    edges: list[Edge] = []
    for a in articles:
        aid, url, title = "article:" + a["id"], a["url"], a.get("title") or ""
        body, lead = a.get("body_text") or "", a.get("lead") or ""
        text = "\n".join([title, body if lead in body else lead + "\n" + body])  # lead is usually repeated in the body
        evidence, count, about = {}, Counter(), set()
        for eid, _, sent in find_mentions(text, entities, ambiguous):
            count[eid] += 1
            evidence.setdefault(eid, sent[:300])
            if sent in title:
                about.add(eid)
        if not count:  # an article linked to nothing would only be an orphan node
            continue
        nodes[aid] = Node(id=aid, labels=[Label.ARTICLE], name=title or url,
                          props={"url": url, "source": a["source"], "published_at": a.get("published_at")})
        for eid in count:
            if eid.startswith("institution:"):
                nodes.setdefault(eid, Node(id=eid, labels=[Label.INSTITUTION], name=entities[eid][0]))
            edges.append(Edge(source=aid, rel=Rel.MENTIONS, target=eid, props={"count": count[eid], "evidence": evidence[eid]}, sources=[url]))
        edges += [Edge(source=aid, rel=Rel.ABOUT, target=eid, sources=[url]) for eid in sorted(about)]
    return nodes, edges


def checks(nodes: dict[str, Node], edges: list[Edge]) -> dict:
    mentions = [e for e in edges if e.rel == Rel.MENTIONS]
    articles = [i for i, n in nodes.items() if Label.ARTICLE in n.labels]
    linked = {e.source for e in mentions}
    return {
        "nodes": dict(Counter(lbl.value for n in nodes.values() for lbl in n.labels)),
        "edges": dict(Counter(e.rel.value for e in edges)),
        "articles_without_mentions_pct": round(100 * (len(articles) - len(linked)) / max(len(articles), 1), 1),
        "top_mentioned": Counter(e.target for e in mentions).most_common(15),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--articles", type=Path, default=ARTICLES)
    ap.add_argument("--companies", type=Path, default=None, help="ilboursa raw JSONL (default: latest)")
    ap.add_argument("--write", action="store_true", help="write to Neo4j (default: dry run)")
    args = ap.parse_args()
    raw = args.companies or sorted(RAW_ILBOURSA.glob("*.jsonl"))[-1]
    companies = [r for line in raw.open(encoding="utf-8") if line.strip() and (r := json.loads(line))["kind"] == "company"]
    articles = [json.loads(line) for line in args.articles.open(encoding="utf-8") if line.strip()]
    nodes, edges = build(articles, companies)
    print(json.dumps(checks(nodes, edges), ensure_ascii=False, indent=1))
    if args.write:
        write(nodes, edges, reset=False)
        print(f"written: {len(nodes)} nodes, {len(edges)} edges")


if __name__ == "__main__":
    main()
