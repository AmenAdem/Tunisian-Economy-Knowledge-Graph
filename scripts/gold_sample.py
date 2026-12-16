"""
Pick the gold set: 50 articles spread over (source, month), fixed seed (Phase 6).

    python scripts/gold_sample.py           # writes eval/gold.jsonl (labels) and eval/gold_text.jsonl (text)
    python scripts/gold_sample.py --text    # rebuilds eval/gold_text.jsonl for the ids already in eval/gold.jsonl

eval/gold.jsonl is committed and holds only ids, URLs and labels. Article text is copyrighted,
so it lives in eval/gold_text.jsonl, which is gitignored and rebuilt from the local clean corpus.
"""

import argparse
import json
import random
import sys
from collections import defaultdict
from itertools import zip_longest
from pathlib import Path

ARTICLES, GOLD, TEXT = Path("scraper/data/clean/articles.jsonl"), Path("eval/gold.jsonl"), Path("eval/gold_text.jsonl")
N, SEED = 50, 2026
LABEL_KEYS = ("id", "url", "source", "published_at")
TEXT_KEYS = ("id", "url", "title", "lead", "body_text")


def sample(articles: list[dict], n: int = N, seed: int = SEED) -> list[dict]:
    strata = defaultdict(list)
    for a in sorted(articles, key=lambda a: a["id"]):  # stable input order, so the seed alone fixes the pick
        strata[(a["source"], a["published_at"][:7])].append(a)
    rng = random.Random(seed)
    for key in sorted(strata):
        rng.shuffle(strata[key])
    # round-robin over strata: equal share per (source, month), small strata just run out
    picked = [a for row in zip_longest(*(strata[k] for k in sorted(strata))) for a in row if a]
    return picked[:n]


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def write_text(gold: list[dict], articles: list[dict]) -> int:
    """Text of the gold articles found in the local corpus -> eval/gold_text.jsonl; returns how many."""
    by_id = {a["id"]: a for a in articles}
    rows = [{k: by_id[g["id"]].get(k) for k in TEXT_KEYS} for g in gold if g["id"] in by_id]
    write_jsonl(TEXT, rows)
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", action="store_true", help="only rebuild eval/gold_text.jsonl for the ids in eval/gold.jsonl")
    args = ap.parse_args()
    articles = read_jsonl(ARTICLES)
    if args.text:
        gold = read_jsonl(GOLD)
        print(f"wrote text for {write_text(gold, articles)} of {len(gold)} gold articles to {TEXT}")
        return
    if GOLD.exists() and any(r.get("labelled") for r in read_jsonl(GOLD)):
        sys.exit(f"{GOLD} already has labelled articles; move it away first.")
    picked = sample(articles)
    write_jsonl(GOLD, ({**{k: a[k] for k in LABEL_KEYS}, "labelled": False, "entities": [], "relations": []} for a in picked))
    write_text(picked, articles)
    print(f"wrote {len(picked)} articles to {GOLD} (labels) and {TEXT} (text, gitignored)")


if __name__ == "__main__":
    main()
