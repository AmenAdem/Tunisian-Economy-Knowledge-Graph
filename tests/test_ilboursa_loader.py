"""Offline tests for the ilboursa -> v2 graph loader (no Neo4j)."""

import pytest
from pydantic import ValidationError

from backend.ingestion.ilboursa_loader import build, checks
from backend.ontology_v2 import Edge, Rel


def company(ticker, name, leaders=(), shareholders=(), financials=None):
    return {"kind": "company", "url": f"https://www.ilboursa.com/marches/societe/{ticker}", "ticker": ticker, "isin": None,
            "name": name, "description": None, "address": None, "phone": None, "shares": None, "float_pct": None,
            "market_cap_mtnd": None, "leaders": list(leaders), "shareholders": list(shareholders),
            "financials_ktnd": financials or {}, "scraped_at": "2026-10-17T10:00:00+01:00"}


RECORDS = [
    company("NAKL", "ENNAKL AUTOMOBILES", leaders=[{"role": "Directeur Général", "name": "Mr Ibrahim Debache"}]),
    company("AB", "AMEN BANK",
            leaders=[{"role": "Président", "name": "Mr Rached Fourati"}],
            shareholders=[{"holder": "Public sur la place de Tunis", "pct": 42.92},
                          {"holder": "STE Ennakl Automobile", "pct": 7.93},
                          {"holder": "Groupe Mabrouk", "pct": 20.0},
                          {"holder": "Mr. Ibrahim Debache", "pct": 1.0}],
            financials={"Chiffre d'affaires": {"2024": 562660.0, "2025": 651605.0}, "Croissance CA": {"2025": 15.81}}),
    {"kind": "sector", "ticker": "AB", "sector": "BANQUES", "scraped_at": "2026-10-17T10:00:00+01:00"},
    {"kind": "company_news", "ticker": "AB", "url": "https://www.ilboursa.com/marches/x_1", "listed_at": "2026-10-01T09:00:00+01:00", "scraped_at": "x"},
]


def test_build():
    nodes, edges = build(RECORDS)
    owners = {(e.source, e.props["pct"]) for e in edges if e.rel == Rel.OWNS_SHARES}
    assert ("ticker:NAKL", 7.93) in owners  # listed holder resolved to its ticker despite "STE" and singular/plural
    assert ("group:mabrouk", 20.0) in owners
    assert ("person:ibrahim-debache", 1.0) in owners  # shareholder recognised as a known leader
    assert not any(n.name.startswith("Public") for n in nodes.values())  # free float is not an entity
    assert [lbl.value for lbl in nodes["ticker:AB"].labels] == ["Company", "Bank"]
    reports = [e for e in edges if e.rel == Rel.REPORTS]
    assert {e.key for e in reports} == {"2024", "2025"} and all(e.target == "indicator:revenue" for e in reports)
    assert any(e.rel == Rel.ABOUT and e.target == "ticker:AB" for e in edges)
    assert checks(nodes, edges)["orphans"] == []


def test_edge_requires_source():
    with pytest.raises(ValidationError):
        Edge(source="a", rel=Rel.ABOUT, target="b", sources=[])


def test_holder_variants_and_types():
    recs = [
        company("STB", "STB BANK"),
        company("X", "X SA", shareholders=[
            {"holder": "Groupe Feu Abdellatif Fekih", "pct": 10.0}, {"holder": "Groupe Abdellatif El Fekih", "pct": 5.0},
            {"holder": "ASSURANCE COMAR", "pct": 3.0}, {"holder": "COMAR", "pct": 2.0},
            {"holder": "STB", "pct": 1.0}, {"holder": "AIR FRANCE", "pct": 1.0}, {"holder": "GROUPAMA", "pct": 1.0},
            {"holder": "Alya Hamila", "pct": 1.0}, {"holder": "Eya Hamila", "pct": 1.0}]),
    ]
    nodes, edges = build(recs)
    owners = [e.source for e in edges if e.rel == Rel.OWNS_SHARES]
    assert owners.count("group:abdellatif-fekih") == 2 and owners.count("company:comar") == 2
    assert "ticker:STB" in owners  # ticker given as holder name
    assert nodes["company:air-france"].labels[0].value == "Company" and nodes["company:groupama"].labels[0].value == "Company"
    assert {"person:alya-hamila", "person:eya-hamila"} <= set(owners)  # similar names stay distinct


def test_ticker_holder_only_when_name_matches_and_duplicate_rows_kept():
    recs = [company("SAM", "MEUBLES INTERIEURS"),
            company("ELBEN", "ELBENE", shareholders=[{"holder": "SAM", "pct": 12.99}, {"holder": "SAM", "pct": 12.52}])]
    nodes, edges = build(recs)
    rows = [(e.source, e.key, e.props["pct"]) for e in edges if e.rel == Rel.OWNS_SHARES]
    assert rows == [("company:sam", "", 12.99), ("company:sam", "2", 12.52)]  # not ticker:SAM, both rows kept
