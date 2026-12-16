# Audit: webmanagercenter cleaned articles (2026-10-17)

## Header

- Input file: `/Users/adem/Projects/personal/Tunisian-Economy-Knowledge-Graph/scraper/data/clean/articles.jsonl`
- Filtered to `"source": "webmanagercenter"`: **421 records** (the file also holds ilboursa and businessnews records, which were not audited).
- Sample size: **20** (of 421), single source so no proportional split.
- Sampling command (filter first, then sample):
  `python3 -c "import random,sys; l=open(sys.argv[1]).readlines(); random.seed(20261017); random.shuffle(l); print(''.join(l[:20]),end='')" <webmanagercenter-only.jsonl>`
  Seed `20261017`, applied to the filtered 421-line file.
- Duplicate and completeness checks: all 421 webmanagercenter records.
- Live requests used: **30 of 30** (20 via `scraper/tools/probe.py`, one per sampled URL, for canonical + JSON-LD; 10 via `scrapling extract get --ai-targeted`, for body edges). `sleep 2` before each.
- Coverage limit: the request budget allowed live body verification for **10 of 20** sampled records (sample positions 0 to 9). Records at sample positions 10 to 19 were checked on title, date, author, category and canonical only. Their body text was checked against stored-text patterns only.

## Per-field results (sample, n = 20)

| field | checked | passed | missing | failed | pass % |
|---|---|---|---|---|---|
| title (after `’`→`'` and entity decode) | 20 | 20 | 0 | 0 | 100.0 |
| published_at (same instant as JSON-LD UTC, +01:00) | 20 | 20 | 0 | 0 | 100.0 |
| body_text (live edges, 10 records) | 10 | 10 | 0 | 0 | 100.0 |
| lang | 20 | 20 | 0 | 0 | 100.0 |
| url (canonical, no tracking params) | 20 | 20 | 0 | 0 | 100.0 |
| id (sha1 of canonical url) | 20 | 20 | 0 | 0 | 100.0 |
| author (vs JSON-LD author name) | 20 | 20 | 0 | 0 | 100.0 |
| category (vs JSON-LD articleSection) | 20 | 20 | 0 | 0 | 100.0 |

Notes on the table:
- `published_at`: stored times equal JSON-LD UTC plus one hour in all 20. Example: JSON-LD `2026-10-13T23:20:58+00:00` is stored as `2026-10-14T00:20:58+01:00`, which is correct. No future dates, no pre-2000 dates, no missing offsets, no swapped days. File-wide range is 2026-09-16 to 2026-10-17.
- `lang`: checked from article text, since no `<html lang>` probe was run. All 421 records are `fr`, which matches the text.
- `url`: canonical was read from the live page for all 20. Records at sample positions 5 to 19 were verified from saved probe output with zero mismatches. Positions 0 to 4 were read from console output and matched.
- `body_text`: first and last 40 characters of the stored text were found in the live markdown for all 10 live-checked records. Two apparent mismatches were formatting only (a markdown link inside the first sentence, and `*Abou SARRA*` against a plain stored byline).

Sample result: no failed records. Every field is at or above the 95% gate on the sample. The gate is only partly proven for body text, since 10 of 20 records were checked live.

## Worst records

No sampled record failed a live check. The records below are the worst on the stored-text checks across all 421. Live values are shown where a live check was made. "not live-checked" means the record was outside the live body sample.

| id | field | stored value (≤120 chars) | live value | URL |
|---|---|---|---|---|
| 642406af80 | body_text | `…https://www.webmanagercenter.com/kiosque/ [Télécharger] [Retour au Kiosque]… Télécharger (PDF, Inconnu) … Accès : kiosque WMC` | not live-checked | https://www.webmanagercenter.com/2026/10/01/573756/wmc-lemag-n258-reformes-en-tunisie-du-diagnostic-a-lepreuve-de-lexecution/ |
| 6d4e31000f | body_text | Lead paragraph `Pourquoi la baisse du chômage tunisien peut-elle être trompeuse ? Parce qu'entre T1 et T2 2026…` appears twice | not live-checked | https://www.webmanagercenter.com/2026/09/18/572968/emploi-tunisie-derriere-le-chomage-a-149-76-600-femmes-actives-de-moins-en-trois-mois/ |
| 629e30c933 (sample pos 6) | body_text | tail `…A bon entendeur !!!\n\nAbou SARRA` (author signature kept in body) | `…A bon entendeur !!!\n\n*Abou SARRA*` | https://www.webmanagercenter.com/2026/10/13/573538/elevage-un-plan-de-reconstitution-du-cheptel-qui-risque-dechouer-par-leffet-de-la-contrebande/ |
| ccb2c2b679 | body_text | tail `…Site BCT` (source credit line) | not live-checked | https://www.webmanagercenter.com/2026/09/17/572901/tourisme-et-diaspora-1222-milliards-de-dinars-face-au-deficit-commercial/ |
| 57d2780c9e | body_text | body ends with a signature-like name line | not live-checked | https://www.webmanagercenter.com/2026/09/25/573395/commerce-exterieur-a-1785-milliards-de-dinars-fin-aout-le-record-de-2022-est-il-desormais-a-portee/ |
| d4160e83c0 | body_text | body ends with a signature-like name line | not live-checked | https://www.webmanagercenter.com/2026/10/13/573537/index-teha-sur-lattractivite-economique-la-tunisie-classee-105eme-sur-un-total-de-146-pays-etudies/ |
| 3b9969177d | body_text | `…taux d'appui varie entre 50 % et 70 %` (ad-like word `publicité`, article text) | not live-checked | https://www.webmanagercenter.com/2026/10/07/574096/easy-export-comment-le-foprodex-soutient-les-artisans-exportateurs/ |
| b41e2c6d7e | body_text / lead | `…Crédits à l'Exportation (ICIEC)…` (matches the photo-credit pattern on `Crédit`; article text, not a credit) | not live-checked | https://www.webmanagercenter.com/2026/10/09/574344/investissement-en-tunisie-la-tia-renforce-sa-cooperation-avec-liciec/ |
| 28d646c444 | body_text | `…ne plus inscrire les produits français dans leurs PPI` (matches newsletter pattern `inscrire`; article text, not a newsletter) | not live-checked | https://www.webmanagercenter.com/2026/09/30/573687/algerie-france-les-produits-francais-face-a-un-nouveau-verrou-commercial/ |
| 302ed5bef4 | body_text | `…selon sa page Facebook…` (article text that names Facebook, not a share widget) | not live-checked | not recorded in this run |

The last three rows (3b9969177d, b41e2c6d7e, 28d646c444) are false positives of the keyword scan, not defects. They are listed so the cleaner does not over-match.

## Junk patterns

Counts are across all 421 stored records, unless marked as sample.

| pattern (regex or exact string) | where | count |
|---|---|---|
| `\[Télécharger\] \[Retour au Kiosque\]…` (exact) | body_text | 2 (in 642406af80) |
| `Télécharger \(PDF, Inconnu\)` (exact) | body_text | 2 (in 642406af80) |
| `Accès : kiosque WMC` (exact) | body_text | 1 |
| `https://www\.webmanagercenter\.com/kiosque/` (exact) | body_text | 1 |
| `\n\n\*?[A-Z][A-Za-zéèÉ]+ [A-Z]{3,}\*?\s*$` (author signature at the end of body) | body_text | 4 records (ccb2c2b679, 57d2780c9e, d4160e83c0, 629e30c933). Sample: 1 (629e30c933). |
| repeated paragraph (any paragraph over 40 chars occurring twice) | body_text | 1 record (6d4e31000f) |
| `^Site\s*:` (source or contact line, probably real content) | body_text | 35 records. Ambiguous, see notes. |
| `^Source\s*:` | body_text | 7 records. Ambiguous. |

No occurrences of: `Lire aussi`, `À lire`, `La suite de l'article sur`, `&nbsp;` or other HTML entities, HTML tags, `essb` share markup, newsletter sign-up text, embedded tweets, `Par :`/date lines, `MOTS CLES`, markdown syntax, non-breaking spaces. Stored bodies are clean on those patterns. The sampled edge text had no share, newsletter or photo-credit leftovers.

Note on the live pages: the rendered markdown has a site footer containing `Newsletters`, `Pub` and `SUIVEZ-NOUS`. None of these leaked into stored body text.

## Duplicates (all 421 records)

- Duplicate `id`: **0** records.
- Duplicate `content_hash`: **0** records.
- Duplicate `url`: **0** records.
- Near-duplicate titles (normalized Levenshtein distance ≤ 0.1, after lowercasing, whitespace collapse and `’`→`'`): **0** pairs. This used the full pairwise check on all 421 titles.
- `id` equals sha1 of the stored url for all 421 records.

## Field completeness (all 421 records)

| field | non-null | % |
|---|---|---|
| id, source, url, title, body_text, lead, lang, published_at, author, category, content_hash, scraped_at, profile_version | 421 | 100.0 |
| tags | 412 | 97.9 |
| also_published_at | 0 | 0.0 |

`also_published_at` is empty for every webmanagercenter record. This may be expected for this source, but it means the field carries no information here.

Note: author values are `walid` (223), `Raja Bessais` (183) and `hechmi` (15). The 15 `hechmi` records were not in the sample and are not checked live.

## Notes

- **Possible prompt injection:** none found. A keyword scan for `assistant`, `instruction` and `ignore` found 5 hits, all in ordinary article prose (for example, "assistants capables d'écrire", "conformément aux instructions du président"). None of them is an instruction aimed at an agent.
- **Probe fault (no request sent):** the first sampled batch failed because of a zsh word-splitting problem with `$PROBE`. The failed calls did not reach the site and were not counted. The calls were re-run with the absolute path to the probe.
- **Curly apostrophes:** the JSON-LD headlines contain `’`. The stored titles contain `'`. Treated as equal, as instructed.
- **HTML entities in JSON-LD:** headlines for 4 sampled records contain `&#8211;` or `&#8217;` (positions 2, 16, 17, 18). Stored titles are decoded correctly, so these pass.
- **Category shape:** for sample position 7 (f46f8e07cb), JSON-LD `articleSection` is an object with keys `0, 1, 3, 4, 5`, not a list. The values match the stored list.
- **Site/Source lines:** `Site :` and `Source :` lines appear in 35 and 7 bodies. They look like real credit lines in press-release-style articles, so they are not counted as junk. Reviewing a few by hand would settle it.
- **Live body coverage:** 10 of 20 sampled bodies were checked live. The 10 unchecked records should be re-checked if the budget allows.
- No files were edited. Temporary files were removed.
