"""Offline tests for the ilboursa -> v2 graph loader (no Neo4j)."""

import json
from collections import Counter

import pytest
from pydantic import ValidationError

from backend.ingestion.ilboursa_loader import build, checks, latest_companies
from backend.ontology_v2 import Edge, Label, Rel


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
    {"kind": "company_news", "ticker": "AB", "url": "https://www.ilboursa.com/marches/x_1", "article_id": "abc", "in_corpus": True, "listed_at": "2026-10-01T09:00:00+01:00", "scraped_at": "x"},
]


def test_build():
    nodes, edges = build(RECORDS)
    owners = {(e.source, e.props["pct"]) for e in edges if e.rel == Rel.OWNS_SHARES}
    assert ("ticker:NAKL", 7.93) in owners  # listed holder resolved to its ticker despite "STE" and singular/plural
    assert ("group:mabrouk", 20.0) in owners
    assert ("person:ibrahim-debache", 1.0) in owners  # shareholder recognised as a known leader
    assert not any(n.name.startswith("Public") for n in nodes.values())  # free float is not an entity
    assert [lbl.value for lbl in nodes["ticker:AB"].labels] == ["Company", "Bank"]
    assert not any(e.rel == Rel.REPORTS for e in edges) and not any(n.startswith("indicator:") for n in nodes)
    fin = {e.key: e.target for e in edges if e.rel == Rel.HAS_FINANCIALS}
    assert fin == {"2024": "financials:AB:2024", "2025": "financials:AB:2025"}  # growth rows are not stored
    assert nodes["financials:AB:2025"].props == {"period": "2025", "revenue_ktnd": 651605.0, "as_of": "2026-10-17"}
    assert nodes["financials:AB:2025"].labels == [Label.FINANCIAL_PERIOD]
    assert any(e.rel == Rel.ABOUT and e.source == "article:abc" and e.target == "ticker:AB" for e in edges)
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
    assert rows == [("company:sam", "2026-10-17", 12.99), ("company:sam", "2026-10-17#2", 12.52)]  # not ticker:SAM, both rows kept


def snapshot(day, pct, role, revenue):
    c = company("AB", "AMEN BANK", leaders=[{"role": role, "name": "Mr Rached Fourati"}],
                shareholders=[{"holder": "Groupe Mabrouk", "pct": pct}], financials={"Chiffre d'affaires": {"2025": revenue}})
    c["scraped_at"] = f"2026-{day}T10:00:00+01:00"
    c["description"] = f"as of {day}"
    return c


def test_snapshots_keep_history_and_nodes_use_the_latest():
    nodes, edges = build([snapshot("12-16", 25.0, "Directeur Général", 700.0), snapshot("10-17", 20.0, "Président", 650.0)])  # newest first on purpose
    owns = sorted((e.key, e.props["pct"]) for e in edges if e.rel == Rel.OWNS_SHARES)
    assert owns == [("2026-10-17", 20.0), ("2026-12-16", 25.0)]  # both survive, nothing to overwrite
    roles = sorted((e.key, e.props["role"]) for e in edges if e.rel == Rel.HOLDS_ROLE_AT)
    assert roles == [("Directeur Général@2026-12-16", "Directeur Général"), ("Président@2026-10-17", "Président")]
    assert nodes["ticker:AB"].props["description"] == "as of 12-16" and nodes["ticker:AB"].props["as_of"] == "2026-12-16"
    assert nodes["financials:AB:2025"].props["revenue_ktnd"] == 700.0  # latest snapshot wins
    assert len([e for e in edges if e.rel == Rel.HAS_FINANCIALS]) == 1


def test_one_snapshot_one_edge_per_row():
    _, edges = build([snapshot("10-17", 20.0, "Président", 650.0)])
    assert Counter(e.rel for e in edges)[Rel.OWNS_SHARES] == 1 and Counter(e.rel for e in edges)[Rel.HOLDS_ROLE_AT] == 1


def test_about_uses_article_id_from_clean_and_never_hashes_urls():
    news = {"kind": "company_news", "ticker": "AB", "scraped_at": "x", "listed_at": "2026-10-01T09:00:00+01:00",
            "url": "https://www.ilboursa.com/marches/canon_7", "article_id": "deadbeef", "in_corpus": True}
    clean = [{"id": "deadbeef", "source": "ilboursa", "title": "Titre", "published_at": "2026-10-01T09:05:00+02:00"}]
    nodes, edges = build([company("AB", "AMEN BANK"), news, dict(news, scraped_at="y")], clean)  # listed in two snapshots
    assert [e.source for e in edges if e.rel == Rel.ABOUT] == ["article:deadbeef"]
    assert nodes["article:deadbeef"].name == "Titre" and nodes["article:deadbeef"].props["published_at"] == "2026-10-01T09:05:00+02:00"
    nodes, _ = build([company("AB", "AMEN BANK"), news])  # no corpus: falls back to the listing
    assert nodes["article:deadbeef"].name == news["url"]
    with pytest.raises(ValueError):
        build([company("AB", "AMEN BANK"), {k: v for k, v in news.items() if k != "article_id"}])


def test_latest_companies_keeps_one_snapshot_per_ticker(tmp_path):
    rows = [{"kind": "company", "ticker": "AB", "name": "OLD NAME", "scraped_at": "2026-10-17T10:00:00+01:00"},
            {"kind": "company", "ticker": "AB", "name": "NEW NAME", "scraped_at": "2026-12-16T10:00:00+01:00"},
            {"kind": "company_news", "ticker": "AB", "url": "https://x/1", "scraped_at": "2026-12-16T10:00:00+01:00"}]
    path = tmp_path / "companies.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert [c["name"] for c in latest_companies(path)] == ["NEW NAME"]  # one alias source per ticker, the newest


def test_funds_are_typed_fund_and_flagged_before_the_corporate_heuristic():
    recs = [company("X", "X SA", shareholders=[{"holder": "SICAV Rendement", "pct": 3.0}, {"holder": "FCPR Tuninvest Fonds", "pct": 2.0},
                                                {"holder": "Fonds Commun Axis", "pct": 1.0}, {"holder": "Axis Capital", "pct": 1.0}])]
    nodes, _ = build(recs)
    assert nodes["fund:sicav-rendement"].labels == [Label.FUND] and nodes["fund:sicav-rendement"].props == {"needs_review": True}
    assert {"fund:fcpr-tuninvest-fonds", "fund:fonds-commun-axis", "company:axis-capital"} <= set(nodes)


def test_edges_carry_evidence_role_type_and_interim():
    recs = [company("X", "X SA", leaders=[{"role": "Directeur Général ( Par Intérim )", "name": "Mr Ali Ben Salah"}],
                    shareholders=[{"holder": "Groupe Mabrouk", "pct": 20.0}], financials={"Résultat net": {"2025": 5.0}})]
    recs.append({"kind": "sector", "ticker": "X", "sector": "BANQUES", "scraped_at": "2026-10-17T10:00:00+01:00"})
    _, edges = build(recs)
    by_rel = {e.rel: e for e in edges}
    role = by_rel[Rel.HOLDS_ROLE_AT].props
    assert (role["role_type"], role["interim"]) == ("CEO", True)
    assert role["evidence"] == "Dirigeants: Directeur Général ( Par Intérim ) : Mr Ali Ben Salah"
    assert by_rel[Rel.OWNS_SHARES].props["evidence"] == "Principaux actionnaires: Groupe Mabrouk*20.0"
    assert by_rel[Rel.HAS_FINANCIALS].props["evidence"] == "Chiffres clés 2025" and by_rel[Rel.IN_SECTOR].props["evidence"] == "Secteur: BANQUES"
