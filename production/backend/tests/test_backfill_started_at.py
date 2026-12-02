from datetime import datetime, timezone

from psycopg2.extras import Json

from ..scripts import backfill_started_at
from .factories import make_agent, make_call, make_campaign, make_dataset, make_lead

OLD = datetime(2026, 12, 2, 6, 38, 16, tzinfo=timezone.utc)  # batch upload (created_at)
NEW = datetime(2026, 12, 2, 6, 56, 3, tzinfo=timezone.utc)   # dialling began (initiated_at)


def _one(conn, sql, *p):
    with conn.cursor() as cur:
        cur.execute(sql, p)
        return cur.fetchone()


def test_backfill_redates_call_lead_and_dataset_row(conn, capsys):
    ds = make_dataset(conn, rows=[{"phone": "+919810000001"}, {"phone": "+919810000002"}])
    row = _one(conn, "SELECT id FROM dataset_lead WHERE dataset_id = %s AND phone = %s", ds["id"], "+919810000001")
    camp = make_campaign(conn, agent=make_agent(conn))
    lead = make_lead(conn, camp, phone="+919810000001", last_call_at=OLD, dataset_lead_id=row["id"])
    call = make_call(conn, phone="+919810000001", started_at=OLD, campaign=camp, lead=lead)
    never = make_call(conn, phone="+919810000002", started_at=OLD, status="stopped", outcome="UNKNOWN", campaign=camp)
    with conn.cursor() as cur:
        cur.execute("UPDATE call SET raw = %s WHERE id = %s", (Json({"initiated_at": "2026-12-02T06:56:03"}), call["id"]))
        cur.execute("UPDATE call SET raw = %s WHERE id = %s", (Json({"initiated_at": None}), never["id"]))
        cur.execute("UPDATE dataset_lead SET last_called_at = %s WHERE dataset_id = %s", (OLD, ds["id"]))
    conn.commit()

    backfill_started_at.main([])  # dry run writes nothing
    assert _one(conn, "SELECT started_at FROM call WHERE id = %s", call["id"])["started_at"] == OLD
    assert "dry run: 1 calls, 1 leads, 1 dataset rows" in capsys.readouterr().out

    backfill_started_at.main(["--apply"])
    assert _one(conn, "SELECT started_at FROM call WHERE id = %s", call["id"])["started_at"] == NEW
    assert _one(conn, "SELECT last_call_at FROM lead WHERE id = %s", lead["id"])["last_call_at"] == NEW
    assert _one(conn, "SELECT last_called_at FROM dataset_lead WHERE id = %s", row["id"])["last_called_at"] == NEW
    other = _one(conn, "SELECT last_called_at FROM dataset_lead WHERE dataset_id = %s AND phone = %s",
                 ds["id"], "+919810000002")
    assert other["last_called_at"] == OLD  # never dialled: untouched
    capsys.readouterr()
    backfill_started_at.main(["--apply"])  # idempotent
    assert "applied: 0 calls, 0 leads, 0 dataset rows" in capsys.readouterr().out
