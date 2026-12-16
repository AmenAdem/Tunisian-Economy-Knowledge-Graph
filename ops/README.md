# Operations

## Daily run

`make daily` (`scripts/daily.py`) updates the graph from the last few days of news:

1. Runs the three spiders (ilboursa, businessnews, webmanagercenter). Each one scrapes the days since its last successful run, plus one day of overlap, at least 2 (3 on the first run). One failing source does not stop the others.
2. Runs the cleaner (`scraper/clean.py`).
3. Runs the graph build (`python -m backend.kg.build`): it rebuilds `data/kg.db` from the clean corpus, the LLM fragments and the curated files, then projects it. Neo4j is only rebuilt with `--write`; `make daily` does not pass it, so call `scraper/.venv/bin/python scripts/daily.py --write` (or edit the plist) to update the graph.

Options: `--dry-run` (print the commands and the computed `--days`, run nothing), `--sources a,b`, `--no-load`, `--write`. The exit code is 1 if any step failed.

Output:

- Manifests: `data/runs/<UTC timestamp>.json` (times, git commit, per-source stats, cleaner stats, loader summaries, overall `ok`). A source counts as "last successful run" only if its manifest entry has `ok: true`.
- Logs: `logs/daily/<timestamp>-<step>.log`, one per step, plus `logs/daily/launchd.log` for the scheduled job.

Check the last run:

```bash
ls data/runs | tail -1
python3 -m json.tool "data/runs/$(ls data/runs | tail -1)" | head -60
```

### Schedule it (macOS, 06:30 every day)

```bash
mkdir -p logs/daily
sed "s#/ABSOLUTE/PATH/TO/REPO#$PWD#g; s#/ABSOLUTE/PATH/TO/HOME#$HOME#g" ops/launchd/tn.tekg.daily.plist \
  > ~/Library/LaunchAgents/tn.tekg.daily.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/tn.tekg.daily.plist
```

Remove it:

```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/tn.tekg.daily.plist
rm ~/Library/LaunchAgents/tn.tekg.daily.plist
```
