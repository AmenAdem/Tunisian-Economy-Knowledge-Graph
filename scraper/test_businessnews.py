"""Offline checks for the businessnews parsers. Run: scraper/.venv/bin/python scraper/test_businessnews.py"""

from datetime import date

from scrapling.parser import Selector

from businessnews import article_date, is_paywalled, jsonld_article, sitemap_entries

INDEX = """<?xml version="1.0"?><sitemapindex><sitemap>
\t<loc>https://businessnews.com.tn/post-sitemap132.xml</loc>
\t<lastmod>2026-10-17T08:56:11+00:00</lastmod>
</sitemap><sitemap><loc>https://businessnews.com.tn/page-sitemap.xml</loc></sitemap></sitemapindex>"""
assert sitemap_entries(INDEX) == [
    ("https://businessnews.com.tn/post-sitemap132.xml", "2026-10-17T08:56:11+00:00"),
    ("https://businessnews.com.tn/page-sitemap.xml", None),
]
URLSET = "<urlset><url><loc>https://businessnews.com.tn/a/?x=1&amp;y=2</loc><image:image><image:loc>i.jpg</image:loc></image:image></url></urlset>"
assert sitemap_entries(URLSET) == [("https://businessnews.com.tn/a/?x=1&y=2", None)]

assert article_date("https://businessnews.com.tn/2026/09/22/syndicat-des-banques/1419570/") == date(2026, 9, 22)
assert article_date("https://businessnews.com.tn/2021/03/08/article-1177063/1177063/") == date(2021, 3, 8)
assert article_date("https://businessnews.com.tn/tag/banque/") is None
assert article_date("https://businessnews.com.tn/2026/09/22/x/1419570/#respond") is None

LD = '<script type="application/ld+json">{"@graph":[{"@type":"WebPage","name":"w"},{"@type":"Article","headline":"H"}]}</script>'
assert jsonld_article(Selector(f"<html><head>{LD}</head><body></body></html>"))["headline"] == "H"
assert jsonld_article(Selector("<html><body></body></html>")) == {}

# the badge sits in every page's template, outside .entry-content: not a paywall signal
BADGE = '<p>Article réservé aux abonnés</p><div class="entry-content"><p>Texte</p></div>'
assert not is_paywalled(Selector(f'<html><body class="pmpro-body-has-access">{BADGE}</body></html>'))
assert is_paywalled(Selector(f'<html><body class="single pmpro-body-level-required">{BADGE}</body></html>'))
assert is_paywalled(Selector('<html><body><div class="entry-content"><div class="pmpro_content_message">x</div></div></body></html>'))
print("ok")
