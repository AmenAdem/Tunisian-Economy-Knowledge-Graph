# Plan: Tunisian economy news → clean corpus → better knowledge graph

Status: superseded for open work by `docs/roadmap.md` (2026-12-16). Kept as the record of the 2026-10-17 decisions and the ilboursa crawl notes.

## Why the current graph is bad (what this repo shows)

- **The input data was weak.** The selectors in `backend/ingestion/scrapers.py` were guessed (`# adjust selectors for actual site`), and the market scrapers in `financial_scraper.py` are TODO stubs. Most of the graph came from a handful of PDFs.
- **Entities are identified by their surface name.** `Neo4jClient._create_entity_node` does `MERGE (e:Entity {name: $name})`, so "BIAT", "la BIAT" and "Banque Internationale Arabe de Tunisie" become three separate nodes unless fuzzy matching happens to catch them. `EntityRegistry` (SQLite) exists, but the upload pipeline never uses it.
- **There is no clean text layer.** Boilerplate such as ads, "Lire aussi" blocks, tables of contents and headers reaches the LLM, which produces fake entities and fake edges. Cleanup scripts like `clean_graph.py` and `manual_merge.py` only patch the symptoms after the fact.
- **Provenance is weak.** Evidence is stored as one long string appended to each relationship (`r.evidence + '\n---\n' + …`), so you can't audit or retract an individual claim.
- **There is no evaluation.** Nothing measures precision, recall or the duplicate rate, so you can't tell whether a change helped.

The fix, in order: clean data first, then entities anchored to a gazetteer and keyed by a stable ID, then the graph, then measurement.

## Phase 0 — Hygiene and setup

1. **Remove the malware.** Restore the clean `frontend/vite.config.js` with `git checkout a81d45a -- frontend/vite.config.js` and commit it. Then rotate your GitHub tokens and SSH keys, and look for the same pattern in your other repos.
2. **Set up the scraper venv.** The system Python is 3.9.6 and Scrapling needs 3.10 or newer, so build the venv with uv:
   `uv venv scraper/.venv --python 3.12`, then `scraper/.venv/bin/pip install "scrapling[all]>=0.4.15"`, then `scraper/.venv/bin/scrapling install --force`.
3. **Scrapling agent skill:** installed from the official `D4Vinci/Scrapling` repo (`.agents/skills/scrapling-official`, pinned in `skills-lock.json`).
4. **`scraper/tools/probe.py`** (done): `probe.py <url> --css "<selector>" [--attr content]` or `--jsonld headline,datePublished`. It prints only the matched values, truncated, refuses hosts outside the three sources, and checks robots.txt.
   - Why it's needed: tested 2026-10-17 on businessnews.com.tn. With `--ai-targeted` the page had 0 `<meta>` tags and no JSON-LD. Without it, 24 and 1.
   - The scouts use `probe.py` only for head-level selectors. Everything else goes through the CLI with `--ai-targeted`.
5. Add `scraper/.venv/`, `scraper/data/`, `scraper/crawl/`, `.scrapling_cache/` and `graphify-out/` to `.gitignore`.

## Phase 1 — Scout each site (Haiku subagents, run in parallel)

Run one `site-scout` per domain. Each writes `scraper/site_profiles/<domain>.json` containing:
- sitemaps and archive depth
- article URL regex
- field selectors, each verified on at least 3 articles (title, published_at plus its format, author, category, tags, lead, body, image, canonical URL, language)
- junk patterns to strip
- market tables (ilboursa)
- article counts per year, which inform the scope question below

Starting points, not yet verified (the scouts confirm or correct them):

| Source | Entry points | Keep out of |
|---|---|---|
| ilboursa.com | `/sitemap`, `/sitemapnews`; market and company pages | `/forums/*` (user content and personal data), `/users/login`, `/docs/*` |
| webmanagercenter.com | `directinfo.webmanagercenter.com/sitemap.xml` and `/sitemap-news.xml` | comments |
| businessnews.com.tn | `/sitemap_index.xml` (Yoast) | comments |

**Gate:** you review the three profiles before any spider is written.

## Phase 2 — Spiders (Scrapling, standalone `scraper/` package)

- One `SitemapSpider` per news site, driven by its profile. Settings:
  - `robots_txt_obey = True` and `autothrottle_enabled = True`
  - `crawldir=scraper/crawl/<source>`, so a crawl can pause and resume
  - `development_mode = True` only while iterating
- Use `FetcherSession(impersonate="chrome")`. Escalate to a stealth session only for a site that actually blocks.
- **ilboursa market fetcher**, kept separate from the news spiders:
  - a one-time list of listed companies (ticker, ISIN, legal name, sector)
  - a daily quotes snapshot
  - The company list is the seed of the **gazetteer** (Phase 4).
- **Raw output:** `scraper/data/raw/<source>/<YYYY-MM-DD>.jsonl`, with the raw body HTML kept so data can be re-cleaned without re-crawling.
- **Order:**
  1. 200 articles per site, then audit them.
  2. Backfill to the chosen depth.
  3. Daily incremental runs from the news sitemaps.
- Retire `backend/ingestion/scrapers.py`, `financial_scraper.py` and the `/api/scraping` routes once the new spiders produce data.

### ilboursa crawl plan (checked by hand in the browser, 2026-10-17)

All page types below were seen on PGH and BIAT, which use the same template.

| Step | Page | What it gives the graph | Requests |
|---|---|---|---|
| 1 | `/marches/aaz` (plus the "Choisir une valeur" dropdown, about 88 names) | Ticker universe → gazetteer. Drop the indices (TUNINDEX = `PX1`, TUNISIAN BOND INDEX). | 1 |
| 2 | `/marches/societe/{T}` | **Identity:** legal name, ISIN, ticker, description, address, phone, number of shares, free float, market cap.<br>**People:** `Dirigeants`, as Président / Directeur Général → `HOLDS_ROLE_AT`.<br>**Owners:** `Principaux actionnaires` (holder, %) → `OWNS_SHARES`. "Public sur la place de Tunis" is the free float, not an entity.<br>**Financials:** 5 years (in thousands of TND) of CA, RN, BNPA, PER, dividend. | ~88 |
| 3 | `/marches/secteur/{T}` | `IN_SECTOR` | ~88 |
| 4 | `/marches/news_valeur?s={T}&p={n}` (dates `dd/mm/yy HH:MM`) | Company news with an **`ABOUT` link that is ground truth**: the article is listed under that company, so no NLP is needed for that link. For BIAT, page 1 already reaches back about 6 months, so 1 page per company covers 2 months. | ~88 |
| 5 | `/marches/actualites_bourse_tunis`, as a POST form: GET the page, reuse `__RequestVerificationToken` + `__Invariant`, then POST `dateActu=YYYY-MM-DD` | Every article published on that day (macro and market news not tied to a company). 5 articles on 2026-08-20. | ~2 × 61 days |
| 6 | `/marches/<slug>_<id>` | Article body (fields in `ilboursa.com.json`) | one per unique article, a few hundred |

The whole ilboursa crawl for 2 months is about 1,000 requests, roughly 35 minutes at a 2-second delay.

Points the crawler and cleaner must handle:
- **No date on the company data.** Shareholder %, leaders and financials carry no "as of" date. Store `as_of = scraped_at` and keep every snapshot, so changes show up over time.
- **Shareholder names are messy.** "Groupe Mabrouk", "Groupe Aziz MILAD" and "Founders Capital Partners" must resolve through the gazetteer and the review queue, the same as any other name.
- **Number formats differ by page.** Use `2 882 600` (space thousands) and `9,78%` (comma decimals) on company pages, and dot decimals on `/marches/aaz`.

## Phase 3 — Clean and normalize

**Record schema** (`scraper/data/clean/<source>.jsonl`):

`id` (sha1 of the canonical URL), `source`, `url`, `title`, `published_at` (ISO-8601, Africa/Tunis), `author`, `category`, `tags`, `lang`, `lead`, `body_text`, `content_hash`, `scraped_at`, `profile_version`.

Cleaning steps:
- Strip junk using the profile patterns. Unescape HTML entities, apply Unicode NFC and normalize whitespace, and unify French apostrophes and quotes.
- Parse French dates ("17 octobre 2026 à 10:32") with an explicit month map, never the locale.
- Detect language, and keep Arabic records under `lang=ar`.

Dedup:
- by `id`, then by `content_hash`
- near-duplicate titles across sources (syndicated wire copy): keep one and record the others as `also_published_at`

Quality gate:
- `scrape-auditor` runs on a random sample after every spider or cleaner change.
- A batch is accepted at ≥95% pass rate per field.

Tests: pytest fixtures with 3 saved HTML pages per site, and exact expected cleaner output.

## Phase 4 — Ontology v2 and gazetteer

**Gazetteer.** Reuse `backend/registry/` (it already has canonical entities, aliases and fuzzy lookup). Seed it from:
- the ilboursa listed-company list
- a hand-curated list of institutions (BCT, CMF, INS, ministries, BVMT, Tunisie Clearing)
- known banks and groups (the seeds already in `bootstrap.py`)

**Keep the ontology small.** Every class and relation must be something the news actually states.

Classes:
- `Company`, with labels `Bank` / `Insurer` / `Leasing` as subtypes
- `Group`
- `Institution`
- `Person`
- `Sector`
- `Indicator` (inflation, TMM, reserves, GDP, trade balance)
- `Event` (results, dividend, capital increase, IPO, appointment, rating, acquisition)
- `Article`

Relations:
- `MENTIONS` (Article→Entity)
- `ABOUT` (Article→main subject)
- `HOLDS_ROLE_AT` (with `role`, `since`, `until`)
- `PART_OF_GROUP`
- `OWNS_SHARES` (with `pct`, `as_of`)
- `IN_SECTOR`
- `REPORTS` (Entity/Institution→Indicator, with `value`, `unit`, `period`)
- `INVOLVES` (Event→Entity)
- `PUBLISHED_BY`

Structural changes to the graph:
- **Key nodes by `canonical_id`**, a registry ID or ticker, not by `name`. Names and aliases become properties.
- **Store the type as a Neo4j label** (`:Company:Bank`), not as a `type` property.
- **Give every relationship `sources: [article_id]` and `evidence: [sentence]` lists.** A claim with no source is not written.

## Phase 5 — Extraction and resolution (rework `backend/extraction` + `backend/resolution`)

0. **Provider-generic LLM layer.** Keep `BaseLLMClient` as the single interface (`complete`, `complete_json`, `is_available`) and add a small factory: `get_llm(provider, model)`, configured by `LLM_PROVIDER` / `LLM_MODEL`.
   - Implementations: `OllamaClient`, `OpenRouterClient` (both exist), plus `ClaudeClient` (Anthropic SDK) and an `OpenAICompatibleClient` for anything else.
   - Extraction code only ever sees `BaseLLMClient`. Each task (extraction, resolution tie-breaks, NL query) can be given its own provider and model.
   - Structured output is validated against the ontology's pydantic schema, with one retry on invalid JSON. Token usage is logged per call so backfill cost is visible.
1. **Gazetteer pass.** Match tickers, legal names and aliases, with longest match first and accent- and case-folded. This alone should remove most duplicates.
2. **LLM pass, one article at a time** (title + lead + body, not PDF chunks):
   - JSON output constrained to the ontology, with every relation tied to a quoted sentence
   - existing entities passed in as candidates by `canonical_id`
3. **Resolution of what's left:** normalize, then alias match, then embeddings plus a threshold. **Unknown entities go to a review queue**, which you approve to add them to the registry. They never become graph nodes automatically.
4. **Ingest path.** Add `backend/ingestion/jsonl_loader.py`. It reads clean JSONL and runs it through the same pipeline as PDFs, so `upload_document` and the loader share one orchestrator, pulled out of the route.

## Phase 6 — Store and evaluate

- Rebuild the Neo4j graph from scratch out of the clean corpus (`reset_graph` equivalent).
- Metrics on every run: node count, duplicate rate (pairs sharing an alias), orphan rate, edges per article, and the share of edges with a source.
- Gold set: 50 hand-labelled articles, spread across the three sources and over time. Measure entity and relation precision and recall on every extraction change.

## Subagents (`.claude/agents/`, Haiku)

- `site-scout`: maps one domain and writes its profile. Phase 1, and again whenever selectors break.
- `scrape-auditor`: compares a random sample of records against the live pages and writes a report. Runs after every spider or cleaner change.
- Possible later addition: `gold-labeler`, which drafts labels for the gold set for you to correct (Phase 6).

Note: `.gitignore` currently ignores all of `.claude/`, so these agent files won't be committed unless that rule is narrowed.

## Decisions (2026-10-17)

1. **Scraper location:** standalone `scraper/` package with its own venv, writing clean JSONL that the backend loads.
2. **Ontology:** replace the current 16-type ontology with the smaller v2 above.
3. **LLM:** provider-generic (Phase 5, step 0), so Claude, Ollama, OpenRouter and others can be plugged in.
4. **Legacy data:** the old Neo4j graph is dropped and rebuilt from the news corpus in Phase 6. There are no PDFs in `data/raw/` on this machine, so nothing to delete there. The old `data/entity_registry.db` was bootstrapped from the old, noisy graph, so it is **not** used as the gazetteer. It stays on disk, untouched, as a reference to mine for aliases by hand.

5. **Backfill:** the last 2 months. Daily incremental runs after that.
6. **Order:** ilboursa first, including its structured company data (shareholders, management, groups, identity, financials), which is the core of the graph. Then businessnews and webmanagercenter.

## Open questions

1. **Arabic:** French only for now (ilboursa's `/ar` is skipped). Confirm before adding Arabic.
2. **Subscriber-only articles** ("Article réservé aux abonnés" on businessnews): skipped by default.
