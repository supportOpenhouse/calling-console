"""Run one sync from the command line, through the same advisory lock as the background thread.

Usage (from production/):
    backend/.venv/bin/python -m backend.scripts.run_sync [--full] [--max-pages N] [--since YYYY-MM-DD]

`--since 2026-10-01` backfills every agent's executions created from that date (IST midnight), no page cap; also the
recovery for an agent reported as "capped at 200 pages". `--max-pages 0` lifts the cap of a normal sync. Prints the report as JSON. Exits 1 when the report has errors or another sync holds the
lock.
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import date, datetime

from .. import config
from ..services import sync
from ..services.ist import IST


def _pages(v: str) -> int:
    n = int(v)
    if n < 0:
        raise argparse.ArgumentTypeError("must be 0 (no cap) or more")
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run one Calling Console sync.")
    ap.add_argument("--full", action="store_true",
                    help=f"also sync agents and re-read every agent's executions of the last {sync.FULL_LOOKBACK.days} days")
    ap.add_argument("--max-pages", type=_pages, default=None,
                    help=f"pages per agent (default {sync.MAX_PAGES}, none with --full / --since); 0 = no cap")
    ap.add_argument("--since", type=date.fromisoformat, default=None,
                    help="backfill executions created from this IST date (YYYY-MM-DD)")
    args = ap.parse_args(argv)
    since = datetime.combine(args.since, datetime.min.time(), IST) if args.since else None
    report = sync.run_sync(full=args.full, max_pages=args.max_pages, since=since)
    if report is None:
        print(json.dumps({"error": "a sync is already running"}))
        return 1
    print(json.dumps(report, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    logging.basicConfig(level=getattr(logging, config.LOG_LEVEL, logging.INFO))
    raise SystemExit(main())
