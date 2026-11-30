"""The Demand CP dataset, straight from the Demand CRM (DEMAND_CRM_DATABASE_URL, read-only), every EVERY: one row per
CP (brokers, deleted ones left out) with the columns the Google Sheet push used to send (same names, so workflow
variable maps keep working) plus per-CP call variables `crm_*` ({{crm_rm_name}} ...). Replaces the sheet's Apps Script
(user, 2026-11-30). A knowledge base cannot hold "this CP's" data: it is one PDF every call searches.

The dataset is found by source_config.kind = SOURCE_KIND; the first run takes over the sheet's dataset (LEGACY_NAME),
renames it NAME and marks it. CPs no longer in brokers are removed (refused when brokers has under half the rows).
Definitions follow the Demand CRM: lead quality = visits.current_status; a completed visit is assisted when any of the
six on-site intent fields is filled (frontend/src/lib/analytics.js isVisitAssisted); the CP's RM = the current owner in
cp_assignments (v_broker_current_owner) -> users.name; category = brokers.activity_category; cp_status (the segment)
as the sheet script: active = 1+ visit in 30 days, lapsed = visited before, else no_visits. A follow-up is due when
next_followup_date is today or earlier on a lead that is not dead / not interested / booked / cancelled (user,
2026-11-30)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

import psycopg2
from psycopg2.extras import Json, RealDictCursor, execute_values

from .. import config
from .classify import normalize_phone
from .datasets import upsert_dataset_rows
from .ist import IST

NAME = "CP master (Demand CRM)"  # DEMAND
LEGACY_NAME = "CP master (Google Sheet)"  # the Apps Script dataset the first run takes over
SOURCE_KIND = "demand_crm_cps"
EVERY = timedelta(hours=1)
INTENT_FIELDS = ("time_spent_on_site", "society_amenity_tour", "price_discussion", "client_queries",
                 "closing_signal", "buyer_primary_concern")
CLOSED_STAGES = ("not_interested", "booking", "cancelled")
COLUMNS = ("crm_category", "crm_rm_name", "crm_visits_completed", "crm_visits_30d", "crm_last_visit_date",
           "crm_upcoming_visits", "crm_assisted_visits", "crm_unassisted_visits", "crm_hot_leads", "crm_warm_leads",
           "crm_cold_leads", "crm_lead_quality", "crm_followups_due", "crm_next_followup_date", "crm_bookings",
           "crm_last_booking_date", "crm_bookings_detail")


def _crm(sql: str) -> list[dict]:
    if not config.DEMAND_CRM_DATABASE_URL:
        raise RuntimeError("DEMAND_CRM_DATABASE_URL is not set")
    src = psycopg2.connect(config.DEMAND_CRM_DATABASE_URL, cursor_factory=RealDictCursor)
    try:
        src.set_session(readonly=True)
        with src.cursor() as cur:
            cur.execute(sql)
            return [dict(r) for r in cur.fetchall()]
    finally:
        src.close()


def _day(d) -> str:
    return f"{d:%d %b %Y}" if d else ""


def summarize(broker: dict, rm: str | None, visits: list[dict], today: date) -> dict:
    """The crm_* values of one CP (all text: they become call variables)."""
    done = [v for v in visits if (v["status"] or "").lower() == "completed"]
    assisted = sum(1 for v in done if any(str((v["intent"] or {}).get(k) or "").strip() for k in INTENT_FIELDS))
    live = [v for v in visits if (v["status"] or "").lower() != "cancelled"]
    quality = {q: sum(1 for v in live if (v["current_status"] or "").lower() == q) for q in ("hot", "warm", "cold")}
    open_leads = [v for v in live if (v["current_status"] or "").lower() != "dead"
                  and (v["current_stage"] or "").lower() not in CLOSED_STAGES and v["next_followup_date"]]
    due = [v for v in open_leads if v["next_followup_date"] <= today]
    bookings = sorted((v for v in visits if v["booking_received_date"]), key=lambda v: v["booking_received_date"])
    last_visit = max((v["visit_date"] for v in done if v["visit_date"]), default=None)
    return {
        "crm_category": broker["activity_category"] or "",
        "crm_rm_name": rm or "",
        "crm_visits_completed": str(len(done)),
        "crm_visits_30d": str(sum(1 for v in done if v["visit_date"] and v["visit_date"] >= today - timedelta(days=30))),
        "crm_last_visit_date": _day(last_visit),
        "crm_upcoming_visits": str(sum(1 for v in visits if (v["status"] or "").lower() == "upcoming")),
        "crm_assisted_visits": str(assisted),
        "crm_unassisted_visits": str(len(done) - assisted),
        "crm_hot_leads": str(quality["hot"]), "crm_warm_leads": str(quality["warm"]), "crm_cold_leads": str(quality["cold"]),
        "crm_lead_quality": ", ".join(f"{n} {q}" for q, n in quality.items() if n) or "none",
        "crm_followups_due": str(len(due)),
        "crm_next_followup_date": _day(min((v["next_followup_date"] for v in open_leads if v["next_followup_date"] >= today),
                                           default=None)),  # the next one from today on; overdue ones are crm_followups_due
        "crm_bookings": str(len(bookings)),
        "crm_last_booking_date": _day(bookings[-1]["booking_received_date"] if bookings else None),
        "crm_bookings_detail": "; ".join(
            f"{_day(v['booking_received_date'])}" + (f" ({v['society_name']})" if v["society_name"] else "") for v in bookings),
    }


def fetch() -> tuple[list[dict], dict, dict]:
    brokers = _crm("SELECT id, cp_code, name, phone, alt_phone, company, city, micro_markets, localities, societies, "
                   "societies_worked, visit_sales_managers, activity_category, dec_visits, jan_visits, feb_visits, d30_visits, "
                   "d60_visits, d90_visits, all_time_visits, added_by, created_at, updated_at FROM brokers "
                   "WHERE deleted_at IS NULL ORDER BY created_at, cp_code")
    rms = {r["broker_id"]: r["name"] for r in _crm(
        "SELECT o.broker_id, u.name FROM v_broker_current_owner o JOIN users u ON u.id = o.owner_user_id")}
    visits = defaultdict(list)
    for v in _crm("SELECT broker_id, status, visit_date, current_status, current_stage, next_followup_date, "
                  "booking_received_date, society_name, intent FROM visits WHERE broker_id IS NOT NULL"):
        visits[v["broker_id"]].append(v)
    return brokers, rms, visits


def _as_date(x):
    return x.date() if isinstance(x, datetime) else x


_SHEET_COLS = ("cp_code", "name", "city", "micro_markets", "localities", "societies", "societies_worked",
               "visit_sales_managers", "activity_category", "dec_visits", "jan_visits", "feb_visits", "d30_visits",
               "d60_visits", "d90_visits", "all_time_visits", "added_by")
HINTS = {"phone": "phone", "name": "name", "city": "city", "segment": "cp_status"}


def cp_row(b: dict) -> dict:
    """The sheet's columns for one broker (text, as a dataset row holds them)."""
    row = {k: "" if b[k] is None else str(b[k]) for k in _SHEET_COLS}
    phone = b["phone"] or ""
    d30, all_time = b["d30_visits"] or 0, b["all_time_visits"] or 0
    status = "active" if d30 >= 1 else "lapsed" if all_time > 0 else "no_visits"
    return {**row, "phone": phone, "phone_number": phone, "alt_phone": b["alt_phone"] or "",
            "company_name": b["company"] or "", "created_at": _day_iso(b["created_at"]),
            "updated_at": _day_iso(b["updated_at"]), "cp_status": status}


def _day_iso(t) -> str:
    return t.astimezone(IST).date().isoformat() if t else ""


def dataset(conn) -> dict:
    """The CP dataset: marked by SOURCE_KIND, or (first run) the sheet's one, taken over and renamed."""
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM dataset WHERE source_config->>'kind' = %s", (SOURCE_KIND,))
        found = cur.fetchall()
        if len(found) == 1:
            return found[0]
        if found:
            raise RuntimeError(f"{len(found)} datasets are marked {SOURCE_KIND}")
        cur.execute("SELECT * FROM dataset WHERE department = 'DEMAND' AND name = %s", (LEGACY_NAME,))
        found = cur.fetchall()
        if len(found) != 1:
            raise RuntimeError(f"{len(found)} DEMAND datasets are named {LEGACY_NAME!r} (need exactly 1 to take over)")
        cur.execute("UPDATE dataset SET name = %s, source = 'API', source_config = %s, "
                    "description = 'Every CP of the Demand CRM with visits, RM and bookings; synced hourly', "
                    "updated_at = now() WHERE id = %s RETURNING *", (NAME, Json({"kind": SOURCE_KIND}), found[0]["id"]))
        return cur.fetchone()


def enrich(conn, now: datetime, ds: dict | None = None) -> dict:
    """Mirror every CP of the Demand CRM into the CP dataset (the caller commits). Returns counts."""
    ds = ds or dataset(conn)
    brokers, rms, visits = fetch()
    for vs in visits.values():
        for v in vs:
            for k in ("visit_date", "next_followup_date", "booking_received_date"):
                v[k] = _as_date(v[k])
    today = now.astimezone(IST).date()
    rows = [cp_row(b) | summarize(b, rms.get(b["id"]), visits.get(b["id"], []), today) for b in brokers]
    phones = {p for p in (normalize_phone(r["phone"]) for r in rows) if p}
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM dataset_lead WHERE dataset_id = %s", (ds["id"],))
        before = cur.fetchone()["n"]
        if len(phones) < before / 2:
            raise ValueError(f"the Demand CRM gave {len(phones)} CPs with a phone, under half of the {before} rows here: "
                             "nothing changed")
        cur.execute("DELETE FROM dataset_lead WHERE dataset_id = %s AND phone <> ALL(%s)", (ds["id"], sorted(phones)))
        removed = cur.rowcount
    stats = upsert_dataset_rows(conn, ds["id"], rows, HINTS)
    return {"dataset_id": ds["id"], "cps": len(brokers), **stats, "removed": removed,
            "with_rm": sum(1 for r in rows if r["crm_rm_name"]), "followups_due": sum(1 for r in rows if r["crm_followups_due"] != "0")}
