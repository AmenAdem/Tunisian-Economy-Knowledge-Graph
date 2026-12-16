# Gold set (Phase 6)

The gold set is 50 articles picked by `python scripts/gold_sample.py` (seed 2026, equal share per source and month). It is split across two files:

| File | Holds | In git |
|---|---|---|
| `gold.jsonl` | `id`, `url`, `source`, `published_at` and your labels | yes |
| `gold_text.jsonl` | `title`, `lead` and `body_text` of the same articles | no: the text is copyrighted, so it stays local |

To rebuild `gold_text.jsonl` from your local clean corpus, run `python scripts/gold_sample.py --text`. It reports any id missing from the corpus.

## Labelling

1. Read the article in `gold_text.jsonl`.
2. In the line of `gold.jsonl` with the same `id`, fill `entities` and `relations` with only what the article states.
3. Set `"labelled": true`. Unlabelled lines are ignored, so you can score after any number of them.

```json
{"labelled": true,
 "entities": [{"name": "BIAT", "type": "Company", "id": "ticker:BIAT"},
              {"name": "Neji Ghandri", "type": "Person"}],
 "relations": [{"source": "Neji Ghandri", "rel": "HOLDS_ROLE_AT", "target": "BIAT"}]}
```

Field rules:
- `type` is one of: Person, Company, Group, Institution, Sector, Indicator, Event.
- `rel` is one of: HOLDS_ROLE_AT, OWNS_SHARES, PART_OF_GROUP, IN_SECTOR, REPORTS, INVOLVES. Directions are the same as in the extraction prompt.
- `id` is optional: `ticker:<T>`, `person:<slug>` or `group:<slug>`.
- Names match accent-, case- and punctuation-insensitively, and `ticker:BIAT` also matches `BIAT`.
- `source` and `target` use an entity name (or id) from the same line.

## Scoring

```
python scripts/evaluate.py scraper/data/extracted/<provider>.jsonl
```

It prints:
- entity precision, recall and F1;
- relation precision, recall and F1, where a relation matches on rel + source + target;
- one row per relation type.

Only labelled articles that are present in the run count.
