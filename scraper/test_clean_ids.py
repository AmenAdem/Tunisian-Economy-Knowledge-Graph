"""Offline checks for company_news -> article id linking and snapshot history. Run: scraper/.venv/bin/python scraper/test_clean_ids.py"""

from collections import Counter

from clean import canonical_url, ilboursa_num, link_company_news, sha1, snapshot_key

BASE = "https://www.ilboursa.com/marches/"


def art(url, source="ilboursa", also=()):
    url = canonical_url(url)
    return {"id": sha1(url), "source": source, "url": url, "also_published_at": list(also)}


def news(url, ticker="AB"):
    return {"kind": "company_news", "ticker": ticker, "url": url, "listed_at": "2026-10-01T09:00:00+01:00", "scraped_at": "2026-10-17T10:00:00+01:00"}


def link(rows, articles):
    stats = Counter()
    link_company_news(rows, articles, stats)
    return stats


# --- numeric id ---
assert ilboursa_num(BASE + "x-y_63967") == "63967"
assert ilboursa_num(BASE + "x\xa0-y_63967") == "63967"  # raw link with a non-breaking space
assert ilboursa_num("https://businessnews.com.tn/2026/09/16/x/1418693/") is None  # other sites have their own ids
assert ilboursa_num(BASE + "no-number") is None

# --- exact url ---
a = art(BASE + "amen-bank_63967")
r = news(BASE + "amen-bank_63967")
stats = link([r], [a])
assert (r["article_id"], r["url"], r["in_corpus"]) == (a["id"], a["url"], True) and stats["company_news_linked"] == 1

# --- the raw link differs from the canonical one (nbsp, oe, ordinal): the numeric id still joins ---
for raw_slug, clean_slug in [("but\xa0-kane_64217", "but%C2%A0-kane_64217"), ("cœur_5", "c%C5%93ur_5"), ("12ᵉ-edition_7", "12%E1%B5%89-edition_7")]:
    a = art(BASE + clean_slug)
    r = news(BASE + raw_slug)
    link([r], [a])
    assert r["article_id"] == a["id"] and r["url"] == a["url"] and r["in_corpus"], raw_slug

# --- a copy merged into another article by dedup still resolves, to the kept article ---
kept = art("https://businessnews.com.tn/2026/09/16/tunisair/1418693/", "businessnews", also=[BASE + "tunisair_64316"])
r = news(BASE + "tunisair_64316", "TAIR")
link([r], [kept])
assert r["article_id"] == kept["id"] and r["url"] == kept["url"] and r["in_corpus"]

# --- not in the corpus: the id is the hash of the canonical url, flagged so it can be reported ---
r = news(BASE + "gone\xa0-article_999")
stats = link([r], [art(BASE + "other_1")])
assert r["url"] == canonical_url(BASE + "gone\xa0-article_999") and r["article_id"] == sha1(r["url"])
assert r["in_corpus"] is False and stats["company_news_no_clean_article"] == 1

# --- other kinds are untouched ---
c = {"kind": "company", "ticker": "AB", "url": BASE + "societe/AB", "scraped_at": "2026-10-17T10:00:00+01:00"}
link([c], [])
assert "article_id" not in c

# --- snapshots: same page, two days = two records; same day = one ---
d1, d1b, d2 = (dict(c, scraped_at=s) for s in ("2026-10-17T10:00:00+01:00", "2026-10-17T18:00:00+01:00", "2026-12-16T10:00:00+01:00"))
assert snapshot_key(d1) == snapshot_key(d1b) and snapshot_key(d1) != snapshot_key(d2)
assert snapshot_key(d1) != snapshot_key(dict(d1, ticker="BIAT")) and snapshot_key(d1) != snapshot_key(dict(d1, kind="sector"))
print("ok clean ids")
