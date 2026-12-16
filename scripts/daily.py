"""Daily incremental run: spiders -> cleaner -> loaders, with a manifest per run.

Run with the scraper venv: scraper/.venv/bin/python scripts/daily.py [--dry-run]
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["ilboursa", "businessnews", "webmanagercenter"]
PY = "scraper/.venv/bin/python"
UV = ["uv", "run", "-q", "--no-project", "--python", "3.12", "--with", "pydantic", "--with", "pydantic-settings",
      "--with", "loguru", "--with", "neo4j==5.16.0", "python", "-m"]
LOADERS = ["backend.ingestion.ilboursa_loader", "backend.ingestion.articles_loader"]
STATS_RE = re.compile(r"items=(\d+) requests=(\d+) .*?completed=(True|False)")
STAMP = "%Y%m%dT%H%M%SZ"


def run_cmd(cmd: list[str]) -> tuple[int, str]:
    """The only place a subprocess starts, so tests can replace it. Returns (exit code, stdout+stderr)."""
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
    return p.returncode, p.stdout + p.stderr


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
    """First JSON object in the output; the loaders print extra lines after it."""
    i = out.find("{")
    if i < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(out[i:])[0]
    except ValueError:
        return None


def step(name: str, cmd: list[str], stamp: str) -> tuple[int, str, str]:
    """Run one command and keep its full output in logs/daily/. Returns (exit code, output, log path)."""
    code, out = run_cmd(cmd)
    log = ROOT / "logs" / "daily" / f"{stamp}-{name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"$ {' '.join(cmd)}\nexit={code}\n\n{out}", encoding="utf-8")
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
    ap.add_argument("--write", action="store_true", help="let the loaders write to Neo4j (default: dry run)")
    args = ap.parse_args(argv)
    wanted = args.sources.split(",")
    if unknown := set(wanted) - set(SOURCES):
        ap.error(f"unknown sources: {sorted(unknown)}")
    sources = [s for s in SOURCES if s in wanted]

    started = datetime.now(UTC)
    steps = plan(sources, started, not args.no_load, args.write)
    if args.dry_run:
        for name, cmd in steps:
            print(f"[{name}] {' '.join(cmd)}")
        return 0

    stamp = started.strftime(STAMP)
    _, commit = run_cmd(["git", "rev-parse", "HEAD"])
    manifest: dict = {"started_at": iso(started), "git_commit": commit.strip(), "sources": {}}
    for name, cmd in steps[:len(sources)]:
        code, out, log = step(name, cmd, stamp)
        s = parse_spider(out)
        ok = code == 0 and s["completed"] is True and bool(s["items"])
        manifest["sources"][name] = {"days": int(cmd[-1]), "exit_code": code, **s, "ok": ok, "log": log}
        print(f"{name}: ok={ok} items={s['items']} days={cmd[-1]}")

    code, out, log = step("clean", steps[len(sources)][1], stamp)
    manifest["clean"] = {"exit_code": code, "stats": parse_kv(out), "ok": code == 0, "log": log}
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
            loaders[name] = {"exit_code": lcode, "summary": summary, "ok": lcode == 0 and summary is not None,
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
