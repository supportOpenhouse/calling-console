"""Re-label stored calls' outcome with the current classify_execution (1 Dec 2026: outcomes from Bolna's
termination_reason). Only call.outcome changes: no rules re-run, no lead updates, no DI push.

Usage (from production/):
    backend/.venv/bin/python -m backend.scripts.reclassify_outcomes            # dry run: counts of old -> new
    backend/.venv/bin/python -m backend.scripts.reclassify_outcomes --apply    # writes them

Only calls whose raw execution has a termination_reason (older rows classify as before). Reads in pages of 2,000.
"""
from __future__ import annotations

import argparse
from collections import Counter

from psycopg2.extras import execute_values

from ..db import get_conn
from ..services.classify import classify_execution

PAGE = 2000


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Re-label call outcomes from Bolna's termination_reason.")
    ap.add_argument("--apply", action="store_true", help="write the new outcomes (default: dry run)")
    apply = ap.parse_args(argv).apply
    changes: Counter = Counter()
    last = ""
    conn = get_conn()
    try:
        while True:
            with conn.cursor() as cur:
                cur.execute("SELECT id, outcome, raw FROM call WHERE raw ? 'termination_reason' AND id > %s "
                            "ORDER BY id LIMIT %s", (last, PAGE))
                rows = cur.fetchall()
            if not rows:
                break
            last = rows[-1]["id"]
            moved = [(r["id"], r["outcome"], new) for r in rows
                     if (new := classify_execution(r["raw"])["outcome"]) != r["outcome"]]
            changes.update((old, new) for _, old, new in moved)
            if apply and moved:
                with conn.cursor() as cur:  # one statement per page (row-by-row took ~10 min for 3,600 on Neon)
                    execute_values(cur, "UPDATE call SET outcome = v.outcome::outcome, updated_at = now() "
                                        "FROM (VALUES %s) AS v(id, outcome) WHERE call.id = v.id",
                                   [(cid, new) for cid, _, new in moved], page_size=PAGE)
                conn.commit()
            else:
                conn.rollback()
    finally:
        conn.close()
    for (old, new), n in changes.most_common():
        print(f"{old:>16} -> {new:<16} {n:>7,}")
    print(f"{'applied' if apply else 'dry run'}: {sum(changes.values()):,} calls change")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
