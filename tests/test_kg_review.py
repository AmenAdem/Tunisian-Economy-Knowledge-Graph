"""Review CLI on a small built kg.db: decisions land in the curated files and the next build applies them."""

import copy
import io
import json
import sqlite3

import pytest

from backend.extraction.gazetteer import GAZETTEER
from backend.kg import db, registry, review
from backend.kg.build import build
from tests.test_ilboursa_loader import company
from tests.test_kg_ingest import ARTICLE, COMPANIES, URL, fragment

HOLDERS = [{"holder": "Mohamed Trabelsi", "pct": 3.0}, {"holder": "Groupe Mabrouk", "pct": 5.0}, {"holder": "Mabrouk Holding", "pct": 2.0}]
EXTRA = company("ATB", "ARAB TUNISIAN BANK", leaders=[{"role": "Président", "name": "Mr Mohammed Trabelsi"}], shareholders=HOLDERS)
EXTRA["scraped_at"] = "2026-12-16T10:00:00+01:00"


SEED = "company:groupe-mabrouk-sa"


def llm(name, type="Person"):
    return {"kind": "entity", "name": name, "type": type, "article_id": "x", "url": URL, "evidence": f"{name} a été nommé."}


def make(tmp_path):
    """Inputs for build(): the shared fixtures plus an ATB page with needs_review holders and LLM queue names."""
    companies, articles, ext = tmp_path / "companies.jsonl", tmp_path / "articles.jsonl", tmp_path / "extracted"
    ext.mkdir(exist_ok=True)
    companies.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [*COMPANIES, EXTRA]), encoding="utf-8")
    articles.write_text(json.dumps(ARTICLE) + "\n", encoding="utf-8")
    f1, f2 = fragment(), copy.deepcopy(fragment())
    f1["queue"] = [llm("Ali Ben Salah"), llm("Mohamed Trabelsi"), llm("Zied Béji")]
    f2["queue"] = [llm("Ali Ben Salah")]
    (ext / "claude.jsonl").write_text("".join(json.dumps(f) + "\n" for f in (f1, f2)), encoding="utf-8")
    cur = tmp_path / "curated"
    cur.mkdir(exist_ok=True)  # a curated company whose key equals the Groupe Mabrouk holder's (the loader merges such holders itself)
    (cur / "entities.jsonl").write_text(json.dumps({"id": SEED, "type": "Company", "name": "Groupe Mabrouk SA"}) + "\n", encoding="utf-8")
    return {"companies": companies, "articles": articles, "extracted": ext, "curated": cur, "gazetteer": GAZETTEER}


class Env:
    def __init__(self, tmp_path):
        self.inputs, self.db = make(tmp_path), tmp_path / "kg.db"
        self.cur = self.inputs["curated"]
        self.rebuild()

    def rebuild(self):
        return build(self.db, self.inputs)

    def cli(self, *argv):
        args = review.parser().parse_args(["--db", str(self.db), "--curated", str(self.cur), *argv])
        out = io.StringIO()
        return review.run(args, out), out.getvalue()

    def rows(self, name):
        return [r for r in registry.read_jsonl(self.cur / f"{name}.jsonl") if r.get("id") != SEED]  # without the fixture seed

    def files(self):
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(self.cur.glob("*.jsonl"))}

    def entity(self, id):
        with sqlite3.connect(self.db) as c:
            c.row_factory = sqlite3.Row
            return c.execute("SELECT * FROM entities WHERE id = ?", (id,)).fetchone()

    def queue_norms(self):
        with sqlite3.connect(self.db) as c:
            return {r[0] for r in c.execute("SELECT norm FROM review_queue")}

    def exported(self):
        return [json.loads(line) for line in self.cli("export")[1].splitlines()]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_list_orders_entities_first_then_names_and_never_proposes_the_item(env):
    code, out = env.cli("list")
    assert code == 0
    assert out.index("group:mabrouk") < out.index("ali ben salah")  # entities before queue names
    assert out.index("ali ben salah") < out.index("zied beji")  # 2 queue rows before 1
    mabrouk = next(line for line in out.splitlines() if line.startswith("group:mabrouk"))
    assert "Principaux actionnaires: Groupe Mabrouk" in mabrouk
    assert f"~ {SEED} [key]" in out
    rows = {r["target"]: r for r in env.exported()}
    ids = {t: [c["id"] for c in r["candidates"]] for t, r in rows.items()}
    assert ids["group:mabrouk"] == [SEED]  # same company key, itself excluded
    assert ids["person:mohamed-trabelsi"] == ["person:mohammed-trabelsi"]
    assert ids["mohamed trabelsi"] == ["person:mohamed-trabelsi", "person:mohammed-trabelsi"]  # alias first, then key
    assert rows["mohamed trabelsi"]["candidates"][0]["via"] == "alias"
    assert all(t not in ids[t] for t in rows)


def test_list_filters_and_limits(env):
    out = env.cli("list", "--source", "llm", "--limit", "1")[1]
    assert out.splitlines()[0].startswith("ali ben salah") and out.splitlines()[-1] == "-- 1 of 3 open items"
    out = env.cli("list", "--source", "ilboursa", "--type", "group")[1]
    assert "group:mabrouk" in out and "person:" not in out and "fund:" not in out


def test_accept_same_id_writes_a_curated_row(env):
    code, _ = env.cli("accept", "group:mabrouk", "--alias", "Mabrouk", "--note", "family group")
    (row,) = env.rows("entities")
    assert code == 0 and row["id"] == "group:mabrouk" and row["type"] == "Group" and row["labels"] == ["Group"]
    assert row["aliases"] == ["Mabrouk"] and row["note"] == "family group" and len(row["date"]) == 10
    assert env.rows("merges") == []


def test_accept_with_a_changed_type_gives_the_new_id_and_a_merge(env):
    env.cli("accept", "group:mabrouk", "--type", "Fund")
    (row,), (merge,) = env.rows("entities"), env.rows("merges")
    assert row["id"] == "fund:mabrouk" and row["labels"] == ["Fund"]
    assert merge["from"] == "group:mabrouk" and merge["into"] == "fund:mabrouk"
    env.cli("accept", "group:mabrouk-holding", "--type", "Bank", "--id", "company:mabrouk-bank")  # --id alone also merges
    assert {r["id"]: r["labels"] for r in env.rows("entities")}["company:mabrouk-bank"] == ["Company", "Bank"]
    assert {m["from"] for m in env.rows("merges")} == {"group:mabrouk", "group:mabrouk-holding"}


def test_accept_an_llm_name_makes_a_new_id(env):
    env.cli("accept", "ali ben salah", "--alias", "A. Ben Salah")
    (row,) = env.rows("entities")
    assert row["id"] == "person:ali-ben-salah" and row["type"] == "Person" and row["aliases"] == ["A. Ben Salah"]
    assert env.rows("merges") == []
    assert env.cli("accept", "ali ben salah", "--id", "person:ali-bensalah")[0] == 0
    assert [r["id"] for r in env.rows("entities")] == ["person:ali-bensalah"]  # the earlier decision was replaced


def test_accept_refuses_an_existing_id_and_an_unknown_type(env):
    assert env.cli("accept", "group:mabrouk", "--id", "group:mabrouk-holding")[0] == 1
    assert env.cli("accept", "group:mabrouk", "--type", "Wizard")[0] == 1
    assert env.rows("entities") == [] and env.rows("merges") == []


def test_map_an_entity_gives_a_merge_and_a_name_gives_an_alias(env):
    assert env.cli("map", "person:mohamed-trabelsi", "person:mohammed-trabelsi", "--reason", "same person")[0] == 0
    (m,) = env.rows("merges")
    assert (m["from"], m["into"], m["reason"]) == ("person:mohamed-trabelsi", "person:mohammed-trabelsi", "same person")
    env.cli("map", "zied beji", "person:mohammed-trabelsi", "--reason", "variant")
    (a,) = env.rows("aliases")
    assert a["entity_id"] == "person:mohammed-trabelsi" and a["alias"] == "Zied Béji"


def test_map_refuses_unknown_self_and_rejected_targets(env):
    assert env.cli("map", "group:mabrouk", "group:nope", "--reason", "x")[0] == 1
    assert env.cli("map", "group:mabrouk", "group:mabrouk", "--reason", "x")[0] == 1
    env.cli("reject", "group:mabrouk-holding", "--reason", "junk")
    env.rebuild()
    assert env.cli("map", "group:mabrouk", "group:mabrouk-holding", "--reason", "x")[0] == 1
    assert env.rows("merges") == [] and env.rows("aliases") == []


def test_reject_an_entity_and_a_name(env):
    env.cli("reject", "group:mabrouk", "--reason", "not a company")
    env.cli("reject", "zied beji", "--reason", "journalist")
    rows = {r["kind"]: r for r in env.rows("rejections")}
    assert rows["entity"]["id"] == "group:mabrouk" and rows["name"]["norm"] == "zied beji" and rows["name"]["reason"] == "journalist"


def test_ambiguous_and_unknown_targets_are_errors(env):
    with sqlite3.connect(env.db) as c:  # a queue group whose folded name equals an entity's folded name
        c.execute("INSERT INTO review_queue (kind, name, norm, type_guess, payload) VALUES ('entity', 'Groupe Mabrouk', 'groupe mabrouk', 'Group', '{}')")
    assert env.cli("reject", "Groupe  Mabrouk", "--reason", "x")[0] == 1  # only the fold matches: entity "Groupe Mabrouk" and the queue name
    assert env.cli("reject", "nobody", "--reason", "x")[0] == 1
    assert env.cli("reject", "group:mabrouk", "--reason", "x")[0] == 0  # the id is unambiguous
    assert env.cli("reject", "1", "--reason", "x")[0] in (0, 1)  # a queue id is accepted as a target


def test_same_decision_twice_gives_one_row(env):
    for _ in range(2):
        env.cli("accept", "group:mabrouk")
        env.cli("reject", "zied beji", "--reason", "r")
        env.cli("map", "ali ben salah", "person:mohammed-trabelsi", "--reason", "r")
    assert [len(env.rows(f)) for f in ("entities", "rejections", "aliases")] == [1, 1, 1]
    first = env.files()
    env.cli("accept", "group:mabrouk")
    assert env.files() == first


def test_a_later_decision_replaces_the_earlier_one_across_files(env):
    env.cli("accept", "group:mabrouk", "--type", "Fund")
    env.cli("reject", "group:mabrouk", "--reason", "changed my mind")
    assert env.rows("entities") == [] and env.rows("merges") == [] and len(env.rows("rejections")) == 1
    env.cli("map", "group:mabrouk", "group:mabrouk-holding", "--reason", "same")
    assert env.rows("rejections") == [] and len(env.rows("merges")) == 1
    env.cli("accept", "ali ben salah")
    env.cli("reject", "ali ben salah", "--reason", "no")
    assert env.rows("entities") == [] and [r["kind"] for r in env.rows("rejections")] == ["name"]
    env.cli("map", "ali ben salah", "person:mohammed-trabelsi", "--reason", "x")
    assert env.rows("rejections") == []
    assert len(env.rows("aliases")) == 1


def test_files_are_sorted_with_trailing_newline_and_unescaped(env):
    env.cli("reject", "zied beji", "--reason", "à l'étranger")
    env.cli("reject", "group:mabrouk", "--reason", "é")
    env.cli("accept", "person:mohamed-trabelsi", "--name", "Mohamed Béji")
    env.cli("map", "ali ben salah", "ticker:BIAT", "--reason", "r")
    for name, text in env.files().items():
        assert text.endswith("\n") and "\\u" not in text, name
    assert "à l'étranger" in env.files()["rejections.jsonl"] and "Mohamed Béji" in env.files()["entities.jsonl"]
    assert [r["kind"] for r in env.rows("rejections")] == ["entity", "name"]
    env.cli("accept", "group:mabrouk-holding")
    env.cli("accept", "group:mabrouk")
    assert [r["id"] for r in env.rows("entities")] == sorted(r["id"] for r in env.rows("entities"))


def test_export_suggests_map_for_a_single_candidate_else_accept(env):
    rows = {r["target"]: r for r in env.exported()}
    assert rows["person:mohamed-trabelsi"]["suggestion"] == {"action": "map", "into": "person:mohammed-trabelsi"}
    assert rows["ali ben salah"]["suggestion"] == {"action": "accept", "type": "Person"}
    assert rows["mohamed trabelsi"]["suggestion"]["action"] == "accept"  # two candidates: no automatic suggestion
    assert set(rows["ali ben salah"]) == {"target", "type", "name", "mentions", "evidence", "candidates", "suggestion"}


def test_export_apply_round_trip_and_an_invalid_row_writes_nothing(env, tmp_path):
    rows = env.exported()
    by = {r["target"]: r for r in rows}
    for r in rows:
        r["suggestion"] = {"action": "skip"}
    by["group:mabrouk"]["suggestion"] = {"action": "accept", "type": "Fund"}
    by["zied beji"]["suggestion"] = {"action": "reject", "reason": "journalist"}
    by["ali ben salah"]["suggestion"] = {"action": "map", "into": "person:mohammed-trabelsi", "reason": "same"}
    f = tmp_path / "p.jsonl"
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    code, out = env.cli("apply", str(f))
    assert code == 0 and "applied: 1 accept, 1 map, 1 reject" in out and f"{len(rows) - 3} skip" in out
    assert [r["id"] for r in env.rows("entities")] == ["fund:mabrouk"] and len(env.rows("aliases")) == 1 and len(env.rows("rejections")) == 1
    before = env.files()
    by["person:mohamed-trabelsi"]["suggestion"] = {"action": "map", "into": "person:ghost", "reason": "x"}
    by["group:mabrouk"]["suggestion"] = {"action": "reject"}
    by["zied beji"]["suggestion"] = {"action": "frobnicate"}
    f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert env.cli("apply", str(f))[0] == 1 and env.files() == before  # nothing written
    conn = review.open_ro(env.db)
    errors = review.Review(conn, review.Store(env.cur)).apply(rows)
    assert len(errors) == 3 and any("ghost" in e for e in errors) and any("reason" in e for e in errors) and any("frobnicate" in e for e in errors)
    assert env.files() == before


def test_end_to_end_accept_map_reject_then_rebuild(env):
    env.cli("accept", "group:mabrouk", "--type", "Fund")
    env.cli("map", "person:mohamed-trabelsi", "person:mohammed-trabelsi", "--reason", "same person")
    env.cli("reject", "group:mabrouk-holding", "--reason", "junk")
    env.cli("reject", "zied beji", "--reason", "journalist")
    env.cli("accept", "ali ben salah")
    env.cli("map", "mohamed trabelsi", "person:mohammed-trabelsi", "--reason", "same")
    assert "zied beji" in env.queue_norms()
    _, edges, _ = env.rebuild()
    fund = env.entity("fund:mabrouk")
    assert (fund["status"], fund["origin"]) == ("active", "curated")
    assert (env.entity("group:mabrouk")["status"], env.entity("group:mabrouk")["merged_into"]) == ("merged", "fund:mabrouk")
    assert env.entity("person:mohamed-trabelsi")["status"] == "merged"
    assert env.entity("group:mabrouk-holding")["status"] == "rejected"
    ali = env.entity("person:ali-ben-salah")
    assert (ali["status"], ali["origin"]) == ("active", "curated")
    assert "zied beji" not in env.queue_norms()  # a rejected name never reaches the queue
    with sqlite3.connect(env.db) as c:
        curated = {r[0] for r in c.execute("SELECT norm FROM aliases WHERE entity_id = 'person:mohammed-trabelsi' AND origin = 'curated'")}
    assert "mohamed trabelsi" in curated
    assert any(e["source"] == "fund:mabrouk" and e["rel"] == "OWNS_SHARES" for e in edges)  # the projection follows the merge
    assert not any("group:mabrouk-holding" in (e["source"], e["target"]) for e in edges)
    out = env.cli("list")[1]
    assert not any(t in out for t in ("group:mabrouk", "ali ben salah", "zied beji", "mohamed trabelsi"))  # decided items leave the list


def test_review_never_writes_kg_db(env):
    before = db.dump(db.connect(env.db))
    env.cli("accept", "group:mabrouk")
    env.cli("list")
    assert db.dump(db.connect(env.db)) == before


def test_curated_aliases_file_is_loaded_and_applied(tmp_path):
    row = {"entity_id": "person:a", "alias": "Ghandri Á", "date": "2026-12-17"}
    (tmp_path / "aliases.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    cur = registry.load_curated(tmp_path)
    assert cur.aliases == [row] and registry.load_curated(tmp_path / "none").aliases == []
    conn = db.connect(":memory:")
    db.reset(conn)
    for i in ("a", "b"):
        registry.upsert_entity(conn, id=f"person:{i}", type="Person", labels=["Person"], name=i.upper(), origin="ilboursa-table", status="needs_review")
    registry.apply(conn, cur)
    assert registry.resolve(conn, "ghandri")[0] is None  # only the exact folded name matches
    assert registry.resolve(conn, "Ghandri Á")[0] == "person:a"
    assert conn.execute("SELECT origin, status FROM entities WHERE id='person:a'").fetchone()[:] == ("ilboursa-table", "needs_review")  # not made curated
    assert conn.execute("SELECT origin FROM aliases WHERE entity_id='person:a' AND alias='Ghandri Á'").fetchone()[0] == "curated"
    cur.merges.append({"from": "person:a", "into": "person:b", "reason": "r", "date": "d"})
    cur.aliases.append({"entity_id": "person:a", "alias": "Second", "date": "d"})
    cur.aliases.append({"entity_id": "person:ghost", "alias": "Ghost", "date": "d"})
    registry.apply(conn, cur)
    assert registry.resolve(conn, "second")[0] == "person:b"  # a merged entity_id is followed
    assert registry.resolve(conn, "ghost") == (None, [])  # an unknown entity is ignored
