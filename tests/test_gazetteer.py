"""Offline tests for the gazetteer pass and the articles -> v2 graph loader (no Neo4j, no LLM)."""

from backend.extraction.gazetteer import find_mentions, load
from backend.ingestion.articles_loader import build
from backend.ontology_v2 import Rel

COMPANIES = [{"kind": "company", "ticker": "PGH", "name": "POULINA GROUP HOLDING"},
             {"kind": "company", "ticker": "BIAT", "name": "BIAT"},
             {"kind": "company", "ticker": "STAR", "name": "STAR"}]
ENTITIES, AMBIGUOUS = load(COMPANIES)


def ids(text):
    return [(eid, matched) for eid, matched, _ in find_mentions(text, ENTITIES, AMBIGUOUS)]


def test_longest_match_wins():
    assert ids("Le groupe Poulina Group Holding a publié ses comptes.") == [("ticker:PGH", "Poulina Group Holding")]


def test_acronym_is_case_sensitive():
    assert ids("La BIAT annonce ses résultats.") == [("ticker:BIAT", "BIAT")]
    assert ids("la biat annonce ses résultats.") == []


def test_ambiguous_acronym_guard():
    assert ids("La STAR Assurances publie un bénéfice net en hausse.") == [("ticker:STAR", "STAR Assurances")]
    assert ids("Le titre STAR gagne 3% en Bourse.") == [("ticker:STAR", "STAR")]  # finance cue in the sentence
    assert ids("Star Wars sort au cinéma. Un STAR du football arrive.") == []  # lowercase, then uppercase with no cue


def test_accent_insensitive_multiword():
    assert ids("Selon la banque centrale de tunisie, l'inflation recule.") == [("institution:bct", "banque centrale de tunisie")]
    assert ids("Le Ministere de l'Economie et de la Planification a annoncé...")[0][0] == "institution:ministere-de-l-economie-et-de-la-planification"


def test_build_about_from_title():
    article = {"id": "abc", "source": "ilboursa", "url": "https://x/1", "published_at": "2026-10-01T09:00:00+01:00",
               "title": "La BIAT augmente son bénéfice", "lead": "", "body_text": "La BIAT et la BCT. Poulina recule."}
    nodes, edges = build([article], COMPANIES)
    mentions = {e.target: e for e in edges if e.rel == Rel.MENTIONS}
    assert set(mentions) == {"ticker:BIAT", "institution:bct", "ticker:PGH"}
    assert mentions["ticker:BIAT"].props["count"] == 2 and mentions["ticker:BIAT"].sources == ["https://x/1"]
    assert [e.target for e in edges if e.rel == Rel.ABOUT] == ["ticker:BIAT"]
    assert "article:abc" in nodes and "institution:bct" in nodes and "ticker:BIAT" not in nodes
