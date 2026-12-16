"""Print only the values a CSS selector matches on a page.

Used by the site-scout / scrape-auditor agents to test head-level selectors
(meta, og:*, link[rel=canonical], JSON-LD) that `scrapling extract --ai-targeted`
strips. Only matched values are printed, truncated, so raw page text never
reaches the caller.

    probe.py URL --css 'meta[property="article:published_time"]' --attr content
    probe.py URL --css 'h1::text'
    probe.py URL --jsonld headline,datePublished,author
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from scrapling.fetchers import Fetcher

ALLOWED_HOSTS = ("ilboursa.com", "webmanagercenter.com", "businessnews.com.tn")
ROBOTS_CACHE = Path(os.environ.get("TMPDIR", "/tmp")) / "probe-robots"
ROBOTS_TTL = 24 * 3600


def host_allowed(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def robots_allows(url: str) -> bool:
    parts = urlsplit(url)
    cache = ROBOTS_CACHE / f"{parts.netloc}.txt"
    if not cache.exists() or time.time() - cache.stat().st_mtime > ROBOTS_TTL:
        ROBOTS_CACHE.mkdir(parents=True, exist_ok=True)
        page = Fetcher.get(f"{parts.scheme}://{parts.netloc}/robots.txt")
        cache.write_text(page.body.decode("utf-8", "replace") if page.status == 200 else "")
    rp = RobotFileParser()
    rp.parse(cache.read_text().splitlines())
    return rp.can_fetch("*", url)


def clip(value, limit: int) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit] + "…"


def jsonld_values(page, keys: list[str]) -> dict[str, list]:
    found: dict[str, list] = {k: [] for k in keys}

    def walk(node):
        if isinstance(node, dict):
            for k in keys:
                if k in node:
                    found[k].append(node[k])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for block in page.css('script[type="application/ld+json"]'):
        try:
            walk(json.loads(block.text))
        except (json.JSONDecodeError, TypeError):
            print("jsonld: unparseable block", file=sys.stderr)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("url")
    ap.add_argument("--css", help="CSS selector; supports ::text and ::attr(name)")
    ap.add_argument("--attr", help="attribute to read from each matched element")
    ap.add_argument("--jsonld", help="comma-separated JSON-LD keys to print")
    ap.add_argument("--limit", type=int, default=5, help="max matches to print")
    ap.add_argument("--max-chars", type=int, default=200)
    args = ap.parse_args()

    if not (args.css or args.jsonld):
        ap.error("give --css and/or --jsonld")
    parts = urlsplit(args.url)
    if parts.scheme not in ("http", "https") or not host_allowed(parts.hostname or ""):
        print(f"refused: host not in allowlist {ALLOWED_HOSTS}", file=sys.stderr)
        return 2
    if not robots_allows(args.url):
        print("refused: disallowed by robots.txt", file=sys.stderr)
        return 3

    page = Fetcher.get(args.url, impersonate="chrome")
    print(f"status: {page.status}")
    if page.status != 200:
        return 1

    if args.css:
        matches = page.css(args.css)
        print(f"css matches: {len(matches)}")
        for el in list(matches)[: args.limit]:
            value = el.attrib.get(args.attr) if args.attr and hasattr(el, "attrib") else (
                el.text if hasattr(el, "text") else el
            )
            print(f"- {clip(value, args.max_chars)}")

    if args.jsonld:
        for key, values in jsonld_values(page, args.jsonld.split(",")).items():
            print(f"jsonld {key}: {len(values)} found")
            for v in values[: args.limit]:
                print(f"- {clip(json.dumps(v, ensure_ascii=False), args.max_chars)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
