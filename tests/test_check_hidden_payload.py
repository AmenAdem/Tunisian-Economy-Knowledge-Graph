"""Tests for scripts/check_hidden_payload.py, on synthetic repos only."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_hidden_payload.py"
# Harmless stand-in for the real attack: whitespace, then an eval of a blob
HIDDEN = "});" + "\t" * 3000 + 'eval(atob("AAAA"))'


def run(tmp_path: Path, files: dict[str, str | bytes]) -> subprocess.CompletedProcess:
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(git + ["init", "-q"], cwd=tmp_path, check=True)
    for name, content in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
    subprocess.run(git + ["add", "-A"], cwd=tmp_path, check=True)
    # run the guard from inside the synthetic repo; it scans its own cwd's tree
    code = f"import sys; sys.path.insert(0, {str(SCRIPT.parent)!r}); " \
           f"import check_hidden_payload as m; from pathlib import Path; " \
           f"sys.exit(m.main(Path({str(tmp_path)!r})))"  # fmt: skip
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)


def test_clean_repo_passes(tmp_path):
    r = run(tmp_path, {"a.py": "print(1)\n", "vite.config.js": "export default {}\n"})
    assert r.returncode == 0 and r.stdout == ""


def test_hidden_payload_after_tabs_fails(tmp_path):
    r = run(tmp_path, {"frontend/vite.config.js": "export default {\n" + HIDDEN + "\n"})
    assert r.returncode == 1
    assert "frontend/vite.config.js:2: run of 200+ spaces or tabs" in r.stdout
    assert "frontend/vite.config.js:2: line of" in r.stdout


def test_whitespace_run_in_markdown_fails(tmp_path):
    r = run(tmp_path, {"README.md": "hello" + " " * 250 + "x\n"})
    assert r.returncode == 1 and "README.md:1: run of 200+" in r.stdout


def test_199_spaces_are_fine(tmp_path):
    assert run(tmp_path, {"a.py": "x = 1" + " " * 199 + "\n"}).returncode == 0


def test_long_line_in_code_fails_but_not_in_data(tmp_path):
    long = "x" * 1001 + "\n"
    r = run(tmp_path, {"a.py": f"# {long}", "d.jsonl": long, "d.json": long, "n.md": long})
    assert r.returncode == 1
    assert "a.py:1: line of" in r.stdout
    assert "d.json" not in r.stdout and "n.md" not in r.stdout


@pytest.mark.parametrize("name", ["Dockerfile", "Dockerfile.prod", "Makefile"])
def test_long_line_in_dockerfile_or_makefile_fails(tmp_path, name):
    assert run(tmp_path, {name: "a" * 1001 + "\n"}).returncode == 1


def test_large_config_file_fails(tmp_path):
    body = "// pad\n" * 2000  # short lines, 14 KB
    r = run(tmp_path, {"vite.config.ts": body})
    assert r.returncode == 1 and "vite.config.ts:1: config file is" in r.stdout


def test_binary_files_are_skipped(tmp_path):
    assert run(tmp_path, {"x.db": b"\0" + b" " * 500 + b"\n"}).returncode == 0


def test_bidi_override_in_js_string_fails(tmp_path):
    r = run(tmp_path, {"a.js": 'const s = "user\u202Eadmin";\n'})
    assert r.returncode == 1 and "a.js:1: bidi control U+202E" in r.stdout


def test_variation_selector_run_in_py_fails(tmp_path):
    r = run(tmp_path, {"a.py": "x = 'a" + "\U000e0101" * 5 + "'\n"})
    assert r.returncode == 1 and "a.py:1: invisible character U+E0101" in r.stdout


@pytest.mark.parametrize("ch", ["\u200B", "\u2060", "\uFE0F", "\U000e0041"])
def test_other_invisible_characters_fail(tmp_path, ch):
    assert run(tmp_path, {"a.py": f"x = 1{ch}\n"}).returncode == 1


def test_bom_at_file_start_passes_but_not_later(tmp_path):
    assert run(tmp_path, {"a.py": "\uFEFFx = 1\n"}).returncode == 0
    r = run(tmp_path, {"b.py": "x = 1\n\uFEFFy = 2\n"})
    assert r.returncode == 1 and "b.py:2: invisible character U+FEFF" in r.stdout


def test_direction_marks_allowed_in_data_files(tmp_path):
    files = {"n.md": "\u202Bم\u202C\n", "d.json": '{"a": "‏"}\n'}
    assert run(tmp_path, files).returncode == 0


def test_emoji_variation_selector_after_symbol_is_allowed(tmp_path):
    assert run(tmp_path, {"a.sh": 'echo "⚠\uFE0F  done"\n'}).returncode == 0
