from datetime import date, datetime, timedelta, timezone

from psycopg2.extras import Json

from .. import config
from ..services import cp_enrich as ce
from ..services import sync
from ..services.datasets import upsert_dataset_rows
from ..services.settings_store import get_setting
from .factories import make_dataset

TODAY = date(2026, 11, 30)
NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)


def visit(status="completed", days_ago=5, quality="cold", stage="avfu", followup=None, booked=None, society=None, intent=None):
    return {"status": status, "visit_date": TODAY - timedelta(days=days_ago), "current_status": quality,
            "current_stage": stage, "next_followup_date": followup, "booking_received_date": booked,
            "society_name": society, "intent": intent or {}}


def test_summarize_follows_the_demand_crm_definitions():
    vs = [visit(days_ago=3, quality="hot", intent={"price_discussion": "Yes"}),          # assisted
          visit(days_ago=40, quality="warm", followup=TODAY - timedelta(days=2)),       # follow-up due
          visit(days_ago=10, quality="dead", followup=TODAY - timedelta(days=1)),       # dead: not due
          visit(days_ago=12, stage="booking", followup=TODAY - timedelta(days=1),       # booked: not due
                booked=date(2026, 10, 28), society="Godrej Aria"),
          visit(days_ago=1, followup=TODAY + timedelta(days=3)),                         # next follow-up
          visit(status="upcoming", days_ago=-2),
          visit(status="cancelled", quality="hot")]                                      # cancelled: not counted
    s = ce.summarize({"activity_category": "D30_active"}, "Ankit Sharma", vs, TODAY)
    assert (s["crm_category"], s["crm_rm_name"], s["crm_visits_completed"], s["crm_visits_30d"]) == ("D30_active", "Ankit Sharma", "5", "4")
    assert (s["crm_assisted_visits"], s["crm_unassisted_visits"], s["crm_upcoming_visits"]) == ("1", "4", "1")
    assert s["crm_lead_quality"] == "1 hot, 1 warm, 3 cold" and s["crm_last_visit_date"] == "29 Nov 2026"
    assert (s["crm_followups_due"], s["crm_next_followup_date"]) == ("1", "03 Dec 2026")
    assert (s["crm_bookings"], s["crm_last_booking_date"], s["crm_bookings_detail"]) == ("1", "28 Oct 2026", "28 Oct 2026 (Godrej Aria)")


def broker(i, phone, code=None, d30=0, all_time=0, **kw):
    t = datetime(2026, 6, 14, 5, 0, tzinfo=timezone.utc)
    return {"id": i, "cp_code": code or f"CP{i}", "name": f"CP {i}", "phone": phone, "alt_phone": None, "company": "Firm",
            "city": "Noida", "micro_markets": "Central Noida", "localities": None, "societies": "", "societies_worked": "",
            "visit_sales_managers": "", "activity_category": "Dormant", "dec_visits": 0, "jan_visits": 0, "feb_visits": 0,
            "d30_visits": d30, "d60_visits": d30, "d90_visits": d30, "all_time_visits": all_time, "added_by": "Saket",
            "created_at": t, "updated_at": t, **kw}


def _sheet_dataset(conn, phones=("9810000001", "9810000009")):
    ds = make_dataset(conn)
    with conn.cursor() as cur:
        cur.execute("UPDATE dataset SET department = 'DEMAND', name = %s, columns = %s WHERE id = %s",
                    (ce.LEGACY_NAME, Json(["id", "cp_code", "phone"]), ds["id"]))
    upsert_dataset_rows(conn, ds["id"], [{"id": "1", "phone": p, "cp_code": "x"} for p in phones], {"phone": "phone"})
    conn.commit()
    return ds


def _data(conn, ds_id):
    with conn.cursor() as cur:
        cur.execute("SELECT phone, segment, data FROM dataset_lead WHERE dataset_id = %s ORDER BY phone", (ds_id,))
        return {r["phone"]: r for r in cur.fetchall()}


def test_first_run_takes_over_the_sheet_dataset_and_mirrors_the_crm(conn, monkeypatch):
    old = _sheet_dataset(conn)
    brokers = [broker(1, "98100 00001", d30=2, all_time=5, activity_category="D30_active"),
               broker(2, "9810000002", all_time=3), broker(3, None)]
    monkeypatch.setattr(ce, "fetch", lambda: (brokers, {1: "Neha"}, {1: [visit()]}))
    r = ce.enrich(conn, NOW)
    conn.commit()
    assert r["dataset_id"] == old["id"] and (r["cps"], r["added"], r["updated"], r["invalid"], r["removed"]) == (3, 1, 1, 1, 1)
    ds = ce.dataset(conn)
    assert (ds["id"], ds["name"], ds["source"], ds["source_config"]) == (old["id"], ce.NAME, "API", {"kind": ce.SOURCE_KIND})
    rows = _data(conn, old["id"])
    assert set(rows) == {"+919810000001", "+919810000002"}  # 9810000009 left the CRM; broker 3 has no phone
    one = rows["+919810000001"]
    assert one["segment"] == "active" and rows["+919810000002"]["segment"] == "lapsed"
    assert {k: one["data"][k] for k in ("cp_code", "company_name", "d30_visits", "cp_status", "created_at", "crm_rm_name", "crm_category")} == {
        "cp_code": "CP1", "company_name": "Firm", "d30_visits": "2", "cp_status": "active", "created_at": "2026-06-14",
        "crm_rm_name": "Neha", "crm_category": "D30_active"}
    assert "id" not in one["data"]  # the sheet's own row id is gone


def test_refuses_when_the_crm_gives_under_half_the_cps(conn, monkeypatch):
    _sheet_dataset(conn, phones=("9810000001", "9810000002", "9810000003", "9810000004", "9810000005"))
    monkeypatch.setattr(ce, "fetch", lambda: ([broker(1, "9810000001"), broker(2, "9810000002")], {}, {}))
    import pytest
    with pytest.raises(ValueError, match="under half"):
        ce.enrich(conn, NOW)


def test_pull_again_runs_the_crm_sync(client, conn, monkeypatch):
    from .conftest import auth_headers
    from .factories import make_user
    old = _sheet_dataset(conn)
    with conn.cursor() as cur:
        cur.execute("UPDATE dataset SET source = 'API', source_config = %s WHERE id = %s", (Json({"kind": ce.SOURCE_KIND}), old["id"]))
    owner = make_user(conn, role="ADMIN", vertical="BOTH")
    conn.commit()
    monkeypatch.setattr(ce, "fetch", lambda: ([broker(1, "9810000001"), broker(2, "9810000009")], {}, {}))
    r = client.post(f"/api/datasets/{old['id']}/pull", headers=auth_headers(owner))
    assert r.status_code == 200 and r.json["cps"] == 2 and r.json["updated"] == 2


def test_run_cp_enrich_hourly(conn, monkeypatch):
    monkeypatch.setattr(config, "DEMAND_CRM_DATABASE_URL", "postgresql://crm")
    runs = []
    monkeypatch.setattr(ce, "enrich", lambda c, now: runs.append(now) or {"rows": 1})
    clock = [NOW]
    monkeypatch.setattr(sync, "_utcnow", lambda: clock[0])
    assert sync.run_cp_enrich()["rows"] == 1  # no manual first run: it only writes this database
    clock[0] = NOW + timedelta(minutes=59)
    assert sync.run_cp_enrich() is None
    clock[0] = NOW + timedelta(hours=1)
    assert sync.run_cp_enrich() and len(runs) == 2
    monkeypatch.setattr(ce, "enrich", lambda c, now: (_ for _ in ()).throw(RuntimeError("CRM down")))
    clock[0] = NOW + timedelta(hours=2)
    assert sync.run_cp_enrich()["error"] == "CRM down" and get_setting(conn, sync.CP_ENRICH)["error"] == "CRM down"
    monkeypatch.setattr(config, "DEMAND_CRM_DATABASE_URL", "")
    assert sync.run_cp_enrich() is None
