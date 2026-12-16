"""Entity registry inside kg.db: precedence upserts, curated decisions (merges, rejections) and alias lookup."""

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from backend.ontology_v2 import norm

ORIGINS = ["curated", "ilboursa-table", "gazetteer", "llm"]  # strongest first


@dataclass
class Curated:
    entities: list[dict] = field(default_factory=list)
    merges: list[dict] = field(default_factory=list)
    rejections: list[dict] = field(default_factory=list)
    aliases: list[dict] = field(default_factory=list)  # {entity_id, alias, date}: a name that refers to an existing entity


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_curated(curated_dir: Path | None) -> Curated:
    """The four curated files; a missing file or directory counts as empty."""
    d = Path(curated_dir) if curated_dir else Path("/nonexistent")
    return Curated(*(read_jsonl(d / f"{name}.jsonl") for name in ("entities", "merges", "rejections", "aliases")))


def add_alias(conn: sqlite3.Connection, entity_id: str, alias: str, origin: str) -> None:
    if n := norm(alias):
        conn.execute("INSERT OR IGNORE INTO aliases (entity_id, alias, norm, origin) VALUES (?, ?, ?, ?)", (entity_id, alias, n, origin))


def upsert_entity(conn: sqlite3.Connection, *, id: str, type: str, labels: list[str], name: str, props: dict | None = None,
                  status: str = "active", origin: str, aliases: list[str] = ()) -> None:
    """Insert, or merge into an existing row by origin precedence: the stronger origin keeps name, type,
    labels, status and origin; props are always merged with the stronger origin's values winning."""
    props = props or {}
    old = conn.execute("SELECT * FROM entities WHERE id = ?", (id,)).fetchone()
    if old is None:
        conn.execute("INSERT INTO entities (id, type, labels, name, props, status, merged_into, origin) VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
                     (id, type, json.dumps(labels), name, json.dumps(props, ensure_ascii=False, sort_keys=True), status, origin))
    else:
        new_wins = ORIGINS.index(origin) <= ORIGINS.index(old["origin"])  # a tie goes to the later row
        old_props = json.loads(old["props"])
        merged = {**old_props, **props} if new_wins else {**props, **old_props}
        row = (type, json.dumps(labels), name, status, origin) if new_wins else (old["type"], old["labels"], old["name"], old["status"], old["origin"])
        conn.execute("UPDATE entities SET type=?, labels=?, name=?, status=?, origin=?, props=? WHERE id=?",
                     (*row, json.dumps(merged, ensure_ascii=False, sort_keys=True), id))
    for alias in [name, *aliases]:
        add_alias(conn, id, alias, origin)


def upsert_curated(conn: sqlite3.Connection, rows: list[dict]) -> None:
    for r in sorted(rows, key=lambda r: r["id"]):
        props = {**r.get("props", {}), **{k: r[k] for k in ("note", "source") if k in r}}
        upsert_entity(conn, id=r["id"], type=r["type"], labels=r.get("labels") or [r["type"]], name=r["name"], props=props,
                      origin="curated", aliases=r.get("aliases", []))
        for scheme, value in sorted(r.get("external_ids", {}).items()):  # curated ids win over scraped ones
            conn.execute("INSERT OR REPLACE INTO external_ids (entity_id, scheme, value) VALUES (?, ?, ?)", (r["id"], scheme, value))


def apply(conn: sqlite3.Connection, curated: Curated) -> dict:
    """Apply curated decisions; idempotent, so it can run before and after the claims are loaded."""
    upsert_curated(conn, curated.entities)
    stats = {"merged": 0, "rejected_entities": 0, "rejected_claims": 0}
    for m in sorted(curated.merges, key=lambda m: m["from"]):
        if not conn.execute("SELECT 1 FROM entities WHERE id = ?", (m["from"],)).fetchone():
            continue
        conn.execute("UPDATE entities SET status='merged', merged_into=? WHERE id=?", (m["into"], m["from"]))
        conn.execute("INSERT OR IGNORE INTO aliases SELECT ?, alias, norm, origin FROM aliases WHERE entity_id = ?", (m["into"], m["from"]))
        stats["merged"] += 1
    for r in curated.rejections:
        if r["kind"] == "name":  # an LLM name: handled at ingest, it never becomes a queue row
            continue
        if r["kind"] == "entity":
            stats["rejected_entities"] += conn.execute("UPDATE entities SET status='rejected' WHERE id=?", (r["id"],)).rowcount
        else:
            m = r["match"]
            stats["rejected_claims"] += conn.execute(
                "UPDATE claims SET status='rejected' WHERE subject=? AND predicate=? AND object=?", (m["subject"], m["predicate"], m["object"])).rowcount
    for a in sorted(curated.aliases, key=lambda a: (a["entity_id"], norm(a["alias"]))):  # after merges, so a merged target is followed
        target = redirect(conn, a["entity_id"])
        if conn.execute("SELECT 1 FROM entities WHERE id = ?", (target,)).fetchone() and norm(a["alias"]):
            # REPLACE, not IGNORE: a decided name must show origin curated even if a scraped alias already had the same fold
            conn.execute("INSERT OR REPLACE INTO aliases (entity_id, alias, norm, origin) VALUES (?, ?, ?, 'curated')", (target, a["alias"], norm(a["alias"])))
    return stats


def redirect(conn: sqlite3.Connection, entity_id: str) -> str:
    """Follow merge redirects to the surviving id (cycle-safe)."""
    seen = {entity_id}
    while (row := conn.execute("SELECT merged_into FROM entities WHERE id = ? AND status = 'merged'", (entity_id,)).fetchone()) and row[0]:
        entity_id = row[0]
        if entity_id in seen:
            break
        seen.add(entity_id)
    return entity_id


def resolve(conn: sqlite3.Connection, name: str, types: list[str] | None = None) -> tuple[str | None, list[str]]:
    """Exact folded-alias match -> (id, [id]); several distinct entities -> (None, candidates); none -> (None, [])."""
    ids = {redirect(conn, r[0]) for r in conn.execute("SELECT entity_id FROM aliases WHERE norm = ?", (norm(name),))}
    found = []
    for i in sorted(ids):
        e = conn.execute("SELECT type, labels FROM entities WHERE id = ? AND status != 'rejected'", (i,)).fetchone()
        if e and (not types or {e["type"], *json.loads(e["labels"])} & set(types)):
            found.append(i)
    return (found[0] if len(found) == 1 else None), found
