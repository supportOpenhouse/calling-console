"""Re-date stored calls by when dialling began (Bolna initiated_at), not when their batch was uploaded (created_at)
-- 2 Dec 2026, see classify_execution. Also moves the copies of a call's old time that the sync made: the lead's
last_call_at and the dataset rows' last_called_at, where they equal it (so the next sync does not see each old call
as "newer" than its lead and rewrite it after its rules ran).

Usage (from production/):
    backend/.venv/bin/python -m backend.scripts.backfill_started_at            # dry run: counts
    backend/.venv/bin/python -m backend.scripts.backfill_started_at --apply    # writes them

Idempotent: run it before deploying the classify change and again right after (until then the old code may
re-date calls it re-reads by created_at; their leads keep the new time). Reads in pages of 2,000.
"""
from __future__ import annotations

import argparse

from psycopg2.extras import execute_values

from ..db import get_conn
from ..services.classify import _parse_utc

PAGE = 2000

_V = "(VALUES %s) AS v(id, old, new)"
# one statement per table per page; a lead / row matched by several calls takes the latest new time
_LEADS = ("UPDATE lead l SET last_call_at = m.new FROM (SELECT c.lead_id, v.old::timestamptz AS old, "
          f"max(v.new::timestamptz) AS new FROM {_V} JOIN call c ON c.id = v.id WHERE c.lead_id IS NOT NULL "
          "GROUP BY 1, 2) m WHERE l.id = m.lead_id AND l.last_call_at = m.old RETURNING l.id")
_ROWS = ("UPDATE dataset_lead d SET last_called_at = m.new FROM (SELECT c.phone, v.old::timestamptz AS old, "
         f"max(v.new::timestamptz) AS new FROM {_V} JOIN call c ON c.id = v.id GROUP BY 1, 2) m "
         "WHERE d.phone = m.phone AND d.last_called_at = m.old RETURNING d.id")
_CALLS = f"UPDATE call SET started_at = v.new::timestamptz FROM {_V} WHERE call.id = v.id RETURNING call.id"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Re-date calls by Bolna initiated_at.")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    apply = ap.parse_args(argv).apply
    n = {"calls": 0, "leads": 0, "dataset rows": 0}
    last = ""
    conn = get_conn()
    try:
        while True:
            with conn.cursor() as cur:
                cur.execute("SELECT id, started_at, raw->>'initiated_at' AS init FROM call "
                            "WHERE raw->>'initiated_at' IS NOT NULL AND id > %s ORDER BY id LIMIT %s", (last, PAGE))
                rows = cur.fetchall()
            if not rows:
                break
            last = rows[-1]["id"]
            moved = [(r["id"], r["started_at"], new) for r in rows
                     if (new := _parse_utc(r["init"])) is not None and new != r["started_at"]]
            if moved:
                with conn.cursor() as cur:  # leads and rows first: they are matched by the call's OLD time
                    n["leads"] += len(execute_values(cur, _LEADS, moved, page_size=PAGE, fetch=True))
                    n["dataset rows"] += len(execute_values(cur, _ROWS, moved, page_size=PAGE, fetch=True))
                    n["calls"] += len(execute_values(cur, _CALLS, moved, page_size=PAGE, fetch=True))
            conn.commit() if apply else conn.rollback()
    finally:
        conn.close()
    print(f"{'applied' if apply else 'dry run'}: " + ", ".join(f"{v:,} {k}" for k, v in n.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
