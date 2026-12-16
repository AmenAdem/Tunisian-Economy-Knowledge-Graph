"""
Score an extraction run against the hand-labelled gold set (Phase 6).

    python scripts/evaluate.py scraper/data/extracted/claude.jsonl [eval/gold.jsonl]

Only gold articles with "labelled": true that are present in the run count.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.ingestion.ilboursa_loader import article_id  # noqa: E402
from backend.ontology_v2 import norm  # noqa: E402


def keys(*names) -> set[str]:
    """Match keys for a name or an id: `ticker:BIAT` also matches `BIAT`, `person:neji-ghandri` matches `Neji Ghandri`."""
    out = set()
    for n in filter(None, names):
        out |= {norm(n), norm(n.split(":", 1)[-1])}
    return out - {""}


def predicted(fragment: dict):
    names = {n["id"]: n["name"] for n in fragment["nodes"]}
    ents = [keys(n["id"], n["name"]) for n in fragment["nodes"]]
    ents += [keys(q["name"]) for q in fragment["queue"] if q["kind"] == "entity"]
    rels = [(e["rel"], keys(e["source"], names.get(e["source"])), keys(e["target"], names.get(e["target"]))) for e in fragment["edges"]]
    rels += [(q["rel"], keys(q["source"], q["source_id"]), keys(q["target"], q["target_id"])) for q in fragment["queue"] if q["kind"] == "relation"]
    return ents, rels


def gold_items(row: dict):
    ents = [keys(e.get("name"), e.get("id")) for e in row["entities"]]
    rels = [(r["rel"], keys(r["source"]), keys(r["target"])) for r in row["relations"]]
    return ents, rels


def matches(gold: list, pred: list, same) -> int:
    """Greedy one-to-one matching; returns the number of true positives."""
    left, tp = list(pred), 0
    for g in gold:
        hit = next((p for p in left if same(g, p)), None)
        if hit is not None:
            left.remove(hit)
            tp += 1
    return tp


def same_rel(g, p) -> bool:
    return g[0] == p[0] and bool(g[1] & p[1]) and bool(g[2] & p[2])


def score(gold_rows: list[dict], fragments: list[dict]) -> dict:
    """-> {row label: Counter(tp, gold, pred)} for "entities", "relations" and each relation type."""
    by_id = {f["article_id"]: f for f in fragments}
    counts = {"entities": Counter(), "relations": Counter()}
    for row in gold_rows:
        frag = by_id.get(article_id(row["url"]))
        if not row.get("labelled") or frag is None:
            continue
        counts["entities"]["articles"] += 1
        (ge, gr), (pe, pr) = gold_items(row), predicted(frag)
        counts["entities"].update(tp=matches(ge, pe, lambda g, p: bool(g & p)), gold=len(ge), pred=len(pe))
        for rel in {r[0] for r in gr + pr}:
            g, p = [r for r in gr if r[0] == rel], [r for r in pr if r[0] == rel]
            c = Counter(tp=matches(g, p, same_rel), gold=len(g), pred=len(p))
            counts.setdefault(rel, Counter()).update(c)
            counts["relations"].update(c)
    return counts


def prf(c: Counter) -> tuple[float, float, float]:
    p = c["tp"] / c["pred"] if c["pred"] else 0.0
    r = c["tp"] / c["gold"] if c["gold"] else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def main() -> None:
    run = Path(sys.argv[1])
    gold_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("eval/gold.jsonl")
    load = lambda p: [json.loads(line) for line in p.open(encoding="utf-8") if line.strip()]  # noqa: E731
    counts = score(load(gold_path), load(run))
    print(f"{counts['entities']['articles']} labelled articles scored")
    print(f"{'':16}{'P':>7}{'R':>7}{'F1':>7}{'tp':>6}{'gold':>6}{'pred':>6}")
    for name, c in counts.items():
        p, r, f = prf(c)
        print(f"{name:16}{p:7.2f}{r:7.2f}{f:7.2f}{c['tp']:6}{c['gold']:6}{c['pred']:6}")


if __name__ == "__main__":
    main()
