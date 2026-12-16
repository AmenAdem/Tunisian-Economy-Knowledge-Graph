# scraper

Scrapling spiders for three Tunisian news and market sources, plus a cleaner that merges their output into one
article file. Own venv (Python 3.12); run everything from the repo root.

## Run

```bash
scraper/.venv/bin/python scraper/ilboursa.py --days 61         # companies + news
scraper/.venv/bin/python scraper/businessnews.py --days 61
scraper/.venv/bin/python scraper/webmanagercenter.py --days 61
scraper/.venv/bin/python scraper/clean.py                      # raw -> clean, prints counts
```

Spiders obey robots.txt, throttle (2 s floor) and resume through `crawldir`. Selectors live in
`scraper/site_profiles/*.json`; the cleaner reads each profile's `body_junk` patterns and `profile_version`.
Tests are plain-assert scripts: `scraper/.venv/bin/python scraper/test_clean.py` (also `test_ilboursa.py`,
`test_businessnews.py`, `test_webmanagercenter.py`).

## Data layout (`scraper/data`, gitignored)

| Path | Content |
|---|---|
| `raw/<source>/<date>.jsonl` | one spider record per line, as scraped (HTML body kept) |
| `clean/articles.jsonl` | cleaned, deduplicated articles from all sources |
| `clean/ilboursa_companies.jsonl` | ilboursa company records (`kind != "article"`), passed through |

## Clean article record

| Field | Type | Notes |
|---|---|---|
| `id` | str | sha1 of `url` |
| `source` | str | `ilboursa`, `businessnews` or `webmanagercenter` |
| `url` | str | canonical: no `utm_*`, `fbclid` or fragment |
| `title` | str | normalized (see below) |
| `published_at` | str or null | ISO-8601 in Africa/Tunis |
| `author` | str or null | page author, else an inline "Par <name>" byline, else null |
| `category` | list[str] or null | null when the page has none, never `[]` |
| `tags` | list[str] or null | null when the page has none, never `[]` |
| `lang` | str | `fr` or `ar` |
| `lead` | str | first body paragraph |
| `body_text` | str | paragraphs joined by a blank line, junk removed |
| `content_hash` | str | sha1 of the lowercased, whitespace-collapsed body |
| `scraped_at` | str | ISO-8601 |
| `profile_version` | int or null | version of the site profile used |
| `also_published_at` | list[str] | URLs of duplicates merged into this record |

Dedup: same `id` (latest scrape wins), same `content_hash`, or near-identical title across different sources
within 2 days. The earliest publication is kept.

## Text normalization policy

`clean.py` rewrites titles, bodies, authors, categories and tags with `norm()`:

- HTML entities are unescaped (twice), text is NFC, runs of whitespace become one space.
- Typographic apostrophes and quotes become ASCII: `’ ‘ ‛ ʼ` to `'`, `“ ” „` to `"`.
- Zero-width characters and soft hyphens are removed.
- French guillemets `« »` are kept.

This is on purpose. The gazetteer and the dedup keys need one spelling of "L'Etat" whatever the site typed.
The live pages mostly use `’`, so **auditors must compare cleaned text with apostrophes and quotes folded**:
a title that differs from the page only by `’` versus `'` is a match, not a mismatch.

Two other rules affect what you will see on a page but not in the record: "Par <name>" byline paragraphs
(first three or last paragraph) are removed from the body, and empty `category` and `tags` are null.
