"""ilboursa.com spider: listed companies (profile, owners, leaders, financials, sector)
and the last N days of news. Writes raw JSONL to scraper/data/raw/ilboursa/<date>.jsonl.

    scraper/.venv/bin/python scraper/ilboursa.py [--days 61] [--limit-tickers N]

Ctrl+C pauses; re-run the same command to resume (state in scraper/crawl/ilboursa).
Selectors come from scraper/site_profiles/ilboursa.com*.json.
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

BASE = "https://www.ilboursa.com/marches/"
NEWS_URL = BASE + "actualites_bourse_tunis"
INDICES = {"PX1", "TBIDX"}
TUNIS = ZoneInfo("Africa/Tunis")
ROOT = Path(__file__).parent
ARTICLE_RE = re.compile(r"_(\d{4,6})$")


def num(text: str | None) -> float | None:
    """'2 882 600' -> 2882600.0, '9,78%' -> 9.78, '-' -> None."""
    if not text:
        return None
    cleaned = re.sub(r"[\s %]|MTND", "", text).replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def labelled(response: Response) -> dict[str, str]:
    """<p><b>Label :</b> value</p> paragraphs of the profile column -> {label: value}."""
    out = {}
    for p in response.css("div.soc_col1 p"):
        label = p.css("b::text").get("").strip().rstrip(":").strip()
        if label:
            out[label] = p.get_all_text(separator="\n").split(":", 1)[-1].strip()
    return out


def parse_leaders(text: str) -> list[dict]:
    leaders = []
    for line in text.splitlines():
        role, _, name = line.partition(":")
        if name.strip():
            leaders.append({"role": role.strip(), "name": name.strip()})
    return leaders


def parse_shareholders(raw: str) -> list[dict]:
    """'Groupe Mabrouk*38,75;Public sur la place de Tunis*28,27' -> [{holder, pct}]."""
    out = []
    for item in filter(None, (s.strip() for s in raw.split(";"))):
        holder, _, pct = item.rpartition("*")
        out.append({"holder": holder.strip(), "pct": num(pct)})
    return out


def parse_financials(response: Response) -> dict[str, dict[str, float | None]]:
    table = response.css("table.tabSociete")
    if not table:
        return {}
    years = [y.strip() for y in table[0].css("thead th::text").getall() if y.strip()]
    rows = {}
    for tr in table[0].css("tbody tr"):
        cells = [td.get_all_text().strip() for td in tr.css("td")]
        if cells:
            # label first; growth rows have one fewer value, so align values to the right
            values = cells[1:]
            rows[cells[0]] = dict(zip(years[len(years) - len(values):], map(num, values), strict=False))
    return rows


def parse_list_date(text: str) -> datetime:
    return datetime.strptime(text.strip(), "%d/%m/%y %H:%M").replace(tzinfo=TUNIS)


class IlboursaSpider(Spider):
    name = "ilboursa"
    allowed_domains = {"ilboursa.com"}
    robots_txt_obey = True
    autothrottle_enabled = True
    autothrottle_start_delay = 2.0
    download_delay = 2.0  # floor for autothrottle
    concurrent_requests_per_domain = 1

    def __init__(self, days: int, limit_tickers: int | None, **kwargs):
        self.since = datetime.now(TUNIS) - timedelta(days=days)
        self.limit_tickers = limit_tickers
        self.out = ROOT / "data" / "raw" / "ilboursa" / f"{date.today()}.jsonl"
        self.out.parent.mkdir(parents=True, exist_ok=True)
        super().__init__(**kwargs)

    def configure_sessions(self, manager):
        manager.add("default", FetcherSession(impersonate="chrome"))

    async def start_requests(self):
        yield Request(BASE + "aaz", callback=self.parse)
        yield Request(NEWS_URL, callback=self.parse_news_form)

    async def on_scraped_item(self, item: dict) -> dict:
        item["scraped_at"] = datetime.now(TUNIS).isoformat(timespec="seconds")
        with self.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        return item

    # --- companies -----------------------------------------------------------

    async def parse(self, response: Response):
        hrefs = response.css("a[href*='cotation_']::attr(href)").getall()
        tickers = sorted({h.rsplit("cotation_", 1)[1] for h in hrefs} - INDICES)
        for t in tickers[: self.limit_tickers]:
            meta = {"ticker": t}
            yield Request(f"{BASE}societe/{t}", callback=self.parse_company, meta=meta)
            yield Request(f"{BASE}secteur/{t}", callback=self.parse_sector, meta=meta)
            yield Request(f"{BASE}news_valeur?s={t}", callback=self.parse_company_news, meta=meta | {"page": 1})

    async def parse_company(self, response: Response):
        fields = labelled(response)
        ident = re.search(r"ISIN : (TN[A-Z0-9]{10}) - Ticker : ([A-Z0-9]+)", response.css("div.coth1")[0].get_all_text()) if response.css("div.coth1") else None
        title = response.css("title::text").get("")
        yield {
            "kind": "company",
            "url": response.url,
            "ticker": response.meta["ticker"],
            "isin": ident.group(1) if ident else None,
            "name": title.split(",")[0].strip() or None,
            "description": fields.get("La société"),
            "address": fields.get("Adresse"),
            "phone": fields.get("Téléphone"),
            "shares": num(fields.get("Nombre de titres")),
            "float_pct": num(fields.get("Flottant")),
            "market_cap_mtnd": num(fields.get("Valorisation de la société")),
            "leaders": parse_leaders(fields.get("Dirigeants", "")),
            "shareholders": parse_shareholders(response.css("span#lstActionnaires::text").get("")),
            "financials_ktnd": parse_financials(response),
            "html": response.css("div.soc_col1")[0].html_content if response.css("div.soc_col1") else None,
        }

    async def parse_sector(self, response: Response):
        desc = response.css('meta[name="description"]::attr(content)').get("")
        m = re.search(r"appartient au secteur ([^,]+),", html.unescape(desc))
        yield {"kind": "sector", "url": response.url, "ticker": response.meta["ticker"], "sector": m.group(1).strip() if m else None}

    async def parse_company_news(self, response: Response):
        rows = response.css("span.sp1")
        in_window = 0
        for span in rows:
            link = span.next
            if link is None or link.tag != "a" or parse_list_date(span.text) < self.since:
                continue
            in_window += 1
            url = response.urljoin(link.attrib["href"])
            # the listing itself is ground truth that the article is about this company
            yield {"kind": "company_news", "ticker": response.meta["ticker"], "url": url, "listed_at": parse_list_date(span.text).isoformat()}
            yield Request(url, callback=self.parse_article)
        if rows and in_window == len(rows):  # whole page in window -> older items may follow
            page = response.meta["page"] + 1
            yield Request(f"{BASE}news_valeur?p={page}&s={response.meta['ticker']}", callback=self.parse_company_news, meta=response.meta | {"page": page})

    # --- daily news archive (POST form with anti-forgery token) ---------------

    async def parse_news_form(self, response: Response):
        form = {i.attrib.get("name"): i.attrib.get("value", "") for i in response.css("form input")}
        day = self.since.date()
        while day <= date.today():
            yield Request(NEWS_URL, method="POST", data=form | {"dateActu": day.isoformat()}, callback=self.parse_news_day, meta={"day": day.isoformat()})
            day += timedelta(days=1)

    async def parse_news_day(self, response: Response):
        for href in set(response.css("a::attr(href)").getall()):
            if ARTICLE_RE.search(href):
                yield Request(response.urljoin(href), callback=self.parse_article)

    # --- articles -------------------------------------------------------------

    async def parse_article(self, response: Response):
        published = None
        for block in response.css('script[type="application/ld+json"]'):
            try:
                data = json.loads(html.unescape(block.text))
            except json.JSONDecodeError:
                continue
            for node in data if isinstance(data, list) else [data]:
                published = published or node.get("datePublished")
        body = response.css("article")
        m = ARTICLE_RE.search(response.url)
        yield {
            "kind": "article",
            "url": response.url,
            "source_id": m.group(1) if m else None,
            "title": (response.css("h1::text").get("") or response.css('meta[property="og:title"]::attr(content)').get("")).strip(),
            "published_at": published,
            "html": body[0].html_content if body else None,
        }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=61)
    ap.add_argument("--limit-tickers", type=int, help="sample run: only the first N tickers")
    args = ap.parse_args()
    spider = IlboursaSpider(args.days, args.limit_tickers, crawldir=str(ROOT / "crawl" / "ilboursa"))
    result = spider.start()
    print(f"items={result.stats.items_scraped} requests={result.stats.requests_count} "
          f"robots_disallowed={result.stats.robots_disallowed_count} completed={result.completed} -> {spider.out}")
