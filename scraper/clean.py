"""Phase 3 cleaner: raw spider JSONL -> scraper/data/clean/articles.jsonl (all sources merged)
plus scraper/data/clean/ilboursa_companies.jsonl (ilboursa non-article records, passed through).

    scraper/.venv/bin/python scraper/clean.py

Junk patterns come from scraper/site_profiles/<domain>.json "body_junk". They are applied to every
source: each one only fires on text that is junk wherever it appears.

Text normalization (norm): HTML entities are unescaped (twice), text is NFC, whitespace is collapsed, typographic
apostrophes and quotes become ASCII (' and "), and zero-width characters and soft hyphens are removed. French
guillemets are kept. This is deliberate: the gazetteer, dedup keys and title matching must see one spelling of
"L'Etat", whatever the site typed. Compare cleaned text with apostrophes folded (see scraper/README.md).

Empty `category` and `tags` are stored as null, never []. An inline "Par <name>" byline paragraph (first three or
last paragraph) is dropped from the body and fills `author` when the page gave none.
"""

import difflib
import hashlib
import html
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "clean"
TUNIS = ZoneInfo("Africa/Tunis")
PROFILES = {"ilboursa": "ilboursa.com", "businessnews": "businessnews.com.tn", "webmanagercenter": "webmanagercenter.com"}

# --- text ---------------------------------------------------------------------

CHARS = str.maketrans({"’": "'", "‘": "'", "‛": "'", "ʼ": "'", "“": '"', "”": '"', "„": '"',
                       "\u200b": None, "\u200c": None, "\u200d": None, "\ufeff": None, "\xad": None})


def norm(s) -> str:
    """Unescape (twice-escaped entities too), NFC, unify apostrophes/quotes, collapse whitespace."""
    s = html.unescape(html.unescape(str(s or "")))
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s).translate(CHARS)).strip()


def as_list(v) -> list[str]:
    """Tags/categories arrive as list, comma string or a dict with numeric keys (webmanagercenter)."""
    if isinstance(v, dict):
        v = list(v.values())
    elif isinstance(v, str):
        v = v.split(",")
    return [t for t in (norm(x) for x in (v or [])) if t]


def detect_lang(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    arabic = sum("؀" <= c <= "ۿ" or "ݐ" <= c <= "ݿ" for c in letters)
    return "ar" if letters and arabic / len(letters) > 0.3 else "fr"


# --- html -> paragraphs ---------------------------------------------------------

BLOCK = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "blockquote", "section",
         "article", "header", "footer", "table", "tr", "pre", "hr", "dd", "dt", "figure"}
SKIP_TAGS = {"script", "style", "iframe", "noscript", "svg", "form", "button", "figcaption"}
SKIP_CLASS = re.compile(r"\b(essb_links|essb_mailform|twitter-tweet)\b")  # webmanagercenter profile


class _Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paras, self.buf, self.skip, self.depth = [], [], None, 0

    def flush(self):
        if (text := norm("".join(self.buf))):
            self.paras.append(text)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if self.skip:
            self.depth += tag == self.skip
            return
        if tag in SKIP_TAGS or SKIP_CLASS.search(dict(attrs).get("class") or ""):
            if tag not in ("br", "hr", "img"):
                self.skip, self.depth = tag, 1
            return
        if tag in BLOCK:
            self.flush()
        elif tag in ("td", "th"):
            self.buf.append(" ")

    def handle_endtag(self, tag):
        if self.skip:
            self.depth -= tag == self.skip
            if self.depth <= 0:
                self.skip = None
        elif tag in BLOCK:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def paragraphs(markup: str) -> list[str]:
    p = _Paragraphs()
    p.feed(markup)
    p.close()
    p.flush()
    return p.paras


# --- junk (site_profiles/*.json body_junk) --------------------------------------

LIRE = re.compile(r"^(?:▐\s*)?(?:Lire (?:aussi(?:\s+aussi)?|également)|[ÀA] lire\s*(?::|$))", re.I)  # businessnews glues the teaser title: "Lire aussiX"
PUBLIE = re.compile(r"^Publié le (\d{2}/\d{2}/\d{2} \d{2}:\d{2})$")  # ilboursa
BYLINE = re.compile(r"^(?!Lire\b)(?:Communiqué|[A-ZÀ-Ý][A-Za-zÀ-ÿ' -]{2,40})$")  # ilboursa, line before 'Publié le'
STOP = re.compile(r"^(?:ACTUALITES RELATIVES|WE ARE SOCIAL|Contenus Sponsorisés|Subscribe to Our Newsletter)\b", re.I)
DROP = re.compile(
    r"^(?:TUNINDEX\s+[\d ,.]+\s*-?[\d,.]+%"
    r"|Article réservé aux abonnés|Écouter cet article\b.*"
    r"|(?:Photo|Crédit|Credit)\s*:.*|©.*|\**\s*Ph\w*to d.illustr\w*.*|\**\s*Crédits? (?:photos?|vidéos?)\b.*|(?:Images?|Vidéos?|Copyright photo)\s*:.*"  # needs ':' so body text 'Crédit bancaire ...' survives
    r"|La suite de l'article sur\s*:.*"
    r"|\[?Télécharger\b.*|\[Retour au Kiosque\].*|Accès : kiosque WMC.*|https://www\.webmanagercenter\.com/kiosque/\S*)$"  # WMC kiosque block
)
# Standalone "Par Hakim CHERIF" byline paragraph: "Par", an optional title, then 1-4 capitalised words (lowercase
# particles allowed between them), optionally ", job title". Ordinary sentences ("Par ailleurs, ...", "Par rapport
# à ...", "Par décision du ...") fail on the lowercase word or on the length.
_CAP = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ'-]*"
PAR = re.compile(rf"^\**\s*Par\s+((?:(?:Dr|Pr|Me)\.?\s+)?{_CAP}(?:\s+(?:(?:de|du|el|al|ben|bin|ibn|d')\s*)?{_CAP}){{0,3}})"
                 rf"\s*(?:,\s[^\n]{{1,60}})?\**$")
NOT_NAMES = {"Ailleurs", "Rapport", "Conséquent", "Exemple", "Contre", "Contraste", "Ici", "Là", "Le", "La", "Les", "Un", "Une"}


def par_byline(p: str) -> str | None:
    """The author name when paragraph p is only a 'Par <name>' byline, else None."""
    m = PAR.match(p)
    return m.group(1) if m and m.group(1).split()[0] not in NOT_NAMES else None
INITIALS = re.compile(r"^[A-ZÉ](?:\.[A-ZÉ]){0,3}\.?$")  # businessnews sign-off: M.B.Z, N.J., I.N.


def strip_junk(paras: list[str]) -> tuple[list[str], str | None, str | None]:
    """Return (body paragraphs, byline, 'Publié le' date) with the profile junk removed."""
    out, byline, published, skip_next, open_quote = [], None, None, False, False
    for p in paras:
        if skip_next:  # the related-headline link line after a bare 'Lire aussi :'
            skip_next = False
            continue
        if STOP.match(p):
            break
        if m := LIRE.match(p):
            skip_next = not p[m.end():].strip(" :")
            continue
        if m := PUBLIE.match(p):
            published = m.group(1)
            if out and BYLINE.match(out[-1]):
                byline = out.pop()
            continue
        if DROP.match(p) or INITIALS.match(p):  # a paragraph of bare initials is a sign-off, sometimes doubled
            continue
        if len(out) < 3 and (name := par_byline(p)):  # bylines sit after at most a lead or two (see audits)
            byline = byline or name
            continue
        if p == "«":  # stray quote glyph on its own line: join with neighbours
            open_quote = True
            continue
        if p == "»":
            if out:
                out[-1] += " »"
            continue
        out.append("« " + p if open_quote else p)
        open_quote = False
    if out and (name := par_byline(out[-1])):  # byline closing the article (webmanagercenter columns)
        byline = byline or name
        out.pop()
    return out, byline, published


# --- dates / urls -----------------------------------------------------------------

MONTHS = {"janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
          "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12}
FR_DATE = re.compile(r"(\d{1,2})(?:er)?\s+([a-zéû]+)\s+(\d{4})(?:\D{1,5}(\d{1,2})\s*[h:]\s*(\d{2}))?", re.I)


def to_tunis(raw, source: str) -> str | None:
    """ISO-8601 in Africa/Tunis. ilboursa offsets are bogus: keep its wall clock as Tunis time."""
    s = norm(raw)
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
        dt = dt.replace(tzinfo=TUNIS) if source == "ilboursa" or dt.tzinfo is None else dt.astimezone(TUNIS)
    except ValueError:
        m = FR_DATE.search(s)
        if m and m.group(2).lower() in MONTHS:
            d, mon, y, h, mi = m.groups()
            dt = datetime(int(y), MONTHS[mon.lower()], int(d), int(h or 0), int(mi or 0), tzinfo=TUNIS)
        else:
            for fmt in ("%d/%m/%y %H:%M", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
                try:
                    dt = datetime.strptime(s, fmt).replace(tzinfo=TUNIS)
                    break
                except ValueError:
                    pass
            else:
                return None
    return dt.isoformat(timespec="seconds")


def canonical_url(url: str) -> str:
    parts = urlsplit(norm(url))
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() != "fbclid"]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), ""))


def sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def ts(r: dict, field: str = "scraped_at") -> float:
    try:
        return datetime.fromisoformat(r.get(field) or "").timestamp()
    except ValueError:
        return 0.0


# --- records ----------------------------------------------------------------------


def profile_version(source: str):
    try:
        return json.loads((ROOT / "site_profiles" / f"{PROFILES[source]}.json").read_text()).get("profile_version")
    except (KeyError, OSError, ValueError):
        return None


def clean_article(r: dict, source: str, version=None) -> dict | None:
    """One raw article -> clean record, or None when there is no body left."""
    body, byline, published_line = strip_junk(paragraphs(r.get("html") or ""))
    if not body:
        return None
    body_text = "\n\n".join(body)
    url = canonical_url(r.get("url") or "")
    lang = (norm(r.get("lang")).lower().split("-")[0]) or detect_lang(body_text)
    return {
        "id": sha1(url),
        "source": source,
        "url": url,
        "title": norm(r.get("title")),
        "published_at": to_tunis(r.get("published_at"), source) or to_tunis(published_line, source),
        "author": norm(r.get("author")) or byline,
        "category": as_list(r.get("category")) or None,  # null, not [], when the page has none
        "tags": as_list(r.get("tags")) or None,
        "lang": lang,
        "lead": body[0],
        "body_text": body_text,
        "content_hash": sha1(re.sub(r"\s+", " ", body_text.lower()).strip()),
        "scraped_at": r.get("scraped_at"),
        "profile_version": version,
        "also_published_at": [],
    }


def title_key(title: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", title.lower()) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", t).split())


def merge(kept: dict, dup: dict):
    kept["also_published_at"] += [u for u in [dup["url"], *dup["also_published_at"]]
                                  if u != kept["url"] and u not in kept["also_published_at"]]


def dedup(articles: list[dict], stats: Counter) -> list[dict]:
    by_id = {}
    for a in articles:
        if a["id"] in by_id:
            stats["deduped_id"] += 1
            if ts(a) < ts(by_id[a["id"]]):
                continue
        by_id[a["id"]] = a
    # earliest publication first, so the kept copy is always the earliest
    ordered = sorted(by_id.values(), key=lambda a: (a["published_at"] is None, ts(a, "published_at")))

    by_hash, kept = {}, []
    for a in ordered:
        if a["content_hash"] in by_hash:
            stats["deduped_hash"] += 1
            merge(by_hash[a["content_hash"]], a)
        else:
            by_hash[a["content_hash"]] = a
            kept.append(a)

    out, window = [], []  # window: kept records published in the last 2 days
    for a in kept:
        if a["published_at"] is None:
            out.append(a)
            continue
        now, key = ts(a, "published_at"), title_key(a["title"])
        window = [w for w in window if now - ts(w, "published_at") <= timedelta(days=2).total_seconds()]
        match = next((w for w in window if w["source"] != a["source"] and key and (
            key == title_key(w["title"]) or difflib.SequenceMatcher(None, key, title_key(w["title"])).ratio() >= 0.92)), None)
        if match:
            stats["deduped_title"] += 1
            merge(match, a)
        else:
            window.append(a)
            out.append(a)
    return out


def write_jsonl(path: Path, rows):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, path)  # never leave a half-written output


ILBOURSA_ID = re.compile(r"^https?://(?:www\.)?ilboursa\.com/.*_(\d+)$")  # the numeric suffix is ilboursa's stable article id


def ilboursa_num(url: str) -> str | None:
    m = ILBOURSA_ID.match(canonical_url(url))
    return m.group(1) if m else None


def snapshot_key(r: dict) -> tuple:
    """One record per (kind, ticker, url, snapshot day): later days are history, not duplicates."""
    return (r.get("kind"), r.get("ticker"), r.get("url"), (r.get("scraped_at") or "")[:10])


def link_company_news(records: list[dict], articles: list[dict], stats: Counter) -> None:
    """Point each company_news record at the clean article it lists. The only place article ids are decided.

    Match order: ilboursa numeric id (survives the raw url's nbsp/oe/ordinal quirks), then the canonical url
    (also matches copies merged into another article by dedup), else the hash of the canonical url
    (the article is not in the corpus: the id is still the one it would get if it were).
    """
    by_num, by_url = {}, {}
    for a in articles:
        for u in (a["url"], *a["also_published_at"]):
            by_url.setdefault(u, a)
            if (n := ilboursa_num(u)):
                by_num.setdefault(n, a)
    for r in records:
        if r.get("kind") != "company_news":
            continue
        url = canonical_url(r.get("url") or "")
        a = by_num.get(ilboursa_num(url) or "") or by_url.get(url)
        r["article_id"], r["url"], r["in_corpus"] = (a["id"], a["url"], True) if a else (sha1(url), url, False)
        stats["company_news_linked" if a else "company_news_no_clean_article"] += 1


def main():
    stats, articles, companies = Counter(), [], {}
    versions = {s: profile_version(s) for s in PROFILES}
    for path in sorted(RAW.glob("*/*.jsonl")):
        source = path.parent.name
        for line in path.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                stats["bad_lines"] += line.strip() != ""  # the file may still be growing
                continue
            if not isinstance(r, dict):
                stats["bad_lines"] += 1
            elif r.get("kind") != "article":
                if source != "ilboursa":
                    stats["ignored_non_article"] += 1
                    continue
                stats["companies_read"] += 1
                key = snapshot_key(r)
                if key not in companies or ts(r) >= ts(companies[key]):
                    companies[key] = r
            else:
                stats["read"] += 1
                stats[f"read:{source}"] += 1
                if r.get("paywalled"):
                    stats["skipped_paywalled"] += 1
                elif (a := clean_article(r, source, versions.get(source))) is None:
                    stats["skipped_empty"] += 1
                else:
                    articles.append(a)

    kept = dedup(articles, stats)
    stats["kept"] = len(kept)
    stats.update(f"kept:{a['source']}" for a in kept)
    stats["no_published_at"] = sum(a["published_at"] is None for a in kept)
    stats["companies_kept"] = len(companies)
    link_company_news(list(companies.values()), kept, stats)

    OUT.mkdir(parents=True, exist_ok=True)
    write_jsonl(OUT / "articles.jsonl", kept)
    write_jsonl(OUT / "ilboursa_companies.jsonl", companies.values())
    for k in ("read", "kept", "skipped_paywalled", "skipped_empty", "deduped_id", "deduped_hash", "deduped_title",
              "no_published_at", "bad_lines", "ignored_non_article", "companies_read", "companies_kept",
              "company_news_linked", "company_news_no_clean_article"):
        print(f"{k}={stats[k]}")
    for k in sorted(k for k in stats if ":" in k):
        print(f"{k}={stats[k]}")


if __name__ == "__main__":
    main()
