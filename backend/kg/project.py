"""
Projector: kg.db (claims ledger) -> graph nodes and edges, optionally rebuilt in Neo4j.

Rules are in docs/design-claims-ledger.md, "Projection rules". Opens the database with
plain sqlite3 so it does not depend on the rest of the package.
"""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from backend.ontology_v2 import Label, Rel, norm

DB = Path("data/kg.db")
KEPT = ("auto", "accepted")  # claim statuses that count
PROJECTED = ("active", "needs_review")  # entity statuses that are projected
SNAPSHOT = (Rel.OWNS_SHARES.value, Rel.HOLDS_ROLE_AT.value)
BATCH = 10_000


def _loads(text: str | None) -> dict:
    return json.loads(text) if text else {}


def _uniq(values) -> list[str]:
    return sorted({v for v in values if v})


def redirects(entities: dict[str, dict]) -> dict[str, str | None]:
    """Final target of every entity id (itself unless merged). None = dangling merge. Raises on a cycle."""
    final: dict[str, str | None] = {}
    for start in sorted(entities):
        path, cur = [start], start
        while cur is not None and entities.get(cur, {}).get("status") == "merged":
            nxt = entities[cur]["merged_into"]
            if nxt in path:
                raise ValueError("merge cycle: " + " -> ".join([*path, nxt]))
            if nxt:
                path.append(nxt)
            cur = nxt or None
        final[start] = cur
    return final


def _value(pred: str, q: dict) -> dict:
    if pred == Rel.OWNS_SHARES.value:
        return {"pct": q.get("pct")}
    return {"role_type": q.get("role_type"), "interim": bool(q.get("interim"))}


def _pick(vals: list[dict]) -> dict:
    """One value per snapshot day when several claims collapse onto it (e.g. after a merge): the largest pct, else the first by content."""
    return max(vals, key=lambda v: (v.get("pct") is not None, v.get("pct") or 0, json.dumps(v, sort_keys=True)))


def _intervals(pred: str, days: list[str], by_day: dict[str, list[dict]]) -> list[dict]:
    """Runs of consecutive snapshot days with equal values, each with the day the fact stopped holding."""
    runs: list[dict] = []
    open_run = None
    for i, d in enumerate(days):
        cs = by_day.get(d)
        if not cs:
            open_run = None
            continue
        val = _pick([_value(pred, c["q"]) for c in cs])
        if open_run and open_run["value"] == val:
            open_run["last"], open_run["end"] = d, i + 1
            open_run["claims"] += cs
        else:
            open_run = {"first": d, "last": d, "end": i + 1, "value": val, "claims": list(cs)}
            runs.append(open_run)
    for r in runs:
        r["ended_before"] = days[r["end"]] if r["end"] < len(days) else None
    return runs


def project(conn: sqlite3.Connection) -> tuple[list[dict], list[dict], dict]:
    conn.row_factory = sqlite3.Row
    entities = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM entities")}
    docs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM documents")}
    final = redirects(entities)

    def ent(eid: str) -> str | None:
        """Projectable entity id after redirects, else None."""
        t = final.get(eid)
        return t if t in entities and entities[t]["status"] in PROJECTED else None

    claims = []
    page_days: dict[str, set[str]] = defaultdict(set)  # company -> as_of of its company_page documents
    self_loops = 0
    for r in conn.execute("SELECT * FROM claims ORDER BY id"):
        c = dict(r)
        c["q"] = _loads(c["qualifiers"])
        doc = docs.get(c["document_id"], {})
        is_snap = c["predicate"] in SNAPSHOT
        o = ent(c["object"])
        s = ent(c["subject"]) if c["subject"] in entities else (c["subject"] if docs.get(c["subject"], {}).get("kind") == "article" else None)
        if doc.get("kind") == "company_page" and doc.get("as_of"):  # the page was fetched even if this claim is dropped
            company = final.get(c["object"]) if is_snap else final.get(c["subject"])
            if company:
                page_days[company].add(doc["as_of"])
        if c["status"] not in KEPT or s is None or o is None:
            continue
        if s == o:
            self_loops += 1
            continue
        c["s"], c["o"] = s, o
        c["page"] = doc.get("kind") == "company_page" and bool(doc.get("as_of"))
        c["day"] = doc["as_of"] if c["page"] else (c["as_of"] or (doc.get("published_at") or "")[:10] or None)
        claims.append(c)

    snap: dict[tuple, list[dict]] = defaultdict(list)
    plain: dict[tuple, list[dict]] = defaultdict(list)
    for c in claims:
        if c["predicate"] == Rel.OWNS_SHARES.value:
            snap[(c["s"], c["predicate"], c["o"], c["key"].partition("#")[2])].append(c)  # duplicate-holder index
        elif c["predicate"] == Rel.HOLDS_ROLE_AT.value:
            snap[(c["s"], c["predicate"], c["o"], norm(c["q"].get("role") or c["key"].rpartition("@")[0]))].append(c)  # folded: case alone is not a role change
        else:
            plain[(c["s"], c["predicate"], c["o"], c["key"])].append(c)

    edges: list[dict] = []
    for (s, pred, o, ident), cs in snap.items():
        # Only company_page snapshots can say a fact ended; article claims are point observations.
        by_day: dict[str, list[dict]] = defaultdict(list)
        for c in cs:
            if c["page"]:
                by_day[c["day"]].append(c)
        runs = _intervals(pred, sorted(page_days.get(o, set()) | set(by_day)), by_day)
        extra: dict[int, list[dict]] = defaultdict(list)
        leftover = []
        for c in (c for c in cs if not c["page"]):
            day = c["day"]
            hit = [i for i, r in enumerate(runs) if day and r["first"] <= day and (r["ended_before"] is None or day < r["ended_before"])]
            if hit:
                extra[hit[0]].append(c)
            else:
                leftover.append(c)
        for i, r in enumerate(runs):
            newest = max(r["claims"], key=lambda c: (c["day"], c["id"]))
            props = {"first_seen": r["first"], "last_seen": r["last"], "ended_before": r["ended_before"], "current": r["ended_before"] is None, **r["value"]}
            edges.append(_snap_edge(s, pred, o, ident, props, newest, r["claims"] + extra[i]))
        if leftover:  # unknown whether it still holds, so current is None
            known = sorted(c["day"] for c in leftover if c["day"])
            first, last = (known[0], known[-1]) if known else (None, None)
            newest = max(leftover, key=lambda c: (c["day"] or "", c["id"]))
            props = {"first_seen": first, "last_seen": last, "ended_before": None, "current": None, **_pick([_value(pred, c["q"]) for c in leftover])}
            edges.append(_snap_edge(s, pred, o, ident, props, newest, leftover))

    for (s, pred, o, key), cs in plain.items():
        props: dict = {}
        for c in sorted(cs, key=lambda c: (c["as_of"] or "", c["id"])):  # newest as_of wins
            props |= c["q"]
        edges.append({"source": s, "rel": pred, "target": o, "key": key, "props": props | _lists(cs)})

    edges.sort(key=lambda e: (e["source"], e["rel"], e["target"], e["key"]))
    nodes = _nodes(entities, docs, edges)
    return nodes, edges, _stats(conn, entities, nodes, edges, self_loops)


def _snap_edge(s: str, pred: str, o: str, ident: str, props: dict, newest: dict, cs: list[dict]) -> dict:
    first = props["first_seen"] or ""
    if pred == Rel.HOLDS_ROLE_AT.value:
        props["role"] = newest["q"].get("role") or ident  # display form: the newest claim's raw role
        key = f"{ident}@{first}"
    else:
        key = first + (f"#{ident}" if ident else "")
    return {"source": s, "rel": pred, "target": o, "key": key, "props": props | _lists(cs)}


def _lists(cs: list[dict]) -> dict:
    return {"sources": _uniq(c["source_url"] for c in cs), "evidence": _uniq(c["evidence"] for c in cs), "methods": _uniq(c["method"] for c in cs)}


def _nodes(entities: dict, docs: dict, edges: list[dict]) -> list[dict]:
    used = {e["source"] for e in edges} | {e["target"] for e in edges}
    nodes = []
    for eid, e in entities.items():
        if e["status"] not in PROJECTED or not (eid in used or (e["status"] == "active" and e["origin"] == "curated")):
            continue
        props = _loads(e["props"])
        if e["status"] == "needs_review":
            props["needs_review"] = True
        nodes.append({"id": eid, "labels": json.loads(e["labels"]), "name": e["name"], "type": e["type"], "props": props})
    for did in used & docs.keys() - entities.keys():
        d = docs[did]
        props = {"url": d["url"], "source": d["source"], "published_at": d["published_at"], "title": d["title"]}
        nodes.append({"id": did, "labels": [Label.ARTICLE.value], "name": d["title"] or d["url"], "type": Label.ARTICLE.value, "props": {k: v for k, v in props.items() if v}})
    return sorted(nodes, key=lambda n: n["id"])


def _stats(conn: sqlite3.Connection, entities: dict, nodes: list[dict], edges: list[dict], self_loops: int) -> dict:
    ends = {e["source"] for e in edges} | {e["target"] for e in edges}
    snap = [e for e in edges if e["rel"] in SNAPSHOT]
    n = len(edges) or 1
    return {
        "nodes": dict(sorted(Counter(lbl for nd in nodes for lbl in nd["labels"]).items())),
        "edges": dict(sorted(Counter(e["rel"] for e in edges).items())),
        "orphans": sum(nd["id"] not in ends for nd in nodes),
        "entities_by_status": dict(sorted(Counter(e["status"] for e in entities.values()).items())),
        "review_queue": conn.execute("SELECT COUNT(*) FROM review_queue").fetchone()[0],
        "with_evidence": sum(bool(e["props"]["evidence"]) for e in edges) / n,
        "with_method": sum(bool(e["props"]["methods"]) for e in edges) / n,
        "snapshot_facts": {"current": sum(e["props"]["current"] is True for e in snap), "ended": sum(e["props"]["current"] is False for e in snap), "unknown": sum(e["props"]["current"] is None for e in snap)},
        "self_loops_dropped": self_loops,
    }


# -- Neo4j ------------------------------------------------------------------


def flatten(props: dict) -> dict:
    """Neo4j properties hold scalars and flat lists only: lists become lists of strings, maps become JSON strings, None is dropped."""
    out = {}
    for k, v in props.items():
        if v is None:
            continue
        if isinstance(v, list):
            out[k] = [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, sort_keys=True) for x in v]
        elif isinstance(v, dict):
            out[k] = json.dumps(v, ensure_ascii=False, sort_keys=True)
        else:
            out[k] = v
    return out


def write_neo4j(nodes: list[dict], edges: list[dict], *, uri: str, user: str, password: str, reset_graph: bool = False) -> None:
    """Full rebuild: delete everything, then create nodes and edges. Labels and relations are checked against the enums before they reach Cypher."""
    from neo4j import GraphDatabase

    label_ok, rel_ok = {x.value for x in Label}, {x.value for x in Rel}
    by_labels: dict[str, list[dict]] = defaultdict(list)
    for n in nodes:
        bad = set(n["labels"]) - label_ok
        if bad:
            raise ValueError(f"unknown label {sorted(bad)} on {n['id']}")
        row = {"id": n["id"], "name": n["name"], "type": n["type"], "props": flatten(n["props"])}  # n.type: the v1 API/frontend read it
        by_labels[":".join(["Entity", *n["labels"]])].append(row)
    by_rel: dict[str, list[dict]] = defaultdict(list)
    for e in edges:
        if e["rel"] not in rel_ok:
            raise ValueError(f"unknown relation {e['rel']!r}")
        by_rel[e["rel"]].append({"s": e["source"], "t": e["target"], "key": e["key"], "props": flatten(e["props"])})

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session() as s:
            while s.run("MATCH (n) WITH n LIMIT $b DETACH DELETE n RETURN count(*) AS c", b=BATCH).single()["c"]:
                pass
            if reset_graph:
                s.run("DROP CONSTRAINT entity_name IF EXISTS")  # v1 keyed nodes by name
            s.run("CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE")
            for labels, rows in by_labels.items():
                s.run(f"UNWIND $rows AS r MERGE (n:Entity {{id: r.id}}) SET n:{labels}, n.name = r.name, n.type = r.type, n += r.props", rows=rows)
            for rel, rows in by_rel.items():
                s.run(f"UNWIND $rows AS r MATCH (a:Entity {{id: r.s}}), (b:Entity {{id: r.t}}) MERGE (a)-[x:{rel} {{key: r.key}}]->(b) SET x += r.props", rows=rows)
    finally:
        driver.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DB)
    ap.add_argument("--write", action="store_true", help="rebuild Neo4j (default: print stats only)")
    ap.add_argument("--reset-graph", action="store_true", help="also drop the v1 entity_name constraint")
    args = ap.parse_args()
    nodes, edges, stats = project(sqlite3.connect(args.db))
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    if args.write:
        from backend.config import settings

        write_neo4j(nodes, edges, uri=settings.neo4j_uri, user=settings.neo4j_user, password=settings.neo4j_password, reset_graph=args.reset_graph)
        print(f"written: {len(nodes)} nodes, {len(edges)} edges")


if __name__ == "__main__":
    main()
