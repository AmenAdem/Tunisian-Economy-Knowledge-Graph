# Roadmap: from the v2 rebuild to a reference graph of the Tunisian economy

Status: in progress since 2026-12-16; see the progress log below. Sections 1 and 2 describe the state before Phase 0. D1, D3, D4, D9 and D10 (section 5) are decided; the other decisions are proposed defaults.

This builds on `docs/plan-data-rebuild.md` (2026-10-17), which remains the record of the first decisions and of the ilboursa crawl notes. This roadmap replaces its open phases.

**Goal.** A graph of who owns, runs and is connected to what in the Tunisian economy: companies, groups and families, people, institutions. Every fact has a source, a date and a known extraction method, and the graph updates daily.

**Summary.**
- **Where it stands:**
  - The v2 pipeline exists end to end: spiders → cleaner → loaders → LLM extractor → scorer, with 25 tests passing.
  - None of it is committed.
  - The corpus stops on 2026-10-17.
  - Extraction has never run at scale and has never been measured.
  - The graph keeps no history.
  - The public `main` branch serves malware (removed on 2026-12-16, see section 0).
- **The plan, in order:**
  1. Secure the repo and commit the work (Phase 0).
  2. Finish the half-done parts (1).
  3. Make a claims ledger the system of record (2).
  4. Add the official sources that state owners, boards and groups (3), and scale news extraction behind a gold set (4).
  5. Compute ownership chains and board networks (5).
  6. Serve them through a v2 API and frontend (6).

## Resume here (checkpoint 2026-12-17)

- **Code:**
  - `main` has Phases 0–1 (PR #1).
  - Phase 2 (claims ledger) is complete on `feat/claims-ledger`: pushed, waiting to be merged into `main` through a PR. The CI result for its last push (`8e784d9`) was not checked; every earlier push of the branch passed all four jobs.
- **Owner actions still open:**
  1. merge that PR;
  2. protect `main` (PR plus the `guard`, `backend`, `scraper` and `graph` checks);
  3. ask GitHub Support to purge `3e06fe3`;
  4. rotate credentials;
  5. copy `backups/2026-12-16/` off the machine;
  6. decide whether to install the daily launchd job (`ops/README.md`).
- **Data on disk (gitignored):**
  - 4,920 clean articles and two ilboursa company snapshots;
  - `data/kg.db` built;
  - all 163 `needs_review` holders decided.
  - businessnews Nov 25 → Dec 16 is missing. The paused crawl resumes with `scraper/.venv/bin/python scraper/businessnews.py --days 90`.
- **Phase 1 leftovers:**
  - re-run `scrape-auditor` on businessnews and ilboursa: the cleaner fixes are merged but not re-audited;
  - turn on the daily schedule.
- **Next:**
  - **Phase 3**, official sources in the order of decision D3: CMF → BVMT → GLEIF → Wikidata → RNE. Start with a `site-scout` profile per source.
  - **Phase 4** can run alongside: label the gold set, then a bake-off between OpenRouter and Ollama.

## Progress log

- **2026-12-16, Phase 0 (security and commits):**
  - `main` rebuilt without `3e06fe3` and force-pushed (`e9b103f`), with a security notice in the README. Tagged `v1-legacy`.
  - The v2 work is committed as atomic commits on `feat/v2-foundation`. Ruff is clean on the v2 code; 25 backend tests and 4 scraper tests pass.
  - The gold set is split into labels (`eval/gold.jsonl`, committed) and article text (`eval/gold_text.jsonl`, local only).
  - Catch-up crawls started for all three sources.
  - Build and CI, plus the first Phase 1 fixes, are handed to subagents, with review before merge.
- **2026-12-17, Phase 1, first round.** Four subagents did the work; each change was reviewed, sent back once where needed, and then merged.
  - **Graph:**
    - `clean.py` alone decides article ids. ABOUT links to a missing article went from 7 to 0 on the October data.
    - Every ilboursa snapshot is kept: ownership and role edges are keyed by date.
    - Company financials are per-company `FinancialPeriod` nodes: 433 `HAS_FINANCIALS` edges replace 1,874 `REPORTS` edges into shared hubs.
  - **Cleaner:**
    - a stricter byline rule;
    - empty `category`/`tags` stored as null (1,269 records);
    - the normalization policy documented in `scraper/README.md`.
  - **Daily run:** `make daily` writes a manifest per run and has per-step timeouts and a run lock. The launchd template is in `ops/`, not installed.
  - **Build and CI:**
    - uv projects and locks, pinned to Python 3.12;
    - lazy LLM SDK imports;
    - a hidden-payload guard (whitespace runs, long lines, invisible and bidi Unicode);
    - GitHub Actions with SHA-pinned actions.
  - **Still open in Phase 1:**
    - re-audit businessnews and ilboursa after the catch-up crawl;
    - turn on the daily schedule;
    - back up the raw corpus off this machine.
- **2026-12-17, Phase 2, claims ledger.** Design in `docs/design-claims-ledger.md`; code in `backend/kg/` (db, registry, names, ingest, project, build, review), on branch `feat/claims-ledger`.
  - **Real data** (two ilboursa snapshots, 3,852 articles):
    - the build projects 238 ownership and 155 role edges as dated intervals, and the BTE CEO change ends one of them;
    - 2,431 `MENTIONS` and 497 `ABOUT` edges, where ilboursa listings and gazetteer hits for the same pair are merged into one edge;
    - 100% of edges carry evidence and a method;
    - two builds are byte-identical;
    - a build takes about 30 s.
  - **Neo4j:** the write path is verified in CI against a real `neo4j:5.16` service.
  - **Daily run:** `make daily` now runs the build.
  - **Done (2026-12-17):** all 163 `needs_review` holders decided (`backend/registry/curated/`).
    - 140 accepted as guessed.
    - 20 corrected:
      - insurers and banks that were typed as plain companies;
      - three institutions;
      - one "group" that is a state company;
      - one fixed name.
    - 2 mapped to existing entities. Tunisie Leasing → TLS, which makes TLS a 36.51% holder of TINV.
    - 1 rejected: the Casablanca free float.
    - The build has 0 open review items, so Phase 2's exit criteria are met.
- **2026-12-17, catch-up crawl stopped at the owner's request.** The corpus is 4,920 clean articles:

  | Source | Articles | Coverage |
  |---|---|---|
  | businessnews | 2,135 | Aug 17 → Nov 24, no gaps; 205 paywalled articles skipped |
  | webmanagercenter | 2,067 | Aug 17 → Dec 16; 2 Sundays empty |
  | ilboursa | 718 | Aug 17 → Dec 16; mostly weekends missing |

  - Plus two ilboursa company snapshots (October and December).
  - The build links 1,931 articles (2,971 `MENTIONS`, 558 `ABOUT`).
  - businessnews Nov 25 → Dec 16 is missing. The crawl's checkpoint is kept, so `scraper/.venv/bin/python scraper/businessnews.py --days 90` resumes it.

## 0. Security incident (July 2026), resolved in Phase 0

- **The commit.** On 2026-07-06, commit `3e06fe3` ("Fix typo in README clone instructions") was pushed with the owner's credentials, 28 seconds after a real edit made in GitHub's web editor. It did not come from the web editor: its committer is not `GitHub`.
- **The payload.** The commit appended an obfuscated payload to `frontend/vite.config.js`, hidden after a long run of whitespace. The file grew from 280 bytes to 35 KB. Any vite command runs it: `npm run dev`, `npm run build`, and the frontend image build in `docker-compose.prod.yml`.
- **Where it came from.** The commit also added `branch_structure.json`, `temp_auto_push.bat` and `temp_interactive_push.bat` to `.gitignore`. These are the helper files of a script that pushes from an infected Windows machine.
- **The fix.** On 2026-12-16, `main` was rebuilt without the commit (`a81d45a` → `4de7ff4` → README fix → security notice) and force-pushed. On the maintainer's development machine, nothing suggests vite ran in that period.
- **Still open, for the owner:**
  - credential rotation and checks of other repositories;
  - asking GitHub Support to purge cached views of `3e06fe3`;
  - branch protection on `main` (Phase 0, step 5).

## 1. Where things stand (2026-12-16)

| Area | Done (all uncommitted) | Missing or wrong |
|---|---|---|
| Scraping | Scrapling spiders for ilboursa (companies and news), businessnews and webmanagercenter; site profiles; `probe.py`; spider tests pass. | The businessnews crawl stopped at 2026-09-18 and left a checkpoint in `scraper/crawl/businessnews`. Nothing has been scraped since 2026-10-17. There are no daily runs. |
| Corpus | 1,846 clean French articles from 2026-08-17 to 2026-10-17: businessnews 780, webmanagercenter 738, ilboursa 328. 88 listed companies, each with ISIN, owners (321 rows in all), leaders (154), 5 years of financials and sector. | Only one snapshot of the company data. The businessnews and ilboursa audits failed the 95% gate, and neither was re-run after the fixes. |
| Graph model | `ontology_v2.py`: stable ids, type labels, and no edge without a source. | A reload overwrites `pct` and `as_of` (MERGE, then SET), so no history is kept. Company financials are 1,874 `REPORTS` edges into 5 shared indicator nodes; these hubs put every company two hops from every other. 7 of the 87 ilboursa `ABOUT` links miss the cleaned article: 5 because `clean.py` normalizes the URL before hashing it (non-breaking spaces, `œ`, `ᵉ`) while `ilboursa_loader` hashes it raw, and 2 because the article isn't in the clean corpus. |
| Entities | ilboursa loader, dry run: 168 companies, 175 people, 50 groups, 238 ownership edges and 154 role edges. Gazetteer of 88 companies and 23 institutions. | 165 nodes are flagged `needs_review` and were never reviewed. The two loaders resolve names separately, with no shared registry. The gazetteer has no people or groups, so only 686 of 1,846 articles (37%) link to any entity. People are keyed by name slug, so homonyms merge and spelling variants split. |
| LLM extraction | Provider-generic layer (Claude, Ollama, OpenRouter, OpenAI-compatible). Per-article extractor with a verbatim-evidence check and a review queue. 25 backend tests pass. | Never run at scale: `scraper/data/extracted/` is empty. The review queue is a JSONL file with no workflow. |
| Evaluation | 50-article gold sample and a scorer. | None of the 50 is labelled, so extraction quality is unknown. |
| Serving | — | The API and frontend still read the v1 model, keyed by name. `POST /api/graph/cypher` runs any Cypher, with open CORS and no auth. |
| Repo | — | See below. |

Repo problems:
- The v2 work is uncommitted on `main`: 10 modified paths and 21 new ones.
- `CLAUDE.md` and `.claude/` (which holds the agents) are gitignored.
- Four empty junk files are tracked: `CA-none-any.whl`, `CACHED`, `exporting`, `resolve`.
- There is no CI.
- Dependencies are installed ad hoc with `uv run --with …`. The documented test command runs only 2 of the 5 v2 test files, and 2 of the remaining ones also need `anthropic` and `ollama`.
- `eval/gold.jsonl` contains the full text of 50 copyrighted articles.

Not checked: whether the v2 graph was ever loaded into Neo4j, because Docker wasn't running.

## 2. Target: what "world class" means here

| Measure | Today | Target |
|---|---|---|
| Companies with a full profile | 88 listed companies, from ilboursa only | Every issuer the CMF supervises, each confirmed by at least 2 sources |
| Ownership | 238 undated holder → company edges, from one snapshot | Holders of 1% or more, with an as-of date and history. Subsidiaries with % from consolidation perimeters. Look-through ownership. |
| People | 175, chairs and CEOs only | Board members, executives and permanent representatives of listed companies. Heads of key institutions and public enterprises. Careers with since/until dates. |
| Groups and families | 50, guessed from keywords | Reviewed group and family nodes, each with its companies |
| Articles linked to at least one entity | 37% | At least 80% |
| Provenance | A source URL on every edge | On every fact: source, evidence (a sentence, or a page and table row), method and version, and dates |
| Extraction quality | Not measured | Relation precision of at least 0.90 and recall of at least 0.60 on a 100-article gold set |
| Duplicate entities | Unknown | Under 1% on a reviewed sample |
| Freshness | 2 months behind | Daily: news within 24 h, filings within 48 h |

## 3. Architecture decisions

### A1. A claims ledger is the system of record, and Neo4j is rebuilt from it

- Every fact from any source becomes one claim row with these fields:
  - subject, predicate, and object or value;
  - qualifiers (pct, role, period, unit);
  - `valid_from`, `valid_to`, `as_of`;
  - document and evidence;
  - method and version (`ilboursa-table@1`, `llm:<model>@prompt-3`);
  - confidence;
  - status: auto, accepted, rejected or needs_review;
  - run id.
- The store is SQLite (`data/kg.db`), next to the raw corpus. It is small, transactional, and needs no server.
- Neo4j becomes a read model. A projector rebuilds it from scratch out of the accepted claims and the registry, which takes seconds at this size. Loaders and extractors stop writing to Neo4j.
- Why:
  - History comes for free: a snapshot is a claim with a different `as_of`.
  - Re-running one method replaces only that method's claims. Today you have to `--reset` and reload everything in order.
  - When sources conflict, both claims stay visible.
  - A single claim, or a whole source, can be retracted.
  - Models and prompts can be compared.

### A2. One registry for identity, with human decisions in git

- Every loader and the extractor consult the same registry. It holds:
  - canonical id and type;
  - names and aliases (French now, Arabic later);
  - external ids: ticker, ISIN, LEI, Wikidata QID, RNE identifier.
- Review decisions are curated files in git, reviewed as diffs: `backend/registry/curated/{entities,merges,rejections}.jsonl`. The gazetteer folds into these files. A merge leaves a redirect from the old id.
- People:
  - Ids stay `person:<slug>`. Homonyms get a suffix through curation.
  - Matching uses a table of Tunisian name variants (Mohamed/Mohammed/Med, Abdelaziz/Abdel Aziz, honorifics, particles) and context (same company, same role).
  - Two people are only ever merged by a curation decision.

### A3. Ontology v2.1: small, dated, and aligned with an established schema

- Every fact that changes over time carries `valid_from`, `valid_to` and `as_of`.
- `HOLDS_ROLE_AT` changes in two ways:
  - It gets a normalized `role_type` next to the raw `role`: chair, CEO, chair-CEO, deputy CEO, board member, management board, supervisory board.
  - It also covers institution roles: governor, minister, CEO of a public enterprise.
- These are added because filings state them:
  - `REPRESENTS`: the permanent representative of a corporate board member.
  - `AUDITED_BY`.
  - `FAMILY_OF`, only when a source says so.
  - The label `Fund`: SICAV, SICAR and FCPR funds are frequent holders.
  - The label `Family`, as a kind of `Group`.
  - The label `Document`, for filings, next to `Article`.
- Company financials move off the shared hubs into one `FinancialPeriod` node per company and year. `Indicator` and `REPORTS` stay for macro series from the BCT and INS.
- Relation semantics follow FollowTheMoney's link types (Ownership, Directorship, Representation, Family, Membership), so the data can be exported later without remodelling.
- Derived facts (`CONTROLS`, look-through ownership, inferred group membership) carry `derived: true` and are never mixed with stated facts.

### A4. Official structured sources first, news second

Filings state ownership, boards and groups precisely. News mostly confirms changes and dates them.

### A5. LLM extraction is targeted, measured and versioned

- The LLM only runs on articles with a registry hit or a relation cue word.
- Every claim records the model and the prompt version.
- A model or prompt change ships only if it improves the gold-set scores.

### A6. Keep Neo4j and run analytics in Python

Neo4j 5 with APOC is enough at this size. Look-through ownership, control chains and board-network metrics run in Python (networkx), and their results come back as derived claims.

### A7. Repo and workflow

- `backend/` and `scraper/` each get a `pyproject.toml` and a `uv.lock` (Python 3.12). These replace the `uv run --with …` invocations and the stale `requirements.txt`.
- `main` is protected. Work lands from short branches through PRs, with CI running:
  - ruff and the backend pytest suite;
  - the scraper tests;
  - a hidden-payload guard that fails on very long lines or long runs of whitespace in tracked source files;
  - later, the frontend lint and build.
- Data stays out of git. The raw corpus, `kg.db` and Neo4j are backed up separately.
- No article text goes into the public repo. Gold labels are committed with URL and id, and the text is joined locally.

## 4. Roadmap

Sizes are rough and assume one person working with Claude Code: S is at most 1 day, M is 2–5 days, L is 1–2 weeks.

The order is 0 → 1 → 2 → 3 and 4 in parallel → 5 → 6. Scouting for Phase 3 can start during Phase 1.

### Phase 0: secure and commit (S–M)

1. **Back up first.** Run `git bundle create ../tekg-backup.bundle --all`, and make a tarball of the untracked work and of `scraper/data/`, which exists only on this Mac.
2. **Rewrite the history (D1, decided).**
   1. Run `git reset --soft 4de7ff4`, which keeps the working tree.
   2. Recommit the README fix without the payload or the `.gitignore` lines.
   3. Force-push with lease once this Mac's SSH access to GitHub works again.
   4. Ask GitHub Support to purge cached views of `3e06fe3`.
3. **Commit the v2 work** on a `feat/v2-foundation` branch as atomic conventional commits, each passing its own tests:
   1. `chore: ignore scraper output and AI-tool files, remove stray empty files`
   2. `feat(llm): provider-generic LLM layer with Claude and OpenAI-compatible clients`
   3. `feat(scraper): Scrapling spiders for ilboursa, businessnews and webmanagercenter`
   4. `feat(scraper): cleaner with junk stripping, date normalization and dedup`, together with the audits
   5. `feat(graph): ontology v2 and ilboursa structured-data loader`
   6. `feat(extraction): gazetteer pass and articles loader`
   7. `feat(extraction): per-article LLM extractor with review queue`
   8. `feat(eval): gold-set sampler and scorer, labels without article text`
   9. `style: fix ruff findings in the v2 code`
   10. `docs: rebuild plan and roadmap`, plus `skills-lock.json`
   11. Then, from the subagents: `build: pyproject and uv lock for backend and scraper` and `ci: tests, lint and hidden-payload guard`
4. **Merge.** Tag `v1-legacy` on the cleaned `main`, open the PR, and merge it when CI is green.
5. **Protect `main`.**
   - Require a PR and green CI, including for administrators, and require signed commits.
   - Turn on secret scanning and Dependabot.
   - Add a README note for anyone who cloned the repo between 2026-07-06 and the fix.

Exit when:
- GitHub serves a clean `vite.config.js`.
- Your credentials are rotated.
- The v2 work is on `main` with CI green.
- Branch protection is on.

### Phase 1: finish what is half done (M)

1. **Fix the bugs found on 2026-12-16.**
   - Share one `article_id()`, built from the canonical normalized URL, between `clean.py` and every loader.
   - Stop overwriting ownership and roles on reload. Until Phase 2, key those edges by `as_of`.
   - Move company financials off the shared indicator nodes.
   - Make `backend/llm/__init__.py` import each provider SDK only when `get_llm()` asks for it. Today a missing `anthropic` or `ollama` package breaks every import of `backend.llm`, including tests that don't use it.
2. **Catch up the corpus.**
   - Resume businessnews from 2026-09-18.
   - Scrape all three sources from 2026-10-17 to today.
   - Re-scrape the ilboursa company pages. That gives a second snapshot, and with it the first real change history.
3. **Close the audit failures.**
   - Move inline ilboursa bylines ("Par …") into `author`.
   - Make `category` and `tags` null instead of `[]`.
   - Write down the apostrophe policy.
   - Re-run `scrape-auditor` on businessnews and ilboursa.
4. **Set up a daily run, `make daily`.** It scrapes since the last successful run, cleans, loads and computes metrics.
   - Each run writes a manifest to `data/runs/<timestamp>.json`.
   - The run exits non-zero when a source returns nothing.
   - It is scheduled with launchd on this Mac (D8).
5. **Back up the raw corpus** off this Mac.

Exit when:
- The three sources pass the audit gate.
- The corpus is continuous from 2026-08-17 to today.
- The daily run has worked unattended for 7 days in a row.

### Phase 2: claims ledger and one registry (L)

1. Create `data/kg.db` with the tables `documents`, `entities`, `aliases`, `external_ids`, `claims`, `runs` and `review_queue`.
2. Move to the curated files in git (A2), with the gazetteer folded in.
3. Make the loaders and the extractor emit claims. A run is idempotent per document, method and version.
4. Write the projector, which fully rebuilds Neo4j from the registry plus the accepted claims. It keeps the v1 `type` property until Phase 6.
5. Add a review CLI, `python -m backend.review`.
   - It groups queue items by name, with counts and evidence.
   - Each item is accepted as a new entity, mapped to an existing id, or rejected. The decision is written to the curated files.
   - Start with the 165 ilboursa holders (AfricInvest, CDC, CNSS, Arab Bank, the FCPRs…). There are few of them and they matter a lot.
6. Apply the person-matching rules (A2) and ontology v2.1 (A3).

Exit when:
- Neo4j rebuilt from scratch matches today's dry-run counts, with every difference explained.
- The two ilboursa snapshots show as history.
- No ilboursa holder is left unreviewed.
- Every edge carries a source, evidence and a method.

### Phase 3: official sources for owners, boards and groups (L, the biggest gain)

Each source goes through the same steps:
1. A `site-scout` profile, which you review.
2. A spider or loader.
3. A `scrape-auditor` pass at 95% or better.
4. A report of where it disagrees with the other sources.

The sources, in order:
1. **CMF (cmf.tn).**
   - **Daily *Bulletin officiel* PDFs:** threshold-crossing declarations, shareholder pacts, takeover offers, general-meeting notices and resolutions, and sanctions. File names are mostly `boYYMMDD.pdf` but not consistently, so find them from the listing page rather than guessing.
   - **Issuers' financial statements and annual reports:** capital structure, board composition, auditors, and the consolidation perimeter (subsidiaries with %).
   - **The list of supervised issuers:** this takes coverage beyond the 88 listed companies.
2. **BVMT (bvmt.com.tn).** Issuer pages and notices, for cross-checks and corporate actions.
3. **GLEIF.** The golden copy plus the Level 2 relationship files (direct and ultimate parents), filtered to Tunisian entities and to the foreign parents of Tunisian entities. This is open data, downloaded in bulk.
4. **Wikidata.** QIDs, labels and aliases (Arabic included) for companies, institutions and public figures. Used for ids and aliases only.
5. **RNE *bulletin officiel*.** Incorporations, capital changes, and director appointments and departures for non-listed companies.
   - Only after checking its terms of use.
   - Targeted at the companies of known groups, not downloaded in bulk.
6. **Group websites, by assisted curation.** The top 30 or so groups publish their own lists of subsidiaries and leaders. Enter them in the curated files with their source URLs.
7. **Document pipeline.**
   - PDFs go into the raw store with a sha256 and metadata.
   - Text is extracted with PyMuPDF and tables with pdfplumber, with a Tesseract OCR fallback reused from `backend/processing/pdf_extractor.py`.
   - A section finder looks for "Structure du capital", "Conseil d'administration", "Périmètre de consolidation" and "Franchissement de seuil".
   - Table rows become claims by rule. The LLM reads only the unstructured sections.
   - Evidence is the document, the page and the table row.

Exit when:
- Every listed company has its board, its auditors and a dated ownership from a filing.
- At least 20 groups have reviewed member companies.
- Disagreements between ilboursa, the BVMT and the CMF are listed, not hidden.

### Phase 4: news extraction at scale, measured (M–L, alongside Phase 3)

1. **Grow the gold set to 100 articles:** the 50 already sampled, plus 50 relation-rich ones picked by cue words (nommé, actionnaire, détient, cession, acquisition, augmentation de capital, conseil d'administration, OPA, introduction en bourse).
   - An LLM drafts the labels and you correct them, which takes about 5 minutes per article.
   - Add about 20 PDF sections for Phase 3.
2. **Bake-off (D4, decided: OpenRouter and local Ollama).**
   - Run three models on the gold set: two OpenRouter models (one free, one paid) and the largest Ollama model this Mac runs comfortably.
   - Compare precision, recall and F1 per relation type, and the cost per article.
   - Pick a default model and a fallback, and record the prompt version.
3. **Targeting.** Extract only from articles with a registry hit or a cue word.
4. **Backfill, then daily runs.**
   - Claims are tagged with the model and prompt version.
   - The review queue is triaged weekly.
   - Names that keep recurring are promoted to the registry.
5. **Events.** Appointments with dates, M&A, capital increases, dividends, IPOs and ratings become `Event` nodes linked by `INVOLVES` with a role.
6. **People found in the news** enter the graph according to the D10 policy.

Exit when:
- Relation precision is at least 0.90 and recall at least 0.60 on the gold set, including for each of `HOLDS_ROLE_AT`, `OWNS_SHARES` and `PART_OF_GROUP`.
- Entity precision is at least 0.95.
- No claim lacks verbatim evidence.

### Phase 5: graph intelligence (M)

- **Ownership.**
  - Look-through ownership: the product of the percentages along each chain, summed over chains, and safe against cycles.
  - Control chains and cross-holdings.
  - Inferred group trees. These are derived and go to review before they become `PART_OF_GROUP`.
- **Board interlocks.** People on several boards, the co-director network, centrality, communities.
- **Time.** Ownership and boards as of any date, and a weekly "what changed" report.
- **A quality dashboard for each run.** Duplicates, orphans, review backlog, freshness per source, and evidence coverage.

Exit when the look-through results have been checked by hand on 10 groups you know well.

### Phase 6: serve it and retire v1 (L)

- **API v2, keyed by id:**
  - entity, and search over names and aliases;
  - ownership upward and downward, with look-through;
  - boards, people and careers;
  - groups and the events timeline;
  - claims and provenance, changes, and stats.
- **Hardening:**
  - Remove `POST /api/graph/cypher`, or make it read-only behind auth.
  - Restrict CORS.
  - Add an API key and a rate limit if the API is exposed.
  - Serve snippets and links only, never full article text.
- **Frontend:**
  - an entity page with ownership tree, board, timeline and news;
  - a group explorer and a person network;
  - a review-queue screen.
- **Retire v1:**
  - Delete the PDF chunk pipeline, the spaCy NER, the old scrapers, `/api/scraping`, the v1 ontology and routes, and the old graph view.
  - Keep the upload endpoint; it feeds the Phase 3 document pipeline.

Exit when:
- The frontend uses only v2 endpoints.
- The v1 code is deleted.
- CI is green.

### Phase 7: later

- Arabic sources and Arabic name matching.
- More news sites: the leaders.com.tn "Nominations" section, Tustex, African Manager, La Presse, TAP.
- Questions in plain language, answered with citations.
- A public read-only deployment.
- Export to FollowTheMoney or BODS.

## 5. Decisions needed

| # | Decision | Status | Choice |
|---|---|---|---|
| D1 | Remove the malicious commit from history with a force-push, or fix forward | Decided 2026-12-16 | Rewrite the history, after the backup |
| D2 | Adopt the claims ledger and projector (A1) | Proposed default | Yes |
| D3 | Which new sources to add, and in what order | Decided 2026-12-16 | CMF → BVMT → GLEIF → Wikidata → RNE (after a terms check) → group websites. More news sites wait for Phase 7. |
| D4 | Which LLM providers to use, and a monthly budget | Decided 2026-12-16 (providers) | OpenRouter and local Ollama; no Claude API for now. The budget is set from the bake-off's token report. |
| D5 | Whether article text goes into the public repo | Proposed default | Labels, URLs and ids only; the text stays local |
| D6 | Arabic | Proposed default | Phase 7; collect Arabic aliases from Wikidata in the meantime |
| D7 | Paywalled businessnews articles | Proposed default | Skip them |
| D8 | Where the daily run lives | Proposed default | This Mac (launchd) first, a small server later |
| D9 | Whether to version the agent instructions (`CLAUDE.md`, `AGENTS.md`, `.claude/agents`, `.codex/agents`) | Decided 2026-12-16 | Kept private. `.gitignore` already marked `CLAUDE.md` as "not for public repo", so `AGENTS.md`, `.claude/`, `.codex/` and `.agents/` are ignored too. |
| D10 | When people and roles found only in news enter the graph | Decided 2026-12-16 | Automatically when at least 2 independent sources, or one filing, agree; otherwise after review |

## 6. Risks

- **Wrong links to people.** Wrongly tying a person to a company or a family is a reputational and legal risk.
  - Every fact about a person needs evidence.
  - Derived facts are labelled.
  - Every fact can be corrected: add it to the rejection file, then rebuild.
- **Personal data.** Tunisia's data-protection law applies (organic law 2004-63; check whether it has been replaced). Keep only professional facts, from public sources, about people acting in a business or public role. No private contact details.
- **Copyright.** The graph keeps facts, short evidence quotes and links. Full article texts stay local.
- **Sources that change or block us.**
  - Obey robots.txt, rate-limit, and stop on errors.
  - Keep selectors in the site profiles.
  - Audit after every change.
  - Alert when a source returns nothing.
- **LLM cost and drift.** Targeted runs, versioned prompts, and a gold-set regression check before any change.
- **A single machine.** Until Phase 1, step 5, the raw corpus and `kg.db` exist only on this Mac.

## Sources checked while writing this

- CMF communiqué on threshold-crossing declarations: <https://www.cmf.tn/sites/default/files/pdfs/publications/avis-et-communiques/com_011107.pdf>
- A CMF *Bulletin officiel* issue: <https://www.cmf.tn/sites/default/files/pdfs/publications/bulletin-officiel/bo260626.pdf>
- RNE *bulletin officiel* service page: <https://idaraty.tn/public/index.php/fr/procedures/bulletin-officiel-rne>
- GLEIF golden copy and Level 2 files: <https://www.gleif.org/en/lei-data/gleif-concatenated-file/lei-download>
