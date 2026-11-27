"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from rezdiffra.constants import JOB_ORDER
from rezdiffra.config import Settings
from rezdiffra.pipeline import export_current, run_pipeline
from rezdiffra.store import get_engine, init_db


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rezdiffra",
        description="Load public Rezdiffra data into local PostgreSQL and refresh dashboard tables.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create the local schemas and source registry.")

    run = sub.add_parser("run", help="Extract public sources, rebuild KPIs, and export CSV files.")
    run.add_argument(
        "--only",
        action="append",
        choices=JOB_ORDER,
        help="Run one job. Repeat the flag to run several. Default is every job.",
    )
    run.add_argument("--no-export", action="store_true", help="Skip the CSV dashboard bridge.")

    sub.add_parser("export", help="Rebuild KPI tables from data already in PostgreSQL and write CSV files.")

    sub.add_parser(
        "tableau",
        help="Build exports/rezdiffra_overview.twbx from the CSV files already in exports/. No database needed.",
    )

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = Settings.load()

    if args.command == "init-db":
        engine = get_engine(settings)
        try:
            init_db(engine)
        except Exception as exc:
            raise SystemExit(
                "Could not initialize PostgreSQL. Start it with `docker compose up -d --wait` "
                f"and check DATABASE_URL. ({type(exc).__name__}: {exc})"
            ) from exc
        print("Database schema is ready.")
        return 0
    if args.command == "tableau":
        from rezdiffra.tableau import build_workbook

        print(f"Wrote {build_workbook(Path(settings.export_dir))}")
        return 0
    if args.command == "export":
        export_current(settings)
        return 0
    return run_pipeline(settings, only=args.only, export=not args.no_export)


if __name__ == "__main__":
    raise SystemExit(main())
