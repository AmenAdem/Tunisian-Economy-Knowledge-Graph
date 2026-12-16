"""webmanagercenter.com spider: last N days of the Economie section.
Writes raw JSONL to scraper/data/raw/webmanagercenter/<date>.jsonl.

    scraper/.venv/bin/python scraper/webmanagercenter.py [--days 61]

Ctrl+C pauses; re-run the same command to resume (state in scraper/crawl/webmanagercenter).
Selectors come from scraper/site_profiles/webmanagercenter.com.json.
The Economie listing (~15 articles/page, ~1 page/day) is used instead of the sitemaps: the
directinfo sitemaps only list directinfo (general news) posts, and the www sitemaps are
unfiltered, so the listing needs far fewer requests for economy content.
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

ECO_URL = "https://www.webmanagercenter.com/economie-cat/"
TUNIS = ZoneInfo("Africa/Tunis")
ROOT = Path(__file__).parent
ARTICLE_RE = re.compile(r"^https://(www|directinfo)\.webmanagercenter\.com/[0-9]{4}/[0-9]{2}/[0-9]{2}/([0-9]+/)?[a-z0-9-]+/$")
ID_RE = re.compile(r"/\d{4}/\d{2}/\d{2}/(\d+)/")


def jsonld_article(blocks: list[str]) -> dict:
    """JSON-LD script texts -> {title, published_at, author, category, tags} from the Article node."""
    nodes = []
    for text in blocks:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        for d in data if isinstance(data, list) else [data]:
            nodes += d.get("@graph", [d])
    by_id = {n.get("@id"): n for n in nodes if n.get("@id")}
    art = next((n for n in nodes if n.get("@type") in ("Article", "NewsArticle")), {})
    author = art.get("author") or {}
    author = author[0] if isinstance(author, list) and author else author
    if isinstance(author, dict):
        author = by_id.get(author.get("@id"), {}).get("name") or author.get("name")
    section = art.get("articleSection") or []
    tags = art.get("keywords") or []
    return {
        "title": html.unescape(art["headline"]) if art.get("headline") else None,
        "published_at": art.get("datePublished"),
        "author": author or None,
        # articleSection is sometimes {"0": ..., "1": ...} instead of a list
        "category": list(section.values()) if isinstance(section, dict) else [section] if isinstance(section, str) else section,
        "tags": [t.strip() for t in tags.split(",") if t.strip()] if isinstance(tags, str) else tags,
    }


class WebmanagercenterSpider(Spider):
    name = "webmanagercenter"
    allowed_domains = {"webmanagercenter.com"}
    robots_txt_obey = True
    autothrottle_enabled = True
    autothrottle_start_delay = 2.0
    download_delay = 2.0  # floor for autothrottle
    concurrent_requests_per_domain = 1

    def __init__(self, days: int, **kwargs):
        self.since = datetime.now(TUNIS) - timedelta(days=days)
        self.out = ROOT / "data" / "raw" / "webmanagercenter" / f"{date.today()}.jsonl"
        self.out.parent.mkdir(parents=True, exist_ok=True)
        # re-running after a failed listing page (it ends the page chain) only fetches what is missing
        self.seen = {json.loads(line)["url"] for line in self.out.open(encoding="utf-8")} if self.out.exists() else set()
        super().__init__(**kwargs)

    def configure_sessions(self, manager):
        manager.add("default", FetcherSession(impersonate="chrome"))

    async def start_requests(self):
        yield Request(ECO_URL, callback=self.parse, meta={"page": 1})

    async def on_scraped_item(self, item: dict) -> dict:
        item["scraped_at"] = datetime.now(TUNIS).isoformat(timespec="seconds")
        with self.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        return item

    async def on_error(self, request: Request, error: Exception) -> None:
        if request.meta.get("page"):  # pages are chained, so a lost one ends the crawl
            self.logger.error(f"LISTING FAILED, crawl stops before the window ends; re-run to resume: {request.url} - {error}")
        else:
            self.logger.error(f"ARTICLE FAILED: {request.url} - {error}")

    async def parse(self, response: Response):
        # main column only; sidebars repeat links from other sections/dates
        modules = response.css("div.td-ss-main-content h3.entry-title a")
        # listing time is local time labelled +00:00; a 1h error is fine for the window cut
        dates = [datetime.fromisoformat(d) for d in response.css("div.td-ss-main-content time::attr(datetime)").getall()]
        for a in modules:
            if ARTICLE_RE.match(a.attrib.get("href", "")) and a.attrib["href"] not in self.seen:
                yield Request(a.attrib["href"], callback=self.parse_article)
        if dates and min(dates) >= self.since:
            page = response.meta["page"] + 1
            yield Request(f"{ECO_URL}page/{page}/", callback=self.parse, meta={"page": page})

    async def parse_article(self, response: Response):
        ld = jsonld_article([b.text for b in response.css('script[type="application/ld+json"]')])
        if ld["published_at"] and datetime.fromisoformat(ld["published_at"]) < self.since:
            return
        url = response.css('link[rel="canonical"]::attr(href)').get() or response.url
        m = ID_RE.search(url)
        body = response.css("div.td-post-content")
        yield {
            "kind": "article",
            "url": url,
            "source_id": m.group(1) if m else None,
            "title": ld["title"] or response.css('meta[property="og:title"]::attr(content)').get(),
            "published_at": ld["published_at"],
            "author": ld["author"],
            "category": ld["category"],
            "tags": ld["tags"],
            "lang": response.css("html::attr(lang)").get(),
            "html": body[0].html_content if body else None,
            "paywalled": False,
        }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=61)
    args = ap.parse_args()
    spider = WebmanagercenterSpider(args.days, crawldir=str(ROOT / "crawl" / "webmanagercenter"))
    result = spider.start()
    print(f"items={result.stats.items_scraped} requests={result.stats.requests_count} "
          f"failed={result.stats.failed_requests_count} robots_disallowed={result.stats.robots_disallowed_count} "
          f"completed={result.completed} -> {spider.out}")
