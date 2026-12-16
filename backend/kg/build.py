"""
Build the graph: rebuild data/kg.db from its inputs, then project it (docs/design-claims-ledger.md).

    python -m backend.kg.build                          # dry run: ingest + projection stats, Neo4j untouched
    python -m backend.kg.build --write [--reset-graph]  # also rebuild Neo4j from the projection

kg.db is a materialization: every build starts from an empty database, so the same inputs always give
the same rows. Human decisions belong in backend/registry/curated/, never in kg.db.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from backend.ingestion import ilboursa_loader
from backend.kg import db, ingest, project


def build(db_path: Path, inputs: dict) -> tuple[list[dict], list[dict], dict]:
    """Reset db_path, ingest the inputs, project. Returns (nodes, edges, stats); the run is recorded in `runs`."""
    started = datetime.now(UTC).isoformat(timespec="seconds")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(db_path)
    try:
        db.reset(conn)
        articles = inputs["articles"]
        ingest_stats = ingest.run(
            conn, companies=ilboursa_loader.read(inputs["companies"]),
            articles=ilboursa_loader.read(articles) if articles.exists() else [],
            extracted_dir=inputs["extracted"], curated_dir=inputs["curated"],
            gazetteer=json.loads(inputs["gazetteer"].read_text(encoding="utf-8")))
        nodes, edges, project_stats = project.project(conn)
        stats = {"ingest": ingest_stats, "projection": project_stats}
        conn.execute("INSERT INTO runs (id, started_at, finished_at, inputs, stats) VALUES (?, ?, ?, ?, ?)",
                     (started, started, datetime.now(UTC).isoformat(timespec="seconds"),
                      json.dumps({k: str(v) for k, v in inputs.items()}), json.dumps(stats, ensure_ascii=False)))
        conn.commit()
    finally:
        conn.close()
    return nodes, edges, stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=project.DB)
    ap.add_argument("--companies", type=Path, default=ilboursa_loader.COMPANIES)
    ap.add_argument("--articles", type=Path, default=ilboursa_loader.ARTICLES)
    ap.add_argument("--extracted", type=Path, default=ingest.EXTRACTED)
    ap.add_argument("--curated", type=Path, default=ingest.CURATED)
    ap.add_argument("--gazetteer", type=Path, default=ingest.GAZETTEER)
    ap.add_argument("--write", action="store_true", help="rebuild Neo4j from the projection (default: dry run)")
    ap.add_argument("--reset-graph", action="store_true", help="with --write: also drop the v1 entity_name constraint")
    args = ap.parse_args()
    inputs = {k: getattr(args, k) for k in ("companies", "articles", "extracted", "curated", "gazetteer")}
    nodes, edges, stats = build(args.db, inputs)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    if args.write:
        from backend.config import settings

        project.write_neo4j(nodes, edges, uri=settings.neo4j_uri, user=settings.neo4j_user,
                            password=settings.neo4j_password, reset_graph=args.reset_graph)
        print(f"written: {len(nodes)} nodes, {len(edges)} edges")


if __name__ == "__main__":
    main()
