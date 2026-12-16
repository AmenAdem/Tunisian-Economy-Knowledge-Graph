"""
Gazetteer pass (docs/plan-data-rebuild.md, Phase 5 step 1): find known companies and
institutions in article text by alias matching. No LLM.

    entities, ambiguous = load(companies)          # companies = ilboursa `kind=company` records
    find_mentions(text, entities, ambiguous)       # -> [(entity_id, matched_text, sentence)]
"""

import json
import re
import unicodedata
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path

GAZETTEER = Path(__file__).resolve().parents[1] / "registry" / "gazetteer.json"
SENT_END = re.compile(r"(?<=[.!?])\s+|\n+")
CUE = re.compile(r"\b(bourse|titre|titres|action|actions|actionnaires?|banque|bancaire|assurances?|leasing|societe|"
                 r"dividende|benefice|resultat|chiffre d affaires|mdt|dinars|seance|cotee?|tunindex|capital)\b")


def load(companies: list[dict], path: Path = GAZETTEER) -> tuple[dict[str, list[str]], set[str]]:
    """entity_id -> aliases (first alias = display name for institutions), and the ambiguous aliases."""
    g = json.loads(path.read_text(encoding="utf-8"))
    entities = {f"ticker:{t}": list(a) for t, a in g["companies"].items()}
    for c in companies:
        if c.get("name"):
            entities.setdefault(f"ticker:{c['ticker']}", []).append(c["name"])
    entities.update(g["institutions"])
    return entities, set(g["ambiguous"])


@lru_cache(maxsize=None)
def _fold_char(ch: str) -> str:
    f = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode().lower()[:1]
    return f if f.isalnum() else " "


def fold(text: str) -> str:
    # same folding as ontology_v2.norm, but one char per char so match offsets map back to the original text
    return "".join(map(_fold_char, text))


@lru_cache(maxsize=4096)
def _pattern(alias: str) -> tuple[re.Pattern, bool]:
    if alias.isupper() and " " not in alias:  # acronym / ticker: exact case
        return re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)"), True
    return re.compile(r"(?<![a-z0-9])" + " +".join(map(re.escape, fold(alias).split())) + r"(?![a-z0-9])"), False


def find_mentions(text: str, entities: dict[str, list[str]], ambiguous: set[str]) -> list[tuple[str, str, str]]:
    folded = fold(text)
    found = []  # (start, end, entity_id, alias)
    for eid, aliases in entities.items():
        for alias in set(aliases):
            pat, exact = _pattern(alias)
            found += [(m.start(), m.end(), eid, alias) for m in pat.finditer(text if exact else folded)]
    taken: list[tuple[int, int, str, str]] = []
    for s, e, eid, alias in sorted(found, key=lambda f: (f[0] - f[1], f[0])):  # longest first, no overlaps
        if all(e <= ts or s >= te for ts, te, _, _ in taken):
            taken.append((s, e, eid, alias))
    bounds = [0] + [m.end() for m in SENT_END.finditer(text)] + [len(text) + 1]

    def sentence(i: int) -> str:
        k = bisect_right(bounds, i) - 1
        return text[bounds[k]:bounds[k + 1]].strip()

    # Guard: an ambiguous acronym (STAR, SAH, TPR...) only counts if the article also names the same
    # entity by a non-ambiguous alias, or its sentence has a finance cue (bourse, titre, banque, assurance...).
    strong = {eid for _, _, eid, alias in taken if alias not in ambiguous}
    out = []
    for s, e, eid, alias in sorted(taken):
        sent = sentence(s)
        if alias in ambiguous and eid not in strong and not CUE.search(fold(sent)):
            continue
        out.append((eid, text[s:e], sent))
    return out
