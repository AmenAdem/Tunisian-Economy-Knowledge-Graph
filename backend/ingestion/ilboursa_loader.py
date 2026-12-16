"""
Load ilboursa structured company data (raw spider JSONL) into the v2 graph.

    python -m backend.ingestion.ilboursa_loader                    # dry run on the clean files: counts + checks
    python -m backend.ingestion.ilboursa_loader --write [--reset]  # write to Neo4j

Reads the output of scraper/clean.py (it decides article ids). No LLM involved: owners, leaders, sectors
and financials come straight from ilboursa tables; every snapshot of owners and roles is kept.
"""

import argparse
import difflib
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from backend.kg.names import role_type
from backend.ontology_v2 import Edge, Label, Node, Rel, norm, slug

COMPANIES = Path("scraper/data/clean/ilboursa_companies.jsonl")
ARTICLES = Path("scraper/data/clean/articles.jsonl")
NEWS_LIST = "https://www.ilboursa.com/marches/news_valeur?s={}"
FREE_FLOAT = {"public sur la place de tunis", "public", "divers", "autres", "flottant"}
FUND_WORDS = re.compile(r"\b(sicav|sicaf|sicar|fcpr|fcp|fund|fonds)\b")
INSTITUTION_WORDS = re.compile(r"\b(etat|ministere|cnss|cnrps|caisse|office|banque centrale|republique)\b")
GROUP_WORDS = re.compile(r"\b(groupe|group|famille|holding|heritiers)\b")
CORPORATE_WORDS = re.compile(r"\b(sa|ste|societe|sicaf|sicar|fcpr|assurance|assurances|bank|banque|fund|fonds|capital|partners|\w*invest\w*|leasing|participations|financiere|finance|international|tunisie|tunisian|tn|corp|corporate|compagnie|consortium|union|equity|auto|air|travel|service|services|consulting|pharmacie|lloyd|mutuelle)\b")
# words that do not change who a holder is: "Groupe Feu Abdellatif Fekih" == "Groupe Abdellatif El Fekih", "ASSURANCE COMAR" == "COMAR"
HOLDER_NOISE = re.compile(r"\b(groupe|group|feu|el|famille|heritiers|assurance|assurances|ste|societe|sa)\b")
LEGAL_FORMS = re.compile(r"\b(ste|sa|societe|la|le|l)\b")

# ilboursa financial row label -> FinancialPeriod property, unit in the name. Growth rows are derivable, so skipped.
FINANCIALS = {
    "chiffre d affaires": "revenue_ktnd",
    "resultat net": "net_income_ktnd",
    "bnpa": "eps_tnd",
    "per": "per",
    "dividende": "dividend_per_share_tnd",
}


def article_id(url: str) -> str:
    # same scheme as scraper/clean.py, for urls that are ALREADY canonical. build() never calls it:
    # clean.py is the only place that canonicalizes urls, and it hands over article_id on company_news records.
    return "article:" + hashlib.sha1(url.encode()).hexdigest()


def company_key(name: str) -> str:
    return re.sub(r"\s+", " ", LEGAL_FORMS.sub(" ", norm(name))).strip()


def company_labels(name: str, sector: str | None) -> list[Label]:
    labels, s, n = [Label.COMPANY], norm(sector or ""), norm(name)
    if "banque" in s or re.search(r"\b(bank|banque)\b", n):
        labels.append(Label.BANK)
    if "assurance" in s:
        labels.append(Label.INSURER)
    if re.search(r"\b(leasing|lease)\b", n):
        labels.append(Label.LEASING)
    return labels


def latest(rows: list[dict], key: str) -> dict:
    """One record per `key`, the most recent snapshot winning."""
    return {r[key]: r for r in sorted(rows, key=lambda r: r["scraped_at"]) if r.get(key)}


def financial_periods(c: dict) -> dict[str, dict]:
    years: dict[str, dict] = defaultdict(dict)
    for label, values in c["financials_ktnd"].items():
        if prop := FINANCIALS.get(norm(label)):
            for year, value in values.items():
                if value is not None:
                    years[year][prop] = value
    return years


def build(records: list[dict], articles: list[dict] | None = None) -> tuple[dict[str, Node], list[Edge]]:
    """records: clean ilboursa_companies.jsonl rows; articles: clean articles.jsonl rows (titles and dates only)."""
    by_kind = defaultdict(list)
    for r in records:
        by_kind[r["kind"]].append(r)
    snapshots = sorted(by_kind["company"], key=lambda r: r["scraped_at"])  # oldest first
    companies = latest(snapshots, "ticker")  # node properties and financials come from the latest snapshot
    sectors = {t: r["sector"] for t, r in latest(by_kind["sector"], "ticker").items() if r.get("sector")}
    clean = {a["id"]: a for a in articles or []}

    nodes: dict[str, Node] = {}
    edges: list[Edge] = []

    def add(node: Node) -> str:
        nodes.setdefault(node.id, node)
        return node.id

    listed = {}  # company_key -> ticker id, to resolve shareholders that are themselves listed
    leaders = {}  # norm(name) -> person id, to recognise people among shareholders
    for t, c in companies.items():
        cid = add(Node(id=f"ticker:{t}", labels=company_labels(c["name"] or t, sectors.get(t)), name=c["name"] or t, props={
            "ticker": t, "isin": c["isin"], "description": c["description"], "address": c["address"], "phone": c["phone"],
            "shares": c["shares"], "float_pct": c["float_pct"], "market_cap_mtnd": c["market_cap_mtnd"], "as_of": c["scraped_at"][:10]}))
        listed[company_key(c["name"] or t)] = cid
        if norm(c["name"] or "").startswith(norm(t)):  # holder "STB" -> "STB BANK"; not "SAM" -> "MEUBLES INTERIEURS"
            listed[norm(t)] = cid
    for c in snapshots:  # former leaders can still be shareholders in an older snapshot
        for leader in c["leaders"]:
            leaders[norm(leader["name"])] = f"person:{slug(leader['name'])}"

    for t, c in companies.items():
        cid, src = f"ticker:{t}", c["url"]
        if t in sectors:
            sid = add(Node(id=f"sector:{slug(sectors[t])}", labels=[Label.SECTOR], name=sectors[t].title()))
            edges.append(Edge(source=cid, rel=Rel.IN_SECTOR, target=sid, props={"evidence": f"Secteur: {sectors[t]}"},
                              sources=[f"https://www.ilboursa.com/marches/secteur/{t}"]))
        for year, props in financial_periods(c).items():
            fid = add(Node(id=f"financials:{t}:{year}", labels=[Label.FINANCIAL_PERIOD], name=f"{c['name'] or t} {year}",
                           props={"period": year, **props, "as_of": c["scraped_at"][:10]}))
            edges.append(Edge(source=cid, rel=Rel.HAS_FINANCIALS, target=fid, key=year, props={"evidence": f"Chiffres clés {year}"}, sources=[src]))

    for c in snapshots:  # ownership and roles change: every snapshot gets its own edges, keyed by its date
        t = c["ticker"]
        if t not in companies:
            continue
        cid, src, as_of = f"ticker:{t}", c["url"], c["scraped_at"][:10]
        for leader in c["leaders"]:
            # shortcut: people are keyed by normalized name, so homonyms merge; add a review step if that shows up
            pid = add(Node(id=f"person:{slug(leader['name'])}", labels=[Label.PERSON], name=re.sub(r"^(Mr|Mme|Mlle|M)\.?\s+", "", leader["name"])))
            rtype, interim = role_type(leader["role"])
            edges.append(Edge(source=pid, rel=Rel.HOLDS_ROLE_AT, target=cid, key=f"{leader['role']}@{as_of}", sources=[src], props={
                "role": leader["role"], "role_type": rtype, "interim": interim, "as_of": as_of,
                "evidence": f"Dirigeants: {leader['role']} : {leader['name']}"}))

        seen = Counter()
        for sh in c["shareholders"]:
            hid = holder(sh["holder"], listed, leaders, add)
            if hid and hid != cid:
                seen[hid] += 1  # same holder listed twice (ELBENE: "SAM" 12.99 and 12.52) -> keep both rows
                key = as_of if seen[hid] == 1 else f"{as_of}#{seen[hid]}"
                edges.append(Edge(source=hid, rel=Rel.OWNS_SHARES, target=cid, key=key, sources=[src],
                                  props={"pct": sh["pct"], "as_of": as_of, "evidence": f"Principaux actionnaires: {sh['holder']}*{sh['pct']}"}))

    about = set()  # company_news repeats across snapshots
    for n in by_kind["company_news"]:
        if f"ticker:{n['ticker']}" not in nodes:
            continue
        if "article_id" not in n:
            raise ValueError("company_news record without article_id: re-run scraper/clean.py")
        if (n["ticker"], n["article_id"]) in about:
            continue
        about.add((n["ticker"], n["article_id"]))
        a = clean.get(n["article_id"], {})
        aid = add(Node(id="article:" + n["article_id"], labels=[Label.ARTICLE], name=a.get("title") or n["url"], props={
            "url": n["url"], "source": a.get("source", "ilboursa"), "published_at": a.get("published_at") or n["listed_at"]}))
        listing = NEWS_LIST.format(n["ticker"])
        edges.append(Edge(source=aid, rel=Rel.ABOUT, target=f"ticker:{n['ticker']}", sources=[listing],
                          props={"evidence": f"Listed under {n['ticker']} on {listing}"}))

    return nodes, edges


def holder(name: str, listed: dict, leaders: dict, add) -> str | None:
    """Resolve a shareholder name to a node id. Heuristic types are flagged needs_review."""
    n = norm(name)
    if n in FREE_FLOAT:
        return None
    key = company_key(name)
    if key in listed:
        return listed[key]
    close = difflib.get_close_matches(key, listed, n=1, cutoff=0.9)
    if close:
        return listed[close[0]]
    if n in leaders:
        return leaders[n]
    if INSTITUTION_WORDS.search(n):
        label = Label.INSTITUTION
    elif GROUP_WORDS.search(n):
        label = Label.GROUP
    elif FUND_WORDS.search(n):
        label = Label.FUND
    elif CORPORATE_WORDS.search(n) or not 2 <= len(n.split()) <= 4:  # single tokens are acronyms, not people
        label = Label.COMPANY
    else:
        label = Label.PERSON
    # shortcut: holders with the same noise-free key merge; distinct-but-similar names (Alya/Eya Hamila) stay apart
    hkey = re.sub(r"\s+", " ", HOLDER_NOISE.sub(" ", n)).strip() or n
    return add(Node(id=f"{label.value.lower()}:{hkey.replace(' ', '-')}", labels=[label], name=name.strip(), props={"needs_review": True}))


def checks(nodes: dict[str, Node], edges: list[Edge]) -> dict:
    linked = {e.source for e in edges} | {e.target for e in edges}
    names = defaultdict(set)
    for n in nodes.values():
        names[company_key(n.name)].add(n.id)
    return {
        "nodes": dict(Counter(lbl.value for n in nodes.values() for lbl in n.labels)),
        "edges": dict(Counter(e.rel.value for e in edges)),
        "orphans": sorted(i for i in nodes if i not in linked),
        "same_name_different_id": {k: sorted(v) for k, v in names.items() if len(v) > 1},
        "needs_review": sorted(n.name for n in nodes.values() if n.props.get("needs_review")),
    }


def write(nodes: dict[str, Node], edges: list[Edge], reset: bool) -> None:
    from backend.graph.neo4j_client import Neo4jClient

    client = Neo4jClient()
    with client.driver.session() as s:
        if reset:
            s.run("MATCH (n) DETACH DELETE n")
            s.run("DROP CONSTRAINT entity_name IF EXISTS")  # v1 keyed nodes by name
        s.run("CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE")
        by_labels = defaultdict(list)
        for n in nodes.values():
            by_labels[":".join(lbl.value for lbl in n.labels)].append({"id": n.id, "name": n.name, "type": n.labels[-1].value, "props": n.props})
        for labels, rows in by_labels.items():  # labels come from the Label enum, safe to interpolate
            s.run(f"UNWIND $rows AS r MERGE (n:Entity {{id: r.id}}) SET n:{labels}, n.name = r.name, n.type = r.type, n += r.props", rows=rows)  # n.type: the v1 API/frontend read it
        by_rel = defaultdict(list)
        for e in edges:
            by_rel[e.rel.value].append({"s": e.source, "t": e.target, "key": e.key, "props": e.props, "sources": e.sources})
        for rel, rows in by_rel.items():  # rel comes from the Rel enum
            s.run(
                f"UNWIND $rows AS r MATCH (a:Entity {{id: r.s}}), (b:Entity {{id: r.t}}) "
                f"MERGE (a)-[x:{rel} {{key: r.key}}]->(b) SET x += r.props, "
                "x.sources = reduce(acc = coalesce(x.sources, []), u IN r.sources | CASE WHEN u IN acc THEN acc ELSE acc + u END)",
                rows=rows,
            )
    client.close()


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def latest_companies(path: Path = COMPANIES) -> list[dict]:
    """The newest snapshot of each listed company, for alias lookups (the clean file keeps every snapshot)."""
    return list(latest([r for r in read(path) if r["kind"] == "company"], "ticker").values())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--companies", type=Path, default=COMPANIES, help="clean ilboursa records")
    ap.add_argument("--articles", type=Path, default=ARTICLES, help="clean articles, for Article titles and dates")
    ap.add_argument("--write", action="store_true", help="write to Neo4j (default: dry run)")
    ap.add_argument("--reset", action="store_true", help="delete the whole graph first (old v1 graph)")
    args = ap.parse_args()
    nodes, edges = build(read(args.companies), read(args.articles) if args.articles.exists() else [])
    print(json.dumps(checks(nodes, edges), ensure_ascii=False, indent=1))
    if args.write:
        write(nodes, edges, args.reset)
        print(f"written: {len(nodes)} nodes, {len(edges)} edges")


if __name__ == "__main__":
    main()
