# Audit: businessnews cleaned articles (2026-10-17)

## Header

- Input: `scraper/data/clean/articles.jsonl`, filtered to `"source": "businessnews"`: **724 records** (of 1790 total; ilboursa 328, webmanagercenter 738 excluded).
- Raw input for paywall and drop checks: `scraper/data/raw/businessnews/2026-10-17.jsonl` (734 records, 1 with `paywalled=true`).
- Sample: **20 records**, drawn from the 724 (proportional sampling on a single source).
- Sampling command: `python3 -c "import random,sys; l=open(sys.argv[1]).readlines(); random.Random(20261017).shuffle(l); print(''.join(l[:20]),end='')" <bn.jsonl> 20` (the shuffle is seeded with 20261017 so it can be reproduced).
- Live requests used: **30 of 30** (cap reached).
  - 23 scrapling `extract get --ai-targeted` calls: 20 sampled articles, 1 paywalled article, and 2 retries after timeouts. Scrapling retries internally, so a call can take several network attempts.
  - 7 `probe.py` calls for head-level values (canonical and JSON-LD) on records 03, 04, 09, 11, 12, 14, 18. The robots.txt cache was already warm, so no extra robots request was made.
  - Sleep 2 s before every request.
- Not checked live: 13 of the 20 sampled records have no canonical or JSON-LD check (budget). Their published time was checked against the visible on-page timestamp (minute precision). `tags`, `also_published_at`, `scraped_at`, `profile_version` were not checked live.

## Per-field table (20-record live sample, plus full-file completeness)

| field | checked | passed | missing | failed | pass % |
|---|---|---|---|---|---|
| title | 20 | 20 | 0 | 0 | 100.0 |
| published_at | 20 | 20 | 0 | 0 | 100.0 |
| body_text | 20 | 12 | 0 | 8 | **60.0** |
| lang | 20 | 20 | 0 | 0 | 100.0 |
| url (canonical) | 7 | 7 | 0 | 0 | 100.0 (13 not checked) |
| id (sha1 of url, full file) | 724 | 724 | 0 | 0 | 100.0 |
| author | 20 | 20 | 0 | 0 | 100.0 |
| category | 20 | 16 | 0 | 4 | **80.0** |

Notes on the table:
- **title**: compared after whitespace normalization, curly apostrophes turned straight, and NBSP folded. Entities such as `&#8211;` in raw are decoded in the cleaned record.
- **published_at**: all 724 values end in `+01:00` and are ISO-8601. No future dates, no dates before 2000, and no swapped day or month (all years are 2026). For the 20 sampled records the visible on-page time matches the stored minute. For the 7 probed records, JSON-LD `datePublished` (UTC, `+00:00`) converts to the same instant as stored (for example 09: `07:07:22Z` = `08:07:22+01:00`).
- **body_text**: the first 60 characters of the stored body appear at the start of the live article in all 20 records, so the opening is correct. The failures are all in the middle or end of the body (see the worst-records list).
- **lang**: stored `fr` (raw `fr-FR`), correct for all 20 records. The page language was verified from the article text, not the head.
- **url**: the stored url equals the raw url for all 724 records. No `utm_*` or `fbclid` in any of the 724 urls. The canonical link matched in all 7 probed records. For record 04 the probe output was clipped at 160 characters, so only the first 160 characters were compared.
- **author**: matches the JSON-LD author (the schema the spec designates) in the 7 probed records. For the other 13, the stored author matches the visible byline. Three visible bylines disagree with the JSON-LD author: records 03, 04 and 11 (see Notes).
- **category**: stored value is a list with only the first category. Four records have a second category on the page and it is dropped: 03 (`CHRONIQUES` vs JSON-LD `CHRONIQUES, OPINIONS`), 18 (`DERNIÈRES NEWS` vs JSON-LD `DERNIÈRES NEWS, International`), 15 (`BN TV` vs visible `BN TV, DERNIÈRES NEWS`), and 20 (`CHRONIQUES` vs visible `CHRONIQUES, OPINIONS`). The 15 and 20 failures are based on the visible category links, not JSON-LD.

### Full-file completeness (724 businessnews records)

| field | non-null | % |
|---|---|---|
| id, source, url, title, published_at, author, category, lang, lead, body_text, content_hash, scraped_at, profile_version | 724 | 100.0 |
| tags | 229 | **31.6** |
| also_published_at | 3 | 0.4 |

`tags` and `also_published_at` are sparse by nature. The page may simply have none. They are listed here because they fall below the 95% gate if they are required.

## Paywall check

- Raw file: 1 record with `paywalled=true` (`.../2026/09/16/rtci-lance-sa-premiere-emission-en-langue-chinoise/1418604/`). Its raw `html` is empty.
- Live check (1 of 1): the page shows the banner "Article réservé aux abonnés" **and** a truncated body that ends with "La suite est réservée à nos abonnés", followed by "Déjà abonné ?" and a subscribe call-to-action. This is a genuine paywall.
- This record is **not** in `clean/articles.jsonl`, so the cleaner excluded it correctly.
- Among the 20 sampled records: **none is subscriber-only**. Each live page has full body text and none contains "réservée à nos abonnés".
- Important: the "Article réservé aux abonnés" banner appears on **all 21** live pages checked, including the 20 free articles. The banner string is therefore not a paywall signal. The reliable markers are the truncation plus "La suite est réservée à nos abonnés". A cleaner or classifier must not key on the banner alone.

## Ten worst records

| # | id (first 12) | field | stored value (trimmed) | live value (trimmed) | URL |
|---|---|---|---|---|---|
| 1 | b5690c5affe8 | body_text | `...numéro 71 239 222.` `I.N.` `*Photo d'illustration` `Lire également Eau coupée, délestages à répétition : le ras-le-bol des Tunisiens` | article body ends at "...numéro 71 239 222."; the sign-off, photo caption and "À lire également" block are outside the article | https://businessnews.com.tn/2026/09/03/delestages-186-localites-dans-le-viseur-de-nouvelles-coupures-delectricite-jeudi-3-septembre/1416736/ |
| 2 | e3b732bbdef0 | body_text | `...consulter le rapport I.N. Photo d'illustration` (tail); also `Lire égalementConjuguer héritage, innovation et performance durable…` mid-body | body ends at "...Cliquer ici pour consulter le rapport" | https://businessnews.com.tn/2026/09/02/eau-energie-dechets-formation-la-sfbt-accelere-sa-trajectoire-esg-en-2025/1416560/ |
| 3 | ca504743f0f0 | body_text | tail is `Les contrevérités de Moncef Marzouki à la BBC`, a repeated related-article heading (blockquote link); 5 headings appear twice | article's last sentence is part of the "Moncef Marzouki à la BBC" item; the heading in the tail is a related-links title | https://businessnews.com.tn/2026/09/13/avoirs-spolies-deces-en-prison-pdlles-5-infos-du-week-end/1418297/ |
| 4 | 6d9ff3a40391 | body_text | `...consommation.` then mid-body `Lire aussiDélestages : 194 localités dans le viseur de nouvelles coupures d'électricité lundi 31 août` | the teaser is outside the article text | https://businessnews.com.tn/2026/08/31/delestages-la-steg-annonce-des-coupures-de-20-heures-a-2-heures-dans-plusieurs-regions/1416248/ |
| 5 | 257de25125e7 | body_text | mid-body `Lire égalementZied Dabbar : « La presse tunisienne est en état d'urgen…` (teaser glued to the paragraph) | the teaser is outside the article text | https://businessnews.com.tn/2026/09/11/liberte-de-la-presse-journalistes-et-avocats-veulent-passer-de-la-solidarite-a-une-action-commune/1418013/ |
| 6 | b8203bfd4d28 | body_text | mid-body `Lire aussiKasserine : une enquête ouverte après des tentatives de sabo…` | the teaser is outside the article text | https://businessnews.com.tn/2026/09/13/kasserine-des-actes-de-sabotage-plongent-el-ayoun-dans-les-coupures-deau/1418265/ |
| 7 | 851fa13661c68b03 (record 03) | category | `["CHRONIQUES"]` | JSON-LD articleSection `["CHRONIQUES", "OPINIONS"]` | https://businessnews.com.tn/2026/09/13/y-a-t-il-une-egalite-devant-la-mort/1418241/ |
| 8 | 9db2385070fd | category | `["DERNIÈRES NEWS"]` | JSON-LD articleSection `["DERNIÈRES NEWS", "International"]` | https://businessnews.com.tn/2026/08/17/ben-gvir-veut-tuer-30-a-40-personnes-a-gaza-chaque-nuit/1414478/ |
| 9 | 58f7f780e77f | body_text | mid-body `Lire aussiMandat de dépôt contre Mohamed Yousfi malgré l'interruption …` | the teaser is outside the article text | https://businessnews.com.tn/2026/09/09/mohamed-yousfi-seize-organisations-et-associations-appellent-a-sa-liberation/1417729/ |
| 10 | 00ed8bcdc2f0 (record 20) | body_text | mid-body `Lire aussi Conseil supérieur de l'éducation…` and `Lire aussiMohamed Ali Boughdiri : limogé` | the teasers are outside the article text | https://businessnews.com.tn/2026/08/18/kais-saied-fabrique-du-soupcon-meme-autour-du-conseil-de-leducation/1414638/ |

Also failing, outside the top 10: category on 15 (`BN TV` vs visible `BN TV, DERNIÈRES NEWS`, id `0fe8036af25b...`) and category on 18 (listed as #8).


## Junk patterns (full businessnews file, 724 records)

| pattern (regex) | records | occurrences | what it is |
|---|---|---|---|
| `Lire (?:également\|aussi)` glued to a title (`Lire égalementX`, `Lire aussiX`) | 117 | 267 | related-article teaser merged into body text, often mid-body |
| `\*?\s*Photo d.illustration` | 25 | 25 | photo caption leftover (the regex misses the typo variants `Phtoto d'illustration`, which appear in the file and need their own pattern) |
| `\*Crédit vidéos` | 1 | 1 | video credit leftover |
| `(?m)^\s*\**[A-ZÉ]\.[A-ZÉ]\.?(?:[A-ZÉ]\.?)?\s*\**\s*$` | 41 | 41 | author sign-off initials left as their own line (`I.N.` 34, `S.H` 4, `M.B.Z` 1, `R.B.H` 2) |
| `Crédit photo\s*:` (in `lead`) | 1 | 1 | photo credit in the lead |
| `Business News vous propose son récapitulatif quotidien` | 22 | 22 | recurring boilerplate intro of the daily recap (see Notes; may be editorial) |
| `n'engage pas la rédaction` | 22 | 22 | opinion-piece disclaimer (editorial; decide whether to keep) |

Not junk, false positives: `abonnement(s)` (sports tickets), `newsletter climatique`, `Facebook` (content), `juge d'instruction`, `Cliquer ici pour consulter le rapport` (2 records, content link text). None of these should be stripped.

Not found: HTML tags, HTML entities (`&nbsp;`, `&#039;`), `Subscribe to Our Newsletter`, `Partager`, wp-admin or wp-content strings, embedded-tweet markers.

Repeated paragraphs: **27 records** contain a paragraph twice. The repeats are related-article headings (for example record 08, with 5 headings each appearing twice).

## Duplicates

- Duplicate `id`: **0**.
- Duplicate `content_hash`: **0**.
- Duplicate `url`: **0**.
- Near-duplicate titles (normalized Levenshtein ≤ 0.1, computed over all 724 titles with a difflib prefilter and exact Levenshtein on the candidates): **1 pair**.
  - `Météo – Tunisie : jusqu'à 48 degrés et 23 gouvernorats en vigilance orange` at `.../2026/08/...-vigilance-orange/1415513/` and `.../vigilance-orange-ce-jeudi/1415683/` (distance 0.027). These look like two bulletins on the same topic, not a true duplicate.
- Repeated paragraphs within a body: 27 records (see above).

## Dropped records (raw to clean)

- 10 raw URLs are absent from the clean file (734 raw minus 724 clean). One is the paywalled record. Of the other nine, six have raw html under 70 characters, and four have substantial html (QNB Tunisia results, Sixt franchise, AI Forward video, Artes/Renault campaign, roughly 2 to 5 KB). The cleaner's reason for dropping those four was not checked.

## Notes

- **Author disagreement**: for records 03, 04 and 11 the visible byline differs from the Yoast JSON-LD author (03: visible `Sofiene Ben Hamida`, JSON-LD and stored `Synda Tajine`; 04 and 11: visible `Raouf Ben Hédi`, JSON-LD and stored `Ikhlas Latif`). The stored value matches the JSON-LD author, which is the designated source. Whether the visible byline is correct is a question for the site, not for this audit.
- **Category**: the raw record stores one category string, so the cleaned list can only hold one value. Multi-category pages lose their second category. This is a fact about the data, not a cleaner fix.
- **Timezone**: raw `published_at` is `+00:00` for all 734 raw records. The cleaned values are the same instant rendered as `+01:00`. Verified for 20 of 20 sampled records (visible minute) and for 7 probed records (JSON-LD instant).
- **Paywall banner**: as above, the banner text is shown on every page. Do not use it as the paywall signal.
- **Possible prompt injection**: none found. Page text and record text contain no instruction-like phrasing. The only matches for `instruction` were "juge d'instruction" (a court role) in pages for records 06 and 07.
- **Not checked**: `tags`, `also_published_at`, `scraped_at`, `profile_version`, `lead` content (the lead was found in the live page for all 20 records, but not scored), and canonical for 13 sampled records.
- Requests: 30 of 30 used (23 scrapling calls, 7 probe calls). No comment, login or wp-admin pages were requested. `frontend/vite.config.js` was not opened and no npm, npx, node or vite was run.

## Gate result

**FAIL.** `body_text` (60.0%) and `category` (80.0%) are below the 95% gate in the live sample. `tags` (31.6% non-null) is below the gate if it is required. The duplicate count is 0 for id, content_hash and url, and 1 near-duplicate title pair.

## Fixes applied (2026-10-17, after this audit)

- `scraper/clean.py`: "Lire aussi/également" teasers are dropped even when the title is glued on (`Lire aussiX`). Photo and video captions are dropped, including the typos `Phtoto` and `illustrtaion`, along with `Images :`, `Vidéos :` and `Copyright photo :`. A paragraph that is only initials is dropped anywhere, because some articles have the sign-off twice. Tests are in `scraper/test_clean.py`.
- Result: 9 of 772 businessnews records still had junk before the last pass, and those 9 were cleaned by it.
- Not fixed:
  - **category** keeps only the first value, because the raw record stores one string. Fixing it needs a spider change and a re-crawl. The graph does not use category.
  - **Repeated paragraphs** are kept on purpose. They are the section headings of the "5 infos" recaps and lists of localities, which is real content.
  - **Dropped records**: QNB, Sixt and Artes were merged into `also_published_at` as cross-site duplicates. Two records are video-only, with no text.
