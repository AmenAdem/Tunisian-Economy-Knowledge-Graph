#!/usr/bin/env python3
"""Fail if a tracked file hides code behind whitespace or on absurdly long lines.

Guards against the July 2026 attack, where a payload was appended to
frontend/vite.config.js after thousands of spaces so no editor or diff view showed it.
Stdlib only; scans `git ls-files` from the repo root.
"""

import re
import subprocess
import sys
from pathlib import Path

WS_RUN = re.compile(r"[ \t]{200,}")
MAX_LINE = 1000
MAX_CONFIG_BYTES = 10 * 1024
CODE_EXT = {
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".sh", ".toml",
    ".yml", ".yaml", ".cfg", ".ini", ".html", ".css",
}  # fmt: skip
CONFIG_RE = re.compile(r"\.config\.(js|mjs|cjs|ts)$")
# Data files: long lines are normal, but a whitespace run still is not.
DATA_EXT = {".json", ".jsonl", ".md", ".lock"}
# Explicit exemptions (path -> why). Keep this empty unless a real file needs it.
EXEMPT: dict[str, str] = {}


def is_code(path: Path) -> bool:
    return (
        path.suffix in CODE_EXT
        or path.name.startswith("Dockerfile")
        or path.name == "Makefile"
    )


def is_data(path: Path) -> bool:
    return path.suffix in DATA_EXT or path.name.endswith(".lock")


def scan(path: Path, root: Path) -> list[str]:
    rel = path.relative_to(root).as_posix()
    if rel in EXEMPT or not path.is_file():
        return []
    raw = path.read_bytes()
    if b"\0" in raw[:8192]:  # binary (sqlite db, images, ...)
        return []
    out = []
    if CONFIG_RE.search(path.name) and len(raw) > MAX_CONFIG_BYTES:
        out.append(f"{rel}:1: config file is {len(raw)} bytes (limit {MAX_CONFIG_BYTES})")
    check_len = is_code(path) and not is_data(path)
    for n, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
        if WS_RUN.search(line):
            out.append(f"{rel}:{n}: run of 200+ spaces or tabs")
        if check_len and len(line) > MAX_LINE:
            out.append(f"{rel}:{n}: line of {len(line)} characters (limit {MAX_LINE})")
    return out


def main(root: Path) -> int:
    names = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True
    ).stdout.decode().split("\0")
    problems = [p for name in names if name for p in scan(root / name, root)]
    for p in problems:
        print(p)
    if problems:
        print(f"{len(problems)} suspicious line(s) found", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent.parent))
