# Curated decisions

Human decisions about the knowledge graph, kept in git and reviewed as diffs. `python -m backend.kg.ingest`
applies them on every build of `data/kg.db`; nobody edits `kg.db` by hand. One JSON object per line,
UTF-8, sorted by `id` (or `from`).

## entities.jsonl

```json
{"id": "person:neji-ghandri", "type": "Person", "name": "Neji Ghandri", "labels": ["Person"],
 "aliases": ["M. Ghandri"], "external_ids": {"isin": "TN0001"}, "note": "...", "source": "https://..."}
```

Upserted with status `active` and origin `curated`. Name, type and labels win over every other origin
(precedence: curated > ilboursa-table > gazetteer > llm); props are merged. `labels` defaults to `[type]`;
`aliases`, `external_ids`, `note` and `source` are optional. The institutions of `../gazetteer.json` are
loaded as curated entities at build time and must not be copied here.

## merges.jsonl

```json
{"from": "person:ghandri-neji", "into": "person:neji-ghandri", "reason": "same person, name order", "date": "2026-12-17"}
```

`from` becomes `merged` (with `merged_into`) and its aliases are copied to `into`. Claims are redirected
when the graph is projected.

## rejections.jsonl

```json
{"kind": "entity", "id": "company:bogus", "reason": "not an entity", "date": "2026-12-17"}
{"kind": "claim", "match": {"subject": "person:a", "predicate": "OWNS_SHARES", "object": "ticker:X"}, "reason": "...", "date": "2026-12-17"}
```

An entity rejection sets the entity `rejected`, so its claims are dropped at projection. A claim rejection
sets every claim matching subject, predicate and object to `rejected`.

## How decisions flow

`backend.kg.review` (`accept`, `map`, `reject`) appends rows to these files; the next
`python -m backend.kg.ingest` applies them. Entities flagged `needs_review` stay in the graph, marked,
until a row here settles them.
