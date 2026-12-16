"""Daily incremental run: spiders -> cleaner -> graph build (backend.kg.build), with a manifest per run.

Run with the scraper venv: scraper/.venv/bin/python scripts/daily.py [--dry-run]
"""
import argparse
import fcntl
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["ilboursa", "businessnews", "webmanagercenter"]
PY = "scraper/.venv/bin/python"
# the repo-root uv project, with the same extras as the dev workflow so a run never strips them from .venv
UV = ["uv", "run", "-q", "--frozen", "--extra", "claude", "--extra", "ollama", "python", "-m"]
LOADERS = ["backend.kg.build"]  # rebuilds data/kg.db and projects it; Neo4j only with --write
STATS_RE = re.compile(r"items=(\d+) requests=(\d+) .*?completed=(True|False)")
STAMP = "%Y%m%dT%H%M%SZ"
SPIDER_TIMEOUT = 4 * 3600  # an unattended job must never hang
CLEAN_TIMEOUT = 30 * 60
LOADER_TIMEOUT = 30 * 60
GIT_TIMEOUT = 30


def run_cmd(cmd: list[str], timeout: float | None = None) -> tuple[int | None, str, str]:
    """The only place a subprocess starts, so tests can replace it. Returns (exit code, stdout, stderr).

    The exit code is None on timeout. Scrapling logs to stderr, so callers parse stdout only.
    """
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        text = lambda b: b.decode(errors="replace") if isinstance(b, bytes) else (b or "")  # noqa: E731
        return None, text(e.stdout), text(e.stderr)
    return p.returncode, p.stdout, p.stderr


def iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def last_success(source: str) -> datetime | None:
    """End time of the newest manifest in which this source succeeded; failed runs don't count."""
    for path in sorted((ROOT / "data" / "runs").glob("*.json"), reverse=True):
        try:
            m = json.loads(path.read_text(encoding="utf-8"))
            if m["sources"][source]["ok"]:
                return datetime.fromisoformat(m["finished_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def days_for(source: str, now: datetime) -> int:
    last = last_success(source)
    if last is None:
        return 3
    return max(2, (now - last).days + 1)  # +1 day of overlap so a late page is never missed


def parse_spider(out: str) -> dict:
    lines = [ln for ln in out.splitlines() if ln.strip()]
    m = STATS_RE.search(lines[-1]) if lines else None
    if not m:
        return {"items": None, "requests": None, "completed": None}
    return {"items": int(m[1]), "requests": int(m[2]), "completed": m[3] == "True"}


def parse_kv(out: str) -> dict:
    stats = {}
    for line in out.splitlines():
        k, sep, v = line.partition("=")
        if sep and k and " " not in k:
            stats[k] = int(v) if v.lstrip("-").isdigit() else v
    return stats


def parse_json(out: str) -> dict | None:
    """First JSON object in the output; the build prints extra lines after it."""
    i = out.find("{")
    if i < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(out[i:])[0]
    except ValueError:
        return None


def timeout_for(name: str) -> int:
    return SPIDER_TIMEOUT if name in SOURCES else CLEAN_TIMEOUT if name == "clean" else LOADER_TIMEOUT


def step(name: str, cmd: list[str], stamp: str) -> tuple[int | None, str, str]:
    """Run one command and keep its full output in logs/daily/. Returns (exit code, stdout, log path)."""
    code, out, err = run_cmd(cmd, timeout_for(name))
    log = ROOT / "logs" / "daily" / f"{stamp}-{name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    status = "TIMED OUT" if code is None else code
    log.write_text(f"$ {' '.join(cmd)}\nexit={status}\n\n--- stdout ---\n{out}\n--- stderr ---\n{err}",
                   encoding="utf-8")
    return code, out, str(log.relative_to(ROOT))


def plan(sources: list[str], now: datetime, load: bool, write: bool) -> list[tuple[str, list[str]]]:
    steps = [(s, [PY, f"scraper/{s}.py", "--days", str(days_for(s, now))]) for s in sources]
    steps.append(("clean", [PY, "scraper/clean.py"]))
    if load:
        steps += [(m.rsplit(".", 1)[1], UV + [m] + (["--write"] if write else [])) for m in LOADERS]
    return steps


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="print the commands, run nothing, write no manifest")
    ap.add_argument("--sources", default=",".join(SOURCES), help="comma-separated subset of: " + ",".join(SOURCES))
    ap.add_argument("--no-load", action="store_true", help="stop after the cleaner")
    ap.add_argument("--write", action="store_true", help="let the build rebuild Neo4j (default: dry run)")
    args = ap.parse_args(argv)
    wanted = args.sources.split(",")
    if unknown := set(wanted) - set(SOURCES):
        ap.error(f"unknown sources: {sorted(unknown)}")
    sources = [s for s in SOURCES if s in wanted]

    started = datetime.now(UTC)
    if args.dry_run:
        return dry_run(sources, started, args)
    (ROOT / "data" / "runs").mkdir(parents=True, exist_ok=True)
    with (ROOT / "data" / "runs" / ".daily.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another daily run is in progress")
            return 2
        return run_all(sources, started, args)


def dry_run(sources: list[str], started: datetime, args: argparse.Namespace) -> int:
    for name, cmd in plan(sources, started, not args.no_load, args.write):
        print(f"[{name}] {' '.join(cmd)}")
    return 0


def run_all(sources: list[str], started: datetime, args: argparse.Namespace) -> int:
    steps = plan(sources, started, not args.no_load, args.write)

    stamp = started.strftime(STAMP)
    _, commit, _ = run_cmd(["git", "rev-parse", "HEAD"], GIT_TIMEOUT)
    manifest: dict = {"started_at": iso(started), "git_commit": commit.strip(), "sources": {}}
    for name, cmd in steps[:len(sources)]:
        code, out, log = step(name, cmd, stamp)
        s = parse_spider(out)
        ok = code == 0 and s["completed"] is True and bool(s["items"])
        manifest["sources"][name] = {"days": int(cmd[-1]), "exit_code": code, "timed_out": code is None, **s, "ok": ok,
                                    "log": log}
        print(f"{name}: ok={ok} items={s['items']} days={cmd[-1]}")

    code, out, log = step("clean", steps[len(sources)][1], stamp)
    manifest["clean"] = {"exit_code": code, "timed_out": code is None, "stats": parse_kv(out),
                       "ok": code == 0, "log": log}
    print(f"clean: ok={code == 0}")

    loaders: dict = {}
    if args.no_load:
        loaders["skipped"] = "--no-load"
    elif code != 0:
        loaders["skipped"] = "cleaner failed"
    else:
        loaders["write"] = args.write
        for name, cmd in steps[len(sources) + 1:]:
            lcode, lout, llog = step(name, cmd, stamp)
            summary = parse_json(lout)
            loaders[name] = {"exit_code": lcode, "timed_out": lcode is None, "summary": summary, "ok": lcode == 0 and summary is not None,
                             "log": llog}
            print(f"{name}: ok={loaders[name]['ok']}")
    manifest["loaders"] = loaders

    manifest["ok"] = (all(s["ok"] for s in manifest["sources"].values()) and manifest["clean"]["ok"]
                      and all(v["ok"] for v in loaders.values() if isinstance(v, dict)))
    manifest["finished_at"] = iso(datetime.now(UTC))
    path = ROOT / "data" / "runs" / f"{stamp}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"manifest: {path.relative_to(ROOT)} ok={manifest['ok']}")
    return 0 if manifest["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
