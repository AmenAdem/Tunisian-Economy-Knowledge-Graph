"""Tiny precision/recall check for scripts/evaluate.py."""

from backend.ingestion.ilboursa_loader import article_id
from scripts.evaluate import prf, score

URL = "https://www.ilboursa.com/marches/biat_1"
FRAGMENT = {
    "article_id": article_id(URL), "url": URL,
    "nodes": [{"id": "ticker:BIAT", "name": "Banque Internationale Arabe de Tunisie"},
              {"id": "person:neji-ghandri", "name": "Neji Ghandri"}],
    "edges": [{"source": "person:neji-ghandri", "rel": "HOLDS_ROLE_AT", "target": "ticker:BIAT"}],
    "queue": [{"kind": "entity", "name": "Groupe Ghandri"},
              {"kind": "relation", "source": "BIAT", "source_id": "ticker:BIAT", "rel": "PART_OF_GROUP",
               "target": "Groupe Ghandri", "target_id": None}],
}
GOLD = [
    {"url": URL, "labelled": True,
     "entities": [{"name": "BIAT"}, {"name": "Néji Ghandri"}, {"name": "BCT"}],
     "relations": [{"source": "Néji Ghandri", "rel": "HOLDS_ROLE_AT", "target": "BIAT"},
                   {"source": "BIAT", "rel": "REPORTS", "target": "PNB"}]},
    {"url": "https://other/2", "labelled": True, "entities": [{"name": "X"}], "relations": []},  # not in run
    {"url": URL, "labelled": False, "entities": [{"name": "Y"}], "relations": []},
]


def test_precision_recall():
    c = score(GOLD, [FRAGMENT])
    assert c["entities"]["articles"] == 1
    assert prf(c["entities"])[:2] == (2 / 3, 2 / 3)  # BIAT via ticker id, Ghandri via accent folding; BCT missed
    assert (c["relations"]["tp"], c["relations"]["gold"], c["relations"]["pred"]) == (1, 2, 2)
    assert prf(c["HOLDS_ROLE_AT"]) == (1.0, 1.0, 1.0)
    assert prf(c["REPORTS"]) == (0.0, 0.0, 0.0) and c["PART_OF_GROUP"]["pred"] == 1
