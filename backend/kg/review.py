"""
Review CLI: turns human decisions about kg.db items into curated rows (docs/design-claims-ledger.md).

    python -m backend.kg.review [--db data/kg.db] [--curated backend/registry/curated] <command>
      list [--source ilboursa|llm|all] [--limit 50] [--type T]
      accept <target> [--type T] [--id NEW_ID] [--name N] [--alias A ...] [--note N]
      map <target> <existing_id> --reason R
      reject <target> --reason R
      export [--source ...] > proposals.jsonl      then edit each "suggestion" into a decision
      apply proposals.jsonl                        validates every row first, writes nothing if one is invalid

A target is a needs_review entity id (group:mabrouk) or an open LLM name from the review queue (its folded
name, or its first queue id). kg.db is opened read-only: every decision goes to the curated files, and the
next build applies it. Candidates are suggestions, never applied automatically.
"""

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from backend.ingestion.ilboursa_loader import company_key
from backend.kg import project, registry
from backend.kg.names import person_key
from backend.ontology_v2 import norm, slug

CURATED = Path("backend/registry/curated")
TYPES = {"Person": ["Person"], "Company": ["Company"], "Bank": ["Company", "Bank"], "Insurer": ["Company", "Insurer"],
         "Leasing": ["Company", "Leasing"], "Group": ["Group"], "Fund": ["Fund"], "Institution": ["Institution"]}
KEEP_PREFIX = {"ticker"}  # a listed company keeps its ticker id whatever its type
COMPANYISH = {"Company", "Group", "Fund"}
FILES = ("entities", "merges", "rejections", "aliases")
ACCEPTED_AS = "accepted as "  # merge reason written by accept; lets a later decision remove the new entity row too


class ReviewError(Exception):
    pass


@dataclass
class Item:
    kind: str  # "entity" (needs_review row) | "name" (open queue group)
    target: str
    name: str
    norm: str
    type: str | None
    mentions: int
    evidence: str
    id: str | None = None
    labels: list[str] = field(default_factory=list)
    queue_ids: list[int] = field(default_factory=list)


def today() -> str:
    return date.today().isoformat()


def clip(text: str | None, n: int = 100) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 3] + "..."


def canonical_type(t: str | None) -> str:
    found = next((k for k in TYPES if t and k.lower() == t.lower()), None)
    if not found:
        raise ReviewError(f"type {t!r} is not one of {', '.join(TYPES)}")
    return found


def prefix_of(t: str) -> str:
    return TYPES[t][0].lower()


# ---- curated files ----

def key_of(file: str, r: dict) -> tuple:
    if file == "entities":
        return (r["id"],)
    if file == "merges":
        return (r["from"],)
    if file == "aliases":
        return (r["entity_id"], norm(r["alias"]))
    return (r["kind"], r.get("id") or r.get("norm") or json.dumps(r.get("match"), sort_keys=True))


class Store:
    """The curated rows in memory; save() rewrites only the files that changed, sorted, one object per line."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.rows = {f: registry.read_jsonl(self.dir / f"{f}.jsonl") for f in FILES}
        self.dirty: set[str] = set()

    def drop(self, file: str, pred) -> None:
        kept = [r for r in self.rows[file] if not pred(r)]
        if len(kept) != len(self.rows[file]):
            self.rows[file] = kept
            self.dirty.add(file)

    def put(self, file: str, row: dict) -> None:
        """Add or replace the row with the same key, so the same decision twice leaves one row."""
        self.drop(file, lambda r: key_of(file, r) == key_of(file, row))
        self.rows[file].append(row)
        self.dirty.add(file)

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(self.dirty):
            rows = sorted(self.rows[f], key=lambda r: key_of(f, r))
            text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            (self.dir / f"{f}.jsonl").write_text(text, encoding="utf-8")
        self.dirty.clear()

    def clear(self, item: Item) -> None:
        """Remove every earlier decision on the item, in every file."""
        if item.kind == "entity":
            for m in [m for m in self.rows["merges"] if m["from"] == item.id and m.get("reason", "").startswith(ACCEPTED_AS)]:
                self.drop("entities", lambda r, m=m: r["id"] == m["into"])  # the entity that accept created for it
            self.drop("entities", lambda r: r["id"] == item.id)
            self.drop("merges", lambda r: r["from"] == item.id)
            self.drop("rejections", lambda r: r["kind"] == "entity" and r.get("id") == item.id)
        else:
            self.drop("entities", lambda r: norm(r["name"]) == item.norm)
            self.drop("aliases", lambda r: norm(r["alias"]) == item.norm)
            self.drop("rejections", lambda r: r["kind"] == "name" and r.get("norm") == item.norm)


# ---- reading kg.db ----

class Review:
    def __init__(self, conn: sqlite3.Connection, store: Store):
        self.conn, self.store = conn, store
        self._index: tuple[dict, dict] | None = None

    def items(self, source: str = "all") -> list[Item]:
        out: list[Item] = []
        if source in ("all", "ilboursa"):
            out += [self.entity_item(r) for r in self.conn.execute("SELECT * FROM entities WHERE status = 'needs_review'")]
        if source in ("all", "llm"):
            out += self.name_items()
        # needs_review entities first, then queue names; each by mentions desc, then id
        return sorted(out, key=lambda i: (i.kind != "entity", -i.mentions, i.target))

    def entity_item(self, r: sqlite3.Row) -> Item:
        q = "FROM claims WHERE subject = ?1 OR object = ?1"
        (n,) = self.conn.execute(f"SELECT COUNT(*) {q}", (r["id"],)).fetchone()
        ev = self.conn.execute(f"SELECT evidence {q} ORDER BY as_of DESC, id LIMIT 1", (r["id"],)).fetchone()
        return Item("entity", r["id"], r["name"], norm(r["name"]), r["type"], n, clip(ev[0] if ev else ""), id=r["id"], labels=json.loads(r["labels"]))

    def name_items(self) -> list[Item]:
        decided = {r[0] for r in self.conn.execute("SELECT norm FROM aliases WHERE origin = 'curated'")}  # accepted or mapped, awaiting no further review
        groups: dict[str, list[sqlite3.Row]] = {}
        for r in self.conn.execute("SELECT * FROM review_queue WHERE kind = 'entity' AND norm IS NOT NULL ORDER BY id"):
            if r["norm"] and r["norm"] not in decided:
                groups.setdefault(r["norm"], []).append(r)
        out = []
        for n, rows in groups.items():
            guess = next((r["type_guess"] for r in rows if r["type_guess"]), None)
            ev = next((r["evidence"] for r in rows if r["evidence"]), "")
            out.append(Item("name", n, rows[0]["name"], n, guess, len(rows), clip(ev), queue_ids=[r["id"] for r in rows]))
        return out

    def find(self, target: str, source: str = "all") -> Item:
        items, t = self.items(source), target.strip()
        hits = [i for i in items if t in (i.target, i.id)] or [
            i for i in items if norm(t) and norm(t) == i.norm or (i.queue_ids and t == str(i.queue_ids[0]))]
        if not hits:
            raise ReviewError(f"no open item matches {target!r}")
        if len(hits) > 1:
            raise ReviewError(f"{target!r} matches several items, use the id:\n" + "\n".join(f"  {i.target}  ({i.type})" for i in hits))
        return hits[0]

    def exists(self, entity_id: str) -> bool:
        return self.conn.execute("SELECT 1 FROM entities WHERE id = ? AND status != 'rejected'", (entity_id,)).fetchone() is not None

    # ---- candidates ----

    def keys(self) -> tuple[dict, dict]:
        """person_key and company_key indexes over the live entities, built once."""
        if self._index is None:
            people: dict[str, list[str]] = {}
            companies: dict[str, list[str]] = {}
            for r in self.conn.execute("SELECT id, name, labels FROM entities WHERE status IN ('active', 'needs_review') ORDER BY id"):
                labels = set(json.loads(r["labels"]))
                if "Person" in labels:
                    people.setdefault(person_key(r["name"]), []).append(r["id"])
                if labels & COMPANYISH:
                    companies.setdefault(company_key(r["name"]), []).append(r["id"])
            self._index = (people, companies)
        return self._index

    def candidates(self, item: Item) -> list[dict]:
        """Possible matches, never the item itself: exact alias first, then the same person or company key."""
        names = [item.name]
        if item.id:
            names += [r[0] for r in self.conn.execute("SELECT alias FROM aliases WHERE entity_id = ?", (item.id,))]
        found: dict[str, str] = {}
        for n in names:
            for i in registry.resolve(self.conn, n)[1]:
                found.setdefault(i, "alias")
        people, companies = self.keys()
        labels = set(item.labels) or set(TYPES.get(item.type or "", []))
        if "Person" in labels:
            for i in people.get(person_key(item.name), []):
                found.setdefault(i, "key")
        if labels & COMPANYISH:
            for i in companies.get(company_key(item.name), []):
                found.setdefault(i, "key")
        skip = {item.id, registry.redirect(self.conn, item.id)} if item.id else set()
        return [{"id": i, "name": self.conn.execute("SELECT name FROM entities WHERE id = ?", (i,)).fetchone()[0], "via": v}
                for i, v in sorted(found.items(), key=lambda kv: (kv[1] != "alias", kv[0])) if i not in skip]

    # ---- decisions ----

    def accept(self, target: str, *, type: str | None = None, id: str | None = None, name: str | None = None,
               aliases: list[str] = (), note: str | None = None) -> str:
        item = self.find(target)
        if item.kind == "name" and not (type or item.type):
            raise ReviewError(f"{item.target}: no type guess, pass --type")
        t = canonical_type(type or item.type)
        name = name or item.name
        new_id = id or self.new_id(item, t, name)
        if new_id != item.id and self.exists(new_id):
            raise ReviewError(f"{new_id} already exists: use map to attach {item.target!r} to it")
        labels = item.labels if t == item.type and item.labels else TYPES[t]
        row = {"id": new_id, "type": t, "name": name, "labels": labels}
        if aliases:
            row["aliases"] = sorted(set(aliases))
        if note:
            row["note"] = note
        self.store.clear(item)
        self.store.put("entities", {**row, "date": today()})
        if item.kind == "entity" and new_id != item.id:
            self.store.put("merges", {"from": item.id, "into": new_id, "reason": ACCEPTED_AS + new_id, "date": today()})
        return f"accept {item.target} -> {new_id} ({t})"

    @staticmethod
    def new_id(item: Item, t: str, name: str) -> str:
        if item.kind == "name":
            return f"{prefix_of(t)}:{slug(name)}"
        prefix, rest = item.id.split(":", 1)
        return item.id if prefix in KEEP_PREFIX else f"{prefix_of(t)}:{rest}"

    def map(self, target: str, existing_id: str, reason: str) -> str:
        if not reason:
            raise ReviewError("map needs a --reason")
        item = self.find(target)
        into = registry.redirect(self.conn, existing_id)
        if not self.exists(into):
            raise ReviewError(f"{existing_id} is not an entity of kg.db, or it was rejected")
        if into == item.id:
            raise ReviewError("cannot map an entity onto itself")
        self.store.clear(item)
        if item.kind == "entity":
            self.store.put("merges", {"from": item.id, "into": into, "reason": reason, "date": today()})
        else:  # the reason is checked but the alias row has no field for it
            self.store.put("aliases", {"entity_id": into, "alias": item.name, "date": today()})
        return f"map {item.target} -> {into}"

    def reject(self, target: str, reason: str) -> str:
        if not reason:
            raise ReviewError("reject needs a --reason")
        item = self.find(target)
        self.store.clear(item)
        row = {"kind": "entity", "id": item.id} if item.kind == "entity" else {"kind": "name", "norm": item.norm}
        self.store.put("rejections", {**row, "reason": reason, "date": today()})
        return f"reject {item.target}"

    # ---- bulk ----

    def export(self, source: str = "all") -> list[dict]:
        out = []
        for i in self.items(source):
            c = self.candidates(i)
            sure = [x for x in c if x["via"] in ("alias", "key")]
            suggestion = {"action": "map", "into": sure[0]["id"]} if len(sure) == 1 else {"action": "accept", "type": i.type}
            out.append({"target": i.target, "type": i.type, "name": i.name, "mentions": i.mentions, "evidence": i.evidence,
                        "candidates": c, "suggestion": suggestion})
        return out

    def check(self, n: int, row: dict) -> list[str]:
        """Every problem of one proposal row; empty when it can be applied."""
        d = decision(row)
        act, errs = d.get("action"), []
        try:
            item = self.find(row.get("target", ""))
        except ReviewError as e:
            return [f"row {n}: {str(e).splitlines()[0]}"]
        if act not in ("accept", "map", "reject", "skip"):
            return [f"row {n} ({item.target}): action must be accept, map, reject or skip, got {act!r}"]
        if act == "accept":
            try:
                t = canonical_type(d.get("type") or item.type)
                new_id = d.get("id") or self.new_id(item, t, d.get("name") or item.name)
                if new_id != item.id and self.exists(new_id):
                    errs.append(f"{new_id} already exists")
            except ReviewError as e:
                errs.append(str(e))
        elif act == "map":
            into = registry.redirect(self.conn, d["into"]) if d.get("into") else None
            if not into or not self.exists(into):
                errs.append(f"into {d.get('into')!r} is not an entity of kg.db")
            elif into == item.id:
                errs.append("cannot map an entity onto itself")
        if act in ("map", "reject") and not d.get("reason"):
            errs.append("reason is required")
        return [f"row {n} ({item.target}): {e}" for e in errs]

    def apply(self, rows: list[dict]) -> list[str]:
        errors = [e for n, r in enumerate(rows, 1) for e in self.check(n, r)]
        if errors:
            return errors
        done = []
        for row in rows:
            d = decision(row)
            if d["action"] == "accept":
                done.append(self.accept(row["target"], type=d.get("type"), id=d.get("id"), name=d.get("name"),
                                        aliases=d.get("aliases", []), note=d.get("note")))
            elif d["action"] == "map":
                done.append(self.map(row["target"], d["into"], d["reason"]))
            elif d["action"] == "reject":
                done.append(self.reject(row["target"], d["reason"]))
        self.store.save()
        counts = {a: sum(decision(r)["action"] == a for r in rows) for a in ("accept", "map", "reject", "skip")}
        return [*done, "applied: " + ", ".join(f"{n} {a}" for a, n in counts.items())]


def decision(row: dict) -> dict:
    """The edited `suggestion` of an exported row; a top-level action/into/reason/id also counts."""
    return {**row.get("suggestion", {}), **{k: row[k] for k in ("action", "into", "reason", "id") if k in row}}


# ---- CLI ----

def render(items: list[tuple[Item, list[dict]]]) -> str:
    w = max((len(i.target) for i, _ in items), default=0)
    tw = max((len(i.type or "?") for i, _ in items), default=0)
    lines = []
    for i, cands in items:
        lines.append(f"{i.target:<{w}}  {i.type or '?':<{tw}}  {i.mentions:>4}  {i.evidence}")
        if cands:
            lines.append(" " * (w + 2) + "~ " + "; ".join(f"{c['id']} [{c['via']}]" for c in cands[:3]))
    return "\n".join(lines)


def open_ro(path: Path) -> sqlite3.Connection:
    if not Path(path).exists():
        raise ReviewError(f"{path} does not exist: run python -m backend.kg.build first")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # review never writes kg.db
    conn.row_factory = sqlite3.Row
    return conn


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=project.DB)
    ap.add_argument("--curated", type=Path, default=CURATED)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "export"):
        p = sub.add_parser(name)
        p.add_argument("--source", choices=["ilboursa", "llm", "all"], default="all")
        if name == "list":
            p.add_argument("--limit", type=int, default=50)
            p.add_argument("--type")
    p = sub.add_parser("accept")
    p.add_argument("target")
    p.add_argument("--type")
    p.add_argument("--id")
    p.add_argument("--name")
    p.add_argument("--alias", action="append", default=[])
    p.add_argument("--note")
    p = sub.add_parser("map")
    p.add_argument("target")
    p.add_argument("existing_id")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("reject")
    p.add_argument("target")
    p.add_argument("--reason", required=True)
    sub.add_parser("apply").add_argument("file", type=Path)
    return ap


def run(args: argparse.Namespace, out=sys.stdout) -> int:
    conn = open_ro(args.db)
    try:
        rv = Review(conn, Store(args.curated))
        if args.cmd == "list":
            items = [i for i in rv.items(args.source) if not args.type or (i.type or "").lower() == args.type.lower()]
            print(render([(i, rv.candidates(i)) for i in items[:args.limit]]), file=out)
            print(f"-- {min(len(items), args.limit)} of {len(items)} open items", file=out)
        elif args.cmd == "export":
            for row in rv.export(args.source):
                print(json.dumps(row, ensure_ascii=False), file=out)
        elif args.cmd == "apply":
            rows = [json.loads(line) for line in args.file.read_text(encoding="utf-8").splitlines() if line.strip()]
            lines = rv.apply(rows)
            if lines and lines[0].startswith("row "):
                print("\n".join(lines) + f"\n{len(lines)} error(s): nothing written", file=sys.stderr)
                return 1
            print("\n".join(lines), file=out)
        else:
            msg = {"accept": lambda: rv.accept(args.target, type=args.type, id=args.id, name=args.name, aliases=args.alias, note=args.note),
                   "map": lambda: rv.map(args.target, args.existing_id, args.reason),
                   "reject": lambda: rv.reject(args.target, args.reason)}[args.cmd]()
            rv.store.save()
            print(msg, file=out)
        return 0
    except ReviewError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def main() -> None:
    sys.exit(run(parser().parse_args()))


if __name__ == "__main__":
    main()
