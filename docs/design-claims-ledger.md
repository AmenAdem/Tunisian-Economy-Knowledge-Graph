# Design: claims ledger, registry and projector (roadmap Phase 2)

Status: agreed design, 2026-12-17. It implements roadmap decisions A1 (claims ledger), A2 (one registry, human decisions in git) and A3 (ontology v2.1), and replaces the direct Neo4j writes of the v2 loaders.

## Principles

1. **`data/kg.db` is a materialization, never a source.** It is rebuilt from scratch on every build out of three inputs:
   - the clean corpus: `scraper/data/clean/*.jsonl`;
   - the LLM extraction fragments: `scraper/data/extracted/*.jsonl`;
   - the curated files in git: `backend/registry/gazetteer.json` and `backend/registry/curated/*.jsonl`.

   Nobody edits `kg.db` by hand.
2. **Human decisions live in git.** Accepting, mapping, merging, retyping and rejecting all happen as changes to the curated files, which are reviewed as diffs. The next build applies them.
3. **Every fact is a claim.** A claim carries its document, source URL, evidence, method and version, and its dates. Without a document and evidence there is no claim.
4. **Neo4j is a projection.** It is rebuilt in full from `kg.db`. It holds the consensus view; `kg.db` holds everything, history included.
5. **Builds are deterministic.** The same inputs give the same `kg.db` content and the same projection. Sort before writing, and never depend on dict or set order or on wall-clock time, except for the `runs` table.

## Data flow

```
scraper/data/clean/*.jsonl ─────┐
scraper/data/extracted/*.jsonl ─┼─> backend.kg.ingest ─> data/kg.db ─> backend.kg.project ─> Neo4j (full rebuild)
backend/registry/curated/* ─────┘   (registry + claims)       │
                                                              └─> backend.kg.review (CLI) ─> edits the curated files
python -m backend.kg.build [--write] [--reset-graph]   = ingest + project; dry run unless --write
```

## Modules (new package `backend/kg/`)

| Module | Responsibility |
|---|---|
| `db.py` | Schema (below), `connect(path)` (WAL, `foreign_keys=ON`), `reset(conn)`, small typed insert and query helpers. Stdlib `sqlite3` only. |
| `registry.py` | Loads the gazetteer and the curated files. Upserts entities, aliases and external ids. Applies merges (redirects) and rejections. `resolve(name, types=None) -> (id or None, candidates)` by exact folded-alias match. |
| `names.py` | `person_key(name)`, the variant key used to propose duplicates (never to merge automatically), and `role_type(role) -> (role_type, interim)`. |
| `ingest.py` | Adapters from each input to documents, entities, claims and review items (methods below). |
| `project.py` | kg.db → nodes and edges: filters, redirects, grouping, snapshot intervals. Prints stats; `--write` rebuilds Neo4j. |
| `build.py` | CLI that runs ingest, then project, in one run, and records a `runs` row. |
| `review.py` | CLI over the review queue and the `needs_review` entities, which writes the curated files. |

The existing `ilboursa_loader.build()` and `articles_loader.build()` are kept as the parsing step: `ingest.py` calls them and converts their `Node`/`Edge` objects. Their `write()` and `--write` paths are deprecated and removed once the projector is verified.

## SQLite schema (`data/kg.db`, gitignored)

```sql
CREATE TABLE runs (id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, inputs TEXT NOT NULL, stats TEXT);
CREATE TABLE documents (
  id TEXT PRIMARY KEY,          -- see "Ids"
  kind TEXT NOT NULL,           -- article | company_page | sector_page | news_listing
  source TEXT NOT NULL,         -- ilboursa | businessnews | webmanagercenter
  url TEXT NOT NULL,
  title TEXT, published_at TEXT, as_of TEXT   -- as_of = snapshot day for pages
);
CREATE TABLE entities (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,           -- most specific label, e.g. Bank
  labels TEXT NOT NULL,         -- JSON list, e.g. ["Company","Bank"]
  name TEXT NOT NULL,
  props TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL,         -- active | needs_review | merged | rejected
  merged_into TEXT,             -- set when status = merged
  origin TEXT NOT NULL          -- curated | ilboursa-table | gazetteer | ...
);
CREATE TABLE aliases (entity_id TEXT NOT NULL, alias TEXT NOT NULL, norm TEXT NOT NULL, origin TEXT NOT NULL,
  PRIMARY KEY (entity_id, norm));
CREATE INDEX aliases_norm ON aliases(norm);
CREATE TABLE external_ids (entity_id TEXT NOT NULL, scheme TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (scheme, value));
CREATE TABLE claims (
  id INTEGER PRIMARY KEY,
  subject TEXT NOT NULL,        -- entity id, or an article document id for MENTIONS/ABOUT
  predicate TEXT NOT NULL,      -- ontology_v2.Rel value
  object TEXT NOT NULL,         -- entity id
  key TEXT NOT NULL DEFAULT '', -- same meaning as Edge.key
  qualifiers TEXT NOT NULL DEFAULT '{}',  -- JSON: pct, role, role_type, interim, period, count, ...
  as_of TEXT, valid_from TEXT, valid_to TEXT,
  document_id TEXT NOT NULL REFERENCES documents(id),
  source_url TEXT NOT NULL,
  evidence TEXT NOT NULL,       -- verbatim sentence, or a table row (see "Evidence")
  method TEXT NOT NULL,         -- ilboursa-table | gazetteer | llm:<provider>/<model>
  method_version TEXT NOT NULL,
  status TEXT NOT NULL          -- auto | accepted | rejected | needs_review
);
CREATE INDEX claims_spo ON claims(subject, predicate, object);
CREATE INDEX claims_doc ON claims(document_id, method);
CREATE TABLE review_queue (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,           -- entity | claim
  name TEXT, norm TEXT, type_guess TEXT,
  payload TEXT NOT NULL,        -- JSON: the unresolved entity or claim as extracted
  document_id TEXT, evidence TEXT, method TEXT
);
```

## Ids

- **Entities.** The v2 ids are unchanged: `ticker:<T>`, `person:<slug>`, `group:<slug>`, `company:<slug>`, `institution:<slug>`, `sector:<slug>`, `financials:<T>:<year>`. Funds become `fund:<slug>` (see A3 below).
- **Articles:** `article:<sha1(canonical url)>`. This is the id `clean.py` assigns. Article documents become `Article` nodes in the projection.
- **Pages:** `page:<sha1(url)>:<as_of>`. Each fetch of a page on a given day is its own document. The October and December snapshots of a company page are two documents.

## Ingest rules

Build order: registry from curated files, then ilboursa, then articles, then LLM fragments. Each adapter only inserts rows; nothing is updated in place. The single exception is entity upsert, which follows the precedence: curated > ilboursa-table > gazetteer > llm.

### ilboursa-table, version 1
Input: `ilboursa_loader.build(read(COMPANIES), read(ARTICLES))`.

- **Documents.** One per distinct (edge source URL, `as_of`):
  - `company_page` for `/marches/societe/<T>`;
  - `sector_page` for `/marches/secteur/<T>`;
  - `news_listing` for `/marches/news_valeur?s=<T>`.

  `as_of` comes from the edge's `as_of` prop. For `IN_SECTOR`, `HAS_FINANCIALS` and `ABOUT`, which have no `as_of` prop, use the latest snapshot day of that company.
- **Entities.** Every node except articles. `needs_review: true` in node props gives status `needs_review`; anything else is `active`. Add every node name as an alias.
- **Claims.** Every edge. The evidence is the table row, as below. Status is `auto`.

### gazetteer, version 1
Input: `articles_loader.build(read(ARTICLES), latest_companies())`.

- **Documents.** `kind=article`, with title, source, url and published_at from the clean article.
- **Claims.**
  - `MENTIONS`: qualifiers `{count}`; evidence is the first matched sentence; status `auto`.
  - `ABOUT`: evidence is the title.

### llm, version = the extractor's `PROMPT_VERSION`
Input: every `scraper/data/extracted/<provider>.jsonl` fragment file.

- **Method.** `llm:<provider>/<model>`. Add `model` and `prompt_version` to each fragment written from now on; older fragments without them get `model="unknown"`, `prompt_version="0"`.
- **Claims.** Edges whose endpoints both resolve become claims with status `auto`.
- **Review queue.** Queue items go into `review_queue`.
- **No entities.** An LLM fragment never creates an entity.

### Evidence strings (ilboursa-table)

| Edge | Evidence |
|---|---|
| `OWNS_SHARES` | `Principaux actionnaires: <holder as written>*<pct>` |
| `HOLDS_ROLE_AT` | `Dirigeants: <role as written> : <name as written>` |
| `HAS_FINANCIALS` | `Chiffres clés <year>` |
| `IN_SECTOR` | `Secteur: <sector>` |
| `ABOUT` | `Listed under <T> on <listing url>` |

`build()` doesn't keep the as-written strings today. Add them to the edge props as `evidence`; `ingest` moves `evidence` out of the qualifiers.

### Role normalization (`names.role_type`)

Fold accents, case, punctuation and plurals, then map:

| Raw role contains | `role_type` |
|---|---|
| "president directeur general", "pdg" | `CHAIR_CEO` |
| "president du directoire" | `MANAGEMENT_BOARD_CHAIR` |
| "membre du directoire" | `MANAGEMENT_BOARD_MEMBER` |
| "president" or "presidente" (including "du conseil (d'administration)") | `CHAIR` |
| "directeur general adjoint", "directeurs generaux adjoints", "dga" | `DEPUTY_CEO` |
| "directeur general" | `CEO` |
| anything else | `OTHER` |

Extra rules:
- Check the more specific patterns first.
- "par interim" or "( par intérim )" sets `interim: true`.
- Keep the raw `role` as written, in the qualifiers, next to `role_type`.
- Unit tests must cover all 17 raw values seen on 2026-12-17.

### A3 changes applied in Phase 2

- **`role_type` and `interim`** on `HOLDS_ROLE_AT`.
- **Funds.**
  - Add `Label.FUND`.
  - Holders matching `\b(sicav|sicaf|sicar|fcpr|fcp|fund|fonds)\b` are typed `Fund` (id `fund:<slug>`, status `needs_review`) instead of `Company`. Put that check before the corporate-word heuristic in `ilboursa_loader.holder()`.
- **Later relations.** `REPRESENTS`, `AUDITED_BY` and `FAMILY_OF` wait for the Phase 3 sources that state them.

## Curated files (`backend/registry/curated/`, JSONL, one object per line, sorted by `id`/`from`)

| File | Row | Effect at build |
|---|---|---|
| `entities.jsonl` | `{"id", "type", "name", "labels"?, "aliases"?: [..], "external_ids"?: {"isin"…}, "note"?, "source"?}` | Upsert with status `active` and origin `curated`. Name, type and labels win over every other origin; props are merged. |
| `merges.jsonl` | `{"from", "into", "reason", "date"}` | `from` becomes status `merged` with `merged_into`. Its aliases are copied to `into`. Claims are redirected at projection time. |
| `rejections.jsonl` | `{"kind": "entity" \| "claim", "id"? , "match"?: {subject, predicate, object}, "reason", "date"}` | The entity becomes `rejected`, so its claims are dropped at projection; matching claims become `rejected`. |

`gazetteer.json` stays as the alias source for listed companies and institutions, plus the ambiguous-acronym list. Institutions come in as curated entities.

## Projection rules (`project.py`)

1. **Entities.** Project `active` and `needs_review` entities. The latter keep `needs_review: true` so the UI can flag them. A `merged` id redirects to its target, following chains. `rejected` entities are not projected.
2. **Claims.** Keep `auto` and `accepted`. Apply redirects to subject and object. Drop a claim if either endpoint is missing or rejected.
3. **Snapshot facts become intervals** (`OWNS_SHARES`, `HOLDS_ROLE_AT`).
   - **Grouping key.** Group claims by (subject, predicate, object, identity), where identity is the raw `role` for roles, or the duplicate-holder index for ownership.
   - **Snapshot days.** The candidate days are the `as_of` values of that company's `company_page` documents.
   - **Runs.** Walk those days in order and open one run per stretch of consecutive days with equal values (pct, or role).
   - **One edge per run**, with:
     - `first_seen`, `last_seen`;
     - `ended_before`: the first company snapshot day after `last_seen` where the fact is absent or different; null if none;
     - `current = ended_before is null`;
     - `pct` or `role`/`role_type`;
     - `sources`, `evidence`, `methods`.
   - **Neo4j edge key:** `first_seen` (plus the identity).
   - **Not valid time.** `valid_from`/`valid_to` are only set from explicit dates in a source (Phase 3/4); `first_seen` is observation time.
   - **Role identity.** For roles, the identity is the folded `norm(role)`, so a change of case or accents in the source is not a role change. The display `role` is the newest raw string.
   - **Only snapshot documents drive "absent ⇒ ended".** A page that doesn't list board members says nothing about board members.
     - A claim takes part in the walk only if its document kind is `company_page`, and the walk uses only that company's `company_page` days.
     - A snapshot-predicate claim from any other document (an article, an LLM claim) is a point observation. It is dated by its `as_of`, or else by the document's `published_at`.
     - If that day falls inside an interval with the same identity, its sources, evidence and methods are attached to that edge, and the interval's dates don't change.
     - Otherwise the leftover observations form one edge per identity, with `first_seen`/`last_seen` = their min/max day and `ended_before` = `current` = null (unknown).
     - A claim with no date at all gets `first_seen` = null.
4. **Other relations.** Group by (subject, predicate, object, key) into one edge, with `sources`, `evidence` and `methods` as sorted, deduplicated lists, plus the remaining qualifiers. Qualifier conflicts take the newest `as_of`.
5. **Nodes.** Entities that have at least one projected edge, plus every active curated entity. Article documents become `Article` nodes when they have a projected claim.
6. **Neo4j write** (`--write`).
   - In one session: `MATCH (n) DETACH DELETE n`, in batches of 10,000.
   - Create the constraint `entity_id` (unique `:Entity(id)`).
   - Create nodes with `UNWIND` per label set, setting `id`, `name`, `type` (needed by the v1 API) and props.
   - Create edges with `UNWIND` per relation type. List-valued props are stored as lists of strings.
   - `--reset-graph` also drops the v1 `entity_name` constraint.
7. **Stats** (printed as JSON, and stored in `runs.stats`):
   - nodes by label and edges by relation;
   - orphans;
   - entities by status, and the review-queue size;
   - the share of edges with evidence, and with a method (target 100%);
   - snapshot facts: how many are current and how many have ended.

## Review CLI (`python -m backend.kg.review`)

**Commands:**
- `list [--source ilboursa|llm] [--limit 50]` lists the `needs_review` entities and open queue items, grouped by folded name. For each it shows: count, type guess, one evidence line, and candidate matches. Candidates come from an exact alias match, or the same `person_key`, or the same company key; they are shown only, never applied.
- `accept <id-or-name> [--type T] [--id NEW_ID] [--alias A ...]` adds a row to `entities.jsonl`. With a new id it also adds a row to `merges.jsonl` (`from` = old id).
- `map <id-or-name> <existing_id>` adds a row to `merges.jsonl`.
- `reject <id-or-name> --reason R` adds a row to `rejections.jsonl`.

**Behaviour:**
- It writes the files sorted, one object per line, UTF-8, `ensure_ascii=False`.
- It never touches `kg.db`. Decisions apply on the next build.

## Acceptance (Phase 2 exit)

- **Matches today's counts.** `python -m backend.kg.build` over the current clean data projects the same counts as today's loader dry runs: ilboursa nodes and edges, plus articles `MENTIONS`/`ABOUT`. Any difference must be explained in the PR.
- **History shows up.** With the October and December ilboursa snapshots, the BTE CEO change appears as two `HOLDS_ROLE_AT` edges:
  - Feriel Chabrak: `ended_before` = the December snapshot day. That crawl ran past midnight, so its company pages carry 2026-12-17;
  - Taoufik Khemissi: `interim: true`, current.
- **Full provenance.** 100% of projected edges have evidence and a method.
- **Reproducible.** Two builds on the same inputs give identical `claims`/`entities` rows (compare a sorted dump) and identical projection stats.
- **Neo4j write tested in CI.** The write path is covered by an integration test against a real Neo4j service container, run as a separate CI job.
