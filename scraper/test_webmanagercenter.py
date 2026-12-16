"""Offline checks for the webmanagercenter parsers. Run: scraper/.venv/bin/python scraper/test_webmanagercenter.py"""

import json

from webmanagercenter import ARTICLE_RE, ID_RE, jsonld_article

graph = {"@context": "https://schema.org", "@graph": [
    {"@type": "Article", "headline": "L&#8217;Etat paie", "datePublished": "2026-10-12T21:04:54+00:00",
     "author": {"name": "walid", "@id": "#p1"}, "keywords": ["bvmt", "tunisie"],
     "articleSection": {"0": "Bourse", "2": "TopNews"}},
    {"@type": "Person", "@id": "#p1", "name": "Raja Bessais"},
]}
ld = jsonld_article(["not json", json.dumps(graph), json.dumps({"@type": "WebSite", "name": "WMC"})])
assert ld == {"title": "L’Etat paie", "published_at": "2026-10-12T21:04:54+00:00", "author": "Raja Bessais",
              "category": ["Bourse", "TopNews"], "tags": ["bvmt", "tunisie"]}, ld

flat = jsonld_article([json.dumps({"@type": "NewsArticle", "headline": "X", "author": {"name": "A"},
                                   "keywords": "a, b", "articleSection": "Economie"})])
assert (flat["author"], flat["tags"], flat["category"]) == ("A", ["a", "b"], ["Economie"])
assert jsonld_article([])["title"] is None

assert ARTICLE_RE.match("https://www.webmanagercenter.com/2026/10/12/574555/la-bourse-de-tunis/")
assert ARTICLE_RE.match("https://directinfo.webmanagercenter.com/2026/10/16/tourisme-en-tunisie/")
assert not ARTICLE_RE.match("https://www.webmanagercenter.com/economie-cat/page/2/")
assert ID_RE.search("https://www.webmanagercenter.com/2026/10/12/574555/x/").group(1) == "574555"
assert not ID_RE.search("https://directinfo.webmanagercenter.com/2026/10/16/x/")
print("ok")
