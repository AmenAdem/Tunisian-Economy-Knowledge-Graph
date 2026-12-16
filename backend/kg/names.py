"""Name helpers for the ledger: role normalization and the person variant key."""

import re
import unicodedata

from backend.ontology_v2 import norm

# most specific first: the first match wins
ROLE_PATTERNS = [
    (re.compile(r"\bpresidente? directeur general\b|\bpdg\b"), "CHAIR_CEO"),
    (re.compile(r"\bpresidente? du directoire\b"), "MANAGEMENT_BOARD_CHAIR"),
    (re.compile(r"\bmembres? du directoire\b"), "MANAGEMENT_BOARD_MEMBER"),
    (re.compile(r"\bdirecteurs? (?:general|generaux) adjoints?\b|\bdga\b"), "DEPUTY_CEO"),
    (re.compile(r"\bdirecteurs? (?:general|generaux)\b"), "CEO"),
    (re.compile(r"\bpresidente?\b"), "CHAIR"),
]
INTERIM = re.compile(r"\binterim\b")


def role_type(role: str) -> tuple[str, bool]:
    """Raw ilboursa role -> (role_type, interim). Unknown roles are OTHER."""
    n = norm(role)
    kind = next((k for pat, k in ROLE_PATTERNS if pat.search(n)), "OTHER")
    return kind, bool(INTERIM.search(n))


MOHAMED = {"mohamed", "mohammed", "mohamad", "mouhamed", "med"}
HONORIFIC_TOKENS = {"mr", "mme", "mlle", "dr", "monsieur", "madame"}
BEN = {"ben", "bin", "b"}
PARTICLES = BEN | {"el", "al"}


def person_key(name: str) -> str:
    """Variant key to PROPOSE duplicates (never to merge): spelling variants of Mohamed, ben/bin, Abd El X.
    Deliberately does not map mhamed/m'hamed (a different name)."""
    text = unicodedata.normalize("NFKD", re.sub(r"(?<=\w)['’`](?=\w)", "", name)).encode("ascii", "ignore").decode().lower()  # M'hamed -> mhamed
    toks = re.sub(r"[^a-z0-9]+", " ", text).split()  # not norm(): it would drop a leading "M." before we can read it
    toks = [t for t in toks if t not in HONORIFIC_TOKENS]
    out: list[str] = []
    for i, t in enumerate(toks):
        if t == "m":  # "M. Trabelsi" is Mohamed Trabelsi; "M. Ali Ben Salah" is Monsieur, dropped
            rest = toks[i + 1:]
            if len(rest) == 1 or (rest and rest[0] in PARTICLES):
                out.append("mohamed")
        else:
            out.append("mohamed" if t in MOHAMED else "ben" if t in BEN else t)
    joined: list[str] = []
    i = 0
    while i < len(out):
        t, nxt = out[i], out[i + 1:i + 3]
        if t == "abd" and len(nxt) == 2 and nxt[0] in {"el", "al"}:  # "abd el aziz" -> "abdelaziz"
            joined.append("abdel" + nxt[1])
            i += 3
        elif t in {"abdel", "abdul"} and nxt:  # "abdel aziz", "abdul aziz" -> "abdelaziz"
            joined.append("abdel" + nxt[0])
            i += 2
        else:
            joined.append(t)
            i += 1
    return " ".join(joined)
