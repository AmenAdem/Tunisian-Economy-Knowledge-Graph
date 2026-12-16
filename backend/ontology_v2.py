"""
Ontology v2 (docs/plan-data-rebuild.md, Phase 4).

Every node carries the base label `Entity` plus its type labels, and is keyed by a
stable `id` (e.g. `ticker:BIAT`, `person:neji-ghandri`), never by its display name.
Every edge must cite at least one source URL.

Replaces backend/ontology.py once extraction is ported to it (Phase 5).
"""

import re
import unicodedata
from enum import Enum

from pydantic import BaseModel, Field


class Label(str, Enum):
    COMPANY = "Company"
    BANK = "Bank"  # with Company
    INSURER = "Insurer"  # with Company
    LEASING = "Leasing"  # with Company
    GROUP = "Group"
    INSTITUTION = "Institution"  # BCT, CMF, INS, ministries, the State
    PERSON = "Person"
    SECTOR = "Sector"
    INDICATOR = "Indicator"  # revenue, net income, inflation, TMM...
    EVENT = "Event"  # results, dividend, capital increase, appointment...
    ARTICLE = "Article"


class Rel(str, Enum):
    MENTIONS = "MENTIONS"  # Article -> Entity
    ABOUT = "ABOUT"  # Article -> main subject
    HOLDS_ROLE_AT = "HOLDS_ROLE_AT"  # Person -> Company {role}
    PART_OF_GROUP = "PART_OF_GROUP"  # Company -> Group
    OWNS_SHARES = "OWNS_SHARES"  # Holder -> Company {pct}
    IN_SECTOR = "IN_SECTOR"  # Company -> Sector
    REPORTS = "REPORTS"  # Company/Institution -> Indicator {period, value, unit}
    INVOLVES = "INVOLVES"  # Event -> Entity


class Node(BaseModel):
    id: str
    labels: list[Label]
    name: str
    props: dict = Field(default_factory=dict)


class Edge(BaseModel):
    source: str
    rel: Rel
    target: str
    key: str = ""  # extra MERGE key when one pair can have several edges (REPORTS per period)
    props: dict = Field(default_factory=dict)
    sources: list[str] = Field(min_length=1)  # no source, no edge


HONORIFICS = re.compile(r"^(mr|mme|mlle|m|dr|monsieur|madame)\.?\s+", re.I)


def norm(name: str) -> str:
    """Accent/case/punctuation-folded form used for matching, not for display."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    return HONORIFICS.sub("", text)


def slug(name: str) -> str:
    return norm(name).replace(" ", "-")
