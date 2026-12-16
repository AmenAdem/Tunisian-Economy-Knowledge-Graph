"""businessnews.com.tn spider: articles published in the last N days, discovered via the
Yoast post sitemaps. Writes raw JSONL to scraper/data/raw/businessnews/<date>.jsonl.

    scraper/.venv/bin/python scraper/businessnews.py [--days 61]

Ctrl+C pauses; re-run the same command to resume (state in scraper/crawl/businessnews).
Selectors come from scraper/site_profiles/businessnews.com.tn.json.
"""

import argparse
import html
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from scrapling.fetchers import FetcherSession
from scrapling.spiders import Request, Response, Spider

INDEX_URL = "https://businessnews.com.tn/sitemap_index.xml"
TUNIS = ZoneInfo("Africa/Tunis")
ROOT = Path(__file__).parent
ARTICLE_RE = re.compile(r"^https://businessnews\.com\.tn/(20[0-9]{2}/[0-9]{2}/[0-9]{2})/[^/]+/([0-9]+)/$")
# pmpro marks restricted posts on <body>; the "Article réservé aux abonnés" badge is in every page's template
PAYWALL_BODY_CLASSES = {"pmpro-body-level-required", "pmpro-body-no-access"}


def sitemap_entries(xml: str) -> list[tuple[str, str | None]]:
    """<sitemap>/<url> blocks -> [(loc, lastmod or None)]."""
    out = []
    for block in re.findall(r"<(?:sitemap|url)>(.*?)</(?:sitemap|url)>", xml, re.S):
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S)
        mod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S)
        if loc:
            out.append((html.unescape(loc.group(1)), mod.group(1) if mod else None))
    return out


def article_date(url: str) -> date | None:
    m = ARTICLE_RE.match(url)
    return datetime.strptime(m.group(1), "%Y/%m/%d").date() if m else None


def is_paywalled(response: Response) -> bool:
    body = response.css("body")
    classes = set(body[0].attrib.get("class", "").split()) if body else set()
    content = response.css(".entry-content")
    return bool(classes & PAYWALL_BODY_CLASSES or response.css(".entry-content .pmpro_content_message")
                or (content and "Article réservé aux abonnés" in content[0].get_all_text()))


def jsonld_article(response: Response) -> dict:
    """First schema.org Article node of the Yoast JSON-LD (@graph) or {}."""
    for block in response.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(block.text)
        except json.JSONDecodeError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes:
            types = node.get("@type")
            if "Article" in (types if isinstance(types, list) else [types]):
                return node
    return {}


class BusinessNewsSpider(Spider):
    name = "businessnews"
    allowed_domains = {"businessnews.com.tn"}
    robots_txt_obey = True
    autothrottle_enabled = True
    autothrottle_start_delay = 2.0
    download_delay = 2.0  # floor for autothrottle
    concurrent_requests_per_domain = 1

    def __init__(self, days: int, **kwargs):
        self.since = datetime.now(TUNIS) - timedelta(days=days)
        self.out = ROOT / "data" / "raw" / "businessnews" / f"{date.today()}.jsonl"
        self.out.parent.mkdir(parents=True, exist_ok=True)
        super().__init__(**kwargs)

    def configure_sessions(self, manager):
        manager.add("default", FetcherSession(impersonate="chrome"))

    async def start_requests(self):
        yield Request(INDEX_URL, callback=self.parse)

    async def on_scraped_item(self, item: dict) -> dict:
        item["scraped_at"] = datetime.now(TUNIS).isoformat(timespec="seconds")
        with self.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        return item

    async def parse(self, response: Response):
        # a child's lastmod is its newest entry's modification time, which is >= that entry's publish time
        for loc, lastmod in sitemap_entries(response.body.decode("utf-8", "replace")):
            if "/post-sitemap" in loc and lastmod and datetime.fromisoformat(lastmod) >= self.since:
                yield Request(loc, callback=self.parse_sitemap)

    async def parse_sitemap(self, response: Response):
        for loc, _ in sitemap_entries(response.body.decode("utf-8", "replace")):
            day = article_date(loc)
            if day and day >= self.since.date():
                yield Request(loc, callback=self.parse_article)

    async def parse_article(self, response: Response):
        node = jsonld_article(response)
        url = response.css('link[rel="canonical"]::attr(href)').get() or response.url
        m = ARTICLE_RE.match(url) or ARTICLE_RE.match(response.url)
        author = node.get("author")
        section = node.get("articleSection")
        # detected on the page we already have; the body is never stored for subscriber-only articles
        paywalled = is_paywalled(response)
        body = response.css(".entry-content")
        yield {
            "kind": "article",
            "url": url,
            "source_id": m.group(2) if m else None,
            "title": node.get("headline") or response.css('meta[property="og:title"]::attr(content)').get(),
            "published_at": node.get("datePublished"),
            "author": (author[0] if isinstance(author, list) and author else author or {}).get("name") or None,
            "category": section[0] if isinstance(section, list) and section else section or None,
            "tags": list(dict.fromkeys(t.strip() for t in response.css(".term-wrap a[href*='/tag/'] span::text").getall() if t.strip())),
            "lang": node.get("inLanguage"),
            "html": None if paywalled else (body[0].html_content if body else None),
            "paywalled": paywalled,
        }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=61)
    args = ap.parse_args()
    spider = BusinessNewsSpider(args.days, crawldir=str(ROOT / "crawl" / "businessnews"))
    result = spider.start()
    print(f"items={result.stats.items_scraped} requests={result.stats.requests_count} "
          f"failed={result.stats.failed_requests_count} robots_disallowed={result.stats.robots_disallowed_count} "
          f"completed={result.completed} -> {spider.out}")
