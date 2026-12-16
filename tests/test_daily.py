import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("daily", Path(__file__).resolve().parent.parent / "scripts" / "daily.py")
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)

NOW = datetime(2026, 12, 17, 6, 30, tzinfo=UTC)
SPIDER_OK = "items=12 requests=40 robots_disallowed=0 completed=True -> scraper/data/raw/x/y.jsonl\n"
CLEAN_OUT = "read=100\nkept=90\nkept:ilboursa=30\n"
STDERR_LOG = "[2026-12-16 23:57:33]:(ilboursa) INFO: Fetched (200) <GET https://example.org/a>\n"
LOADER_OUT = '{\n "nodes": 3\n}\nwritten: 3 nodes, 2 edges\n'


class Fake:
    """Replaces run_cmd: answers by command, records every call."""

    def __init__(self, **overrides):
        self.calls: list[list[str]] = []
        self.timeouts: list = []
        self.overrides = overrides  # source name -> (code, output)

    def __call__(self, cmd, timeout=None):
        self.calls.append(cmd)
        self.timeouts.append(timeout)
        code, out = self.answer(cmd)
        return code, out, STDERR_LOG  # Scrapling logs on stderr; it must never reach the parsers

    def answer(self, cmd):
        joined = " ".join(cmd)
        for key, res in self.overrides.items():
            if key in joined:
                return res if isinstance(res, tuple) else (res, "")
        if cmd[0] == "git":
            return 0, "abc123\n"
        if "clean.py" in joined:
            return 0, CLEAN_OUT
        if cmd[0] == "uv":
            return 0, LOADER_OUT
        return 0, SPIDER_OK


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "ROOT", tmp_path)
    return tmp_path


def manifest(root, name, finished, **ok):
    d = root / "data" / "runs"
    d.mkdir(parents=True, exist_ok=True)
    srcs = {s: {"ok": ok.get(s, True)} for s in daily.SOURCES}
    (d / f"{name}.json").write_text(json.dumps({"finished_at": finished.isoformat(), "sources": srcs}))


def run(monkeypatch, fake, *args):
    monkeypatch.setattr(daily, "run_cmd", fake)
    return daily.main(list(args))


def last_manifest(root):
    return json.loads(sorted((root / "data" / "runs").glob("*.json"))[-1].read_text())


def test_days_without_manifest(root):
    assert daily.days_for("ilboursa", NOW) == 3


def test_days_after_recent_success(root):
    manifest(root, "20261216T063000Z", NOW - timedelta(days=1, hours=1))
    assert daily.days_for("ilboursa", NOW) == 2  # 1 whole day + 1 overlap
    manifest(root, "20261210T063000Z", NOW - timedelta(days=7))
    assert daily.days_for("ilboursa", NOW) == 2  # newest manifest wins
    manifest(root, "20261201T063000Z", NOW - timedelta(days=16))
    assert daily.days_for("ilboursa", NOW) == 2


def test_days_floor_and_old_success(root):
    manifest(root, "20261217T000000Z", NOW - timedelta(hours=2))
    assert daily.days_for("ilboursa", NOW) == 2  # floor
    (root / "data/runs/20261217T000000Z.json").unlink()
    manifest(root, "20261207T000000Z", NOW - timedelta(days=10))
    assert daily.days_for("ilboursa", NOW) == 11


def test_failed_last_run_does_not_count(root):
    manifest(root, "20261210T063000Z", NOW - timedelta(days=7))
    manifest(root, "20261216T063000Z", NOW - timedelta(days=1), ilboursa=False)
    assert daily.days_for("ilboursa", NOW) == 8  # falls back to the run 7 days ago
    assert daily.days_for("businessnews", NOW) == 2


def test_parse_spider():
    assert daily.parse_spider(SPIDER_OK) == {"items": 12, "requests": 40, "completed": True}
    assert daily.parse_spider("items=0 requests=3 robots_disallowed=1 completed=False -> p\n")["completed"] is False
    assert daily.parse_spider("Traceback...\n") == {"items": None, "requests": None, "completed": None}
    assert daily.parse_spider("")["items"] is None


def test_parse_clean_and_json():
    assert daily.parse_kv(CLEAN_OUT) == {"read": 100, "kept": 90, "kept:ilboursa": 30}
    assert daily.parse_kv("note: a b=c\nx=y\n") == {"x": "y"}
    assert daily.parse_json(LOADER_OUT) == {"nodes": 3}
    assert daily.parse_json("no json") is None
    assert daily.parse_json("{broken") is None


def test_manifest_content(root, monkeypatch):
    fake = Fake()
    assert run(monkeypatch, fake, "--sources", "businessnews,ilboursa") == 0
    m = last_manifest(root)
    assert [c[1] for c in fake.calls if "--days" in c] == ["scraper/ilboursa.py", "scraper/businessnews.py"]
    assert list(m["sources"]) == ["ilboursa", "businessnews"]
    assert m["sources"]["ilboursa"] == {"days": 3, "exit_code": 0, "timed_out": False, "items": 12, "requests": 40, "completed": True,
                                        "ok": True, "log": m["sources"]["ilboursa"]["log"]}
    assert m["git_commit"] == "abc123"
    assert m["clean"]["stats"]["kept"] == 90
    assert m["loaders"]["ilboursa_loader"]["summary"] == {"nodes": 3}
    assert m["loaders"]["write"] is False
    assert m["ok"] is True and m["started_at"] and m["finished_at"]
    assert (root / m["sources"]["ilboursa"]["log"]).read_text().startswith("$ scraper/.venv/bin/python")


def test_failing_source_keeps_going(root, monkeypatch):
    fake = Fake(**{"businessnews.py": (1, "boom\n")})
    assert run(monkeypatch, fake) == 1
    m = last_manifest(root)
    assert m["sources"]["businessnews"]["ok"] is False and m["sources"]["businessnews"]["exit_code"] == 1
    assert m["sources"]["webmanagercenter"]["ok"] is True
    assert m["clean"]["ok"] and m["loaders"]["articles_loader"]["ok"]
    assert m["ok"] is False


@pytest.mark.parametrize("out", [
    "items=5 requests=9 robots_disallowed=0 completed=False -> p\n",
    "items=0 requests=9 robots_disallowed=0 completed=True -> p\n",
])
def test_incomplete_or_empty_source_fails(root, monkeypatch, out):
    assert run(monkeypatch, Fake(**{"ilboursa.py": (0, out)})) == 1
    assert last_manifest(root)["sources"]["ilboursa"]["ok"] is False


def test_failed_cleaner_skips_loaders(root, monkeypatch):
    fake = Fake(**{"clean.py": (2, "err\n")})
    assert run(monkeypatch, fake) == 1
    assert last_manifest(root)["loaders"] == {"skipped": "cleaner failed"}
    assert not any(c[0] == "uv" for c in fake.calls)


def test_loader_without_json_fails(root, monkeypatch):
    assert run(monkeypatch, Fake(**{"articles_loader": (0, "nothing\n")})) == 1


def test_dry_run(root, monkeypatch, capsys):
    manifest(root, "20261216T063000Z", datetime.now(UTC) - timedelta(days=4), ilboursa=True)
    fake = Fake()
    assert run(monkeypatch, fake, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "scraper/.venv/bin/python scraper/ilboursa.py --days 5" in out
    assert "scraper/webmanagercenter.py --days 5" in out
    assert "backend.ingestion.articles_loader" in out and "--write" not in out
    assert fake.calls == []
    assert not (root / "logs").exists()
    assert len(list((root / "data" / "runs").glob("*.json"))) == 1  # only the seeded one


def test_no_load(root, monkeypatch):
    fake = Fake()
    assert run(monkeypatch, fake, "--no-load") == 0
    assert not any(c[0] == "uv" for c in fake.calls)
    assert last_manifest(root)["loaders"] == {"skipped": "--no-load"}


def test_write_propagates(root, monkeypatch):
    fake = Fake()
    assert run(monkeypatch, fake, "--write") == 0
    loaders = [c for c in fake.calls if c[0] == "uv"]
    assert len(loaders) == 2 and all(c[-1] == "--write" for c in loaders)
    assert last_manifest(root)["loaders"]["write"] is True
    fake = Fake()
    run(monkeypatch, fake)
    assert all("--write" not in c for c in fake.calls)


def test_unknown_source_rejected(root, monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, Fake(), "--sources", "nope")


def test_stats_line_found_despite_stderr_logs(root, monkeypatch):
    assert run(monkeypatch, Fake()) == 0
    m = last_manifest(root)
    assert m["sources"]["ilboursa"]["items"] == 12
    log = (root / m["sources"]["ilboursa"]["log"]).read_text()
    assert "--- stdout ---\nitems=12" in log and "--- stderr ---\n[2026-12-16" in log


def test_timeouts_are_passed(root, monkeypatch):
    fake = Fake()
    run(monkeypatch, fake)
    t = [x for c, x in zip(fake.calls, fake.timeouts, strict=True) if c[0] != "git"]
    assert t == [daily.SPIDER_TIMEOUT] * 3 + [daily.CLEAN_TIMEOUT] + [daily.LOADER_TIMEOUT] * 2


def test_timeout_fails_step_and_continues(root, monkeypatch):
    class Slow(Fake):
        def __call__(self, cmd, timeout=None):
            if "businessnews.py" in " ".join(cmd):
                self.calls.append(cmd)
                return None, "", STDERR_LOG
            return super().__call__(cmd, timeout)

    fake = Slow()
    assert run(monkeypatch, fake) == 1
    m = last_manifest(root)
    b = m["sources"]["businessnews"]
    assert b["exit_code"] is None and b["timed_out"] is True and b["ok"] is False
    assert m["sources"]["webmanagercenter"]["ok"] is True and m["clean"]["ok"]
    assert "TIMED OUT" in (root / b["log"]).read_text()


def test_run_cmd_timeout(root):
    code, out, err = daily.run_cmd(["sleep", "5"], timeout=0.1)
    assert code is None


def test_lock_blocks_second_run(root, monkeypatch, capsys):
    import fcntl

    (root / "data" / "runs").mkdir(parents=True)
    with (root / "data" / "runs" / ".daily.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fake = Fake()
        assert run(monkeypatch, fake) == 2
        assert run(monkeypatch, fake, "--dry-run") == 0  # no lock needed
    assert "another daily run is in progress" in capsys.readouterr().out
    assert not list((root / "data" / "runs").glob("*.json"))
    assert fake.calls == []
