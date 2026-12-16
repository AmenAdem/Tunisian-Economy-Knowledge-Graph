"""Offline tests for the per-article LLM extraction pass (fake client, no network)."""

import json

from backend.extraction.article_extractor import extract, run, to_graph
from tests.test_llm import FakeLLM

SENTENCE = "Neji Ghandri a été nommé président du conseil d'administration de la BIAT."
ARTICLE = {"id": "x", "url": "https://www.ilboursa.com/marches/biat_1", "title": "BIAT : nouveau président",
           "lead": "", "body_text": f"La banque a tenu son conseil hier. {SENTENCE} Il succède à son père."}
CANDIDATES = [{"id": "ticker:BIAT", "name": "BIAT"}, {"id": "person:neji-ghandri", "name": "Neji Ghandri"}]


def reply(relations, entities=None):
    return json.dumps({"entities": entities or [
        {"name": "Neji Ghandri", "type": "Person", "candidate_id": "person:neji-ghandri"},
        {"name": "BIAT", "type": "Company", "candidate_id": "ticker:BIAT"}], "relations": relations})


def rel(source="Neji Ghandri", target="BIAT", evidence=SENTENCE, rel="HOLDS_ROLE_AT"):
    return {"source": source, "rel": rel, "target": target, "props": {"role": "Président"}, "evidence": evidence}


def graph(*replies):
    return to_graph(ARTICLE, extract(ARTICLE, CANDIDATES, FakeLLM(*replies)), CANDIDATES)


def test_valid_result_maps_to_candidate_ids():
    nodes, edges, queue, dropped = graph(reply([rel()]))
    assert {n.id for n in nodes} == {"ticker:BIAT", "person:neji-ghandri"}
    (e,) = edges
    assert (e.source, e.rel.value, e.target, e.key) == ("person:neji-ghandri", "HOLDS_ROLE_AT", "ticker:BIAT", "Président")
    assert e.sources == [ARTICLE["url"]] and e.props["evidence"] == [SENTENCE]
    assert queue == [] and dropped == 0


def test_evidence_not_in_text_is_dropped():
    _, edges, _, dropped = graph(reply([rel(evidence="Neji Ghandri dirige désormais la plus grande banque du pays.")]))
    assert edges == [] and dropped == 1


def test_unknown_entity_goes_to_review_queue_not_node():
    entities = [{"name": "Neji Ghandri", "type": "Person", "candidate_id": "person:neji-ghandri"},
                {"name": "Groupe Ghandri", "type": "Group", "candidate_id": "group:invented"}]  # id not a candidate
    nodes, edges, queue, _ = graph(reply([rel(target="Groupe Ghandri", rel="PART_OF_GROUP")], entities))
    assert {n.id for n in nodes} == {"person:neji-ghandri"}
    assert edges == []
    assert [(q["kind"], q["name"] if q["kind"] == "entity" else q["target"]) for q in queue] == [
        ("entity", "Groupe Ghandri"), ("relation", "Groupe Ghandri")]


def test_invalid_rel_retries_then_article_is_skipped_and_run_continues():
    bad = reply([rel(rel="CEO_OF")])
    llm = FakeLLM(bad, bad, reply([rel()]))
    fragments, queue, stats = run([ARTICLE, ARTICLE], llm, lambda a: CANDIDATES)
    assert len(llm.prompts) == 3  # one retry on the first article, then the second article
    assert stats["failed"] == 1 and stats["articles"] == 1 and stats["edges"] == 1
    assert len(fragments) == 1


def test_prompt_carries_candidates_and_truncated_body():
    llm = FakeLLM(reply([]))
    extract({**ARTICLE, "body_text": "x" * 10000}, CANDIDATES, llm)
    assert "ticker:BIAT" in llm.prompts[0] and "x" * 6001 not in llm.prompts[0]


def test_fragments_record_model_and_prompt_version():
    from backend.extraction.article_extractor import PROMPT_VERSION

    llm = FakeLLM(reply([rel()]))
    llm.model = "claude-test"
    fragments, _, _ = run([ARTICLE], llm, lambda a: CANDIDATES)
    assert (fragments[0]["model"], fragments[0]["prompt_version"]) == ("claude-test", PROMPT_VERSION)
    fragments, _, _ = run([ARTICLE], FakeLLM(reply([rel()])), lambda a: CANDIDATES)  # a client without a model attribute
    assert fragments[0]["model"] == "unknown"
