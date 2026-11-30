"""The society list knowledge base, rebuilt daily (sync.run_kb_refresh): every master_societies row (Properties DB,
read-only) tagged [active] / [inactive], plus the societies only in the original hand-made PDF
(data/kb_societies_extra.json) also tagged [inactive] (user, 2026-11-30: not in master = not worked on), as one PDF
named FILE_NAME.

Bolna cannot update a knowledge base, so `refresh` uploads the new PDF as a new one, waits until Bolna has processed
it, switches every agent whose config points at an older FILE_NAME knowledge base (llm_config.rag_config ...
vector_ids) to it -- a full agent PUT, checked by reading the agent back: anything else that changed stops the run --
and only then deletes the older ones (and our R2 copies). A failure leaves the agents on what they had.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Callable
import re
import textwrap
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep

import psycopg2
from psycopg2.extras import RealDictCursor

from .. import config
from . import bolna, storage
from .ist import IST

FILE_NAME = "NCR_Society_Location_List.pdf"
EXTRA = Path(__file__).resolve().parent.parent / "data" / "kb_societies_extra.json"
POLL_SECONDS = 5
PROCESS_TIMEOUT = 600  # seconds Bolna gets to process the new PDF
_OPTIONS = ("chunk_size", "similarity_top_k", "overlapping")  # copied from the knowledge base being replaced
# a list's first upload (nothing to copy yet): the society list's settings
FIRST_OPTIONS = {"chunk_size": 512, "similarity_top_k": 15, "overlapping": 20}
_GENERIC = {"the", "apartment", "apartments", "society", "cghs", "and"}


def name_key(s: str) -> str:
    """Society name for matching: lower case, (notes) and punctuation dropped, generic words dropped."""
    s = re.sub(r"\([^()]*(\([^()]*\))?[^()]*\)", " ", (s or "").lower())
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in _GENERIC)


def _properties_query(sql: str) -> list[dict]:
    """A read-only query on the Properties DB."""
    if not config.PROPERTIES_DATABASE_URL:
        raise RuntimeError("PROPERTIES_DATABASE_URL is not set")
    src = psycopg2.connect(config.PROPERTIES_DATABASE_URL, cursor_factory=RealDictCursor)
    try:
        src.set_session(readonly=True)
        with src.cursor() as cur:
            cur.execute(sql)
            return [dict(r) for r in cur.fetchall()]
    finally:
        src.close()


def fetch_master() -> list[dict]:
    return _properties_query("SELECT society_name, city, micro_market, locality, active FROM master_societies")


def build_lines(master: list[dict], extras: list[dict], now: datetime) -> tuple[list[str], dict]:
    """The PDF's text: title, legend, then one paragraph per City / Micro market (as the original PDF).
    Extras whose name is now in master are dropped. Returns (lines, counts)."""
    groups: dict[tuple[str, str], list[str]] = {}
    counts = {"active": 0, "inactive": 0, "not_in_master": 0}  # not_in_master: of the inactive, those only in extras
    for m in master:
        tag = "active" if m["active"] else "inactive"
        counts[tag] += 1
        loc = f" ({m['locality'].strip()})" if (m["locality"] or "").strip() else ""
        groups.setdefault((m["city"] or "", m["micro_market"] or ""), []).append(f"{m['society_name'].strip()}{loc} [{tag}]")
    known = {name_key(m["society_name"]) for m in master}
    for e in extras:
        if name_key(e["text"]) in known:
            continue
        counts["inactive"] += 1
        counts["not_in_master"] += 1
        groups.setdefault((e["city"], e["micro_market"]), []).append(f"{e['text']} [inactive]")
    lines = [
        "NCR Society Location List (JMD Associates / Openhouse)",
        "Each line: City / Micro market: Society name (sector or locality) [status]; next society (sector) [status]; ... "
        "Use this to find a society's sector, micro market and city when an owner names it.",
        "Status: [active] = Openhouse is working in this society now; [inactive] = Openhouse is not working in this "
        "society now. A society not in this list is not one Openhouse works in.",
        f"Updated {now.astimezone(IST):%d %b %Y} from the society master: {counts['active']} active, "
        f"{counts['inactive']} inactive.",
        "",
    ]
    for (city, mm), items in sorted(groups.items(), key=lambda g: (g[0][0].lower(), g[0][1].lower())):
        lines += [f"{city} / {mm}: " + "; ".join(sorted(items, key=str.lower)), ""]
    return lines, counts


def render_pdf(lines: list[str], width: int = 110, per_page: int = 62) -> bytes:
    """A plain-text PDF (A4, Helvetica 9 pt, WinAnsi) that text extractors read line by line. ponytail: no layout
    library -- long lines wrap by character count (Helvetica averages well under 110 characters per 515 pt)."""
    rows = []
    for line in lines:
        rows += textwrap.wrap(line, width, subsequent_indent="  ") or [""]
    pages = [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]

    def esc(s: str) -> bytes:
        return s.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for page in pages:
        body = b"BT /F1 9 Tf 12 TL 40 802 Td " + b" ".join(b"(" + esc(r) + b") Tj T*" for r in page) + b" ET"
        objs.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                    b"/Contents %d 0 R >>" % len(objs))
        kids.append(len(objs))
    objs[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def _vector_id_lists(o) -> list[list]:
    """Every `vector_ids` list inside an agent config (llm_config.rag_config.vector_store.provider_config...)."""
    found = []
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "vector_ids" and isinstance(v, list):
                found.append(v)
            else:
                found += _vector_id_lists(v)
    elif isinstance(o, list):
        for v in o:
            found += _vector_id_lists(v)
    return found


def agents_by_vector() -> dict[str, list[dict]]:
    """vector_id -> the agents whose config points at it ([{id, name}]), read from every agent's config (Bolna's
    own agent_count on a knowledge base misses these)."""
    out: dict[str, list[dict]] = {}
    for a in bolna.list_agents():
        full = bolna.get_agent(a["id"])
        for v in {v for ids in _vector_id_lists(full) for v in ids}:
            out.setdefault(v, []).append({"id": a["id"], "name": full.get("agent_name") or a["id"]})
    return out


def agents_using(vector_ids: set[str]) -> list[dict]:
    """Agents whose config points at any of `vector_ids`: [{id, name}]."""
    by = agents_by_vector()
    return list({a["id"]: a for v in vector_ids for a in by.get(v, [])}.values())


def _diff(a, b, path="") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in _diff(a.get(k), b.get(k), f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diff(x, y, f"{path}[{i}]")]
    return [] if a == b else [path or "."]


def _comparable(agent: dict) -> dict:
    a = copy.deepcopy(agent)
    a.pop("updated_at", None)
    return a


def switch_agent(agent_id: str, old: set[str], new: str, attach: bool = False) -> str:
    """Point one agent's knowledge base lists from `old` vector ids to `new` (a full PUT, as the prompt editor), then
    read it back: anything else that changed raises. With `attach`, `new` is added to the agent's first vector_ids
    list when it had none of `old` (raises when the agent has no knowledge-base slot). Returns the agent's name."""
    before = bolna.get_agent(agent_id)
    want = copy.deepcopy(before)
    lists = _vector_id_lists(want)
    for ids in lists:
        ids[:] = list(dict.fromkeys(new if v in old else v for v in ids))
    if attach and not any(new in ids for ids in lists):
        if not lists:
            raise RuntimeError(f"agent {before.get('agent_name') or agent_id} has no knowledge-base slot "
                               "(llm_config.rag_config.vector_store.provider_config.vector_ids)")
        lists[0].append(new)
    bolna.update_agent(agent_id, want)
    after = bolna.get_agent(agent_id)
    changed = _diff(_comparable(want), _comparable(after))
    name = before.get("agent_name") or agent_id
    if changed:
        raise RuntimeError(f"agent {name}: switching the knowledge base also changed {', '.join(changed[:8])} -- "
                           "stopped; the old knowledge base is kept")
    return name


def wait_processed(rag_id: str) -> dict:
    deadline = monotonic() + PROCESS_TIMEOUT
    while True:
        kb = bolna.get_knowledgebase(rag_id)
        if kb.get("status") == "processed":
            return kb
        if kb.get("status") not in ("processing", None) or monotonic() > deadline:
            raise RuntimeError(f"Bolna did not process the new knowledge base {rag_id} (status {kb.get('status')!r})")
        sleep(POLL_SECONDS)


def refresh(now: datetime) -> dict:
    """The society list: refresh_list(SPECS['societies'], now)."""
    return refresh_list(SPECS["societies"], now)


def refresh_list(spec: "KbSpec", now: datetime) -> dict:
    """Build `spec`'s PDF, upload it as a new knowledge base, switch every agent that used an older one (same file
    name), attach it to `spec.agents`, then delete the older ones. Returns {rag_id, vector_id, counts, agents,
    deleted, kept, pdf_bytes}; raises on any failure (the agents then stay where they were)."""
    old = [k for k in bolna.list_knowledgebases() if k.get("file_name") == spec.file_name]
    if not old and not spec.agents:
        raise RuntimeError(f"no {spec.file_name} knowledge base in Bolna to replace")
    if spec.agents:
        known = {a["id"] for a in bolna.list_agents()}
        missing = [a for a in spec.agents if a not in known]
        if missing:
            raise RuntimeError(f"target agent(s) not in Bolna: {', '.join(missing)}")
    if old:
        model = max(old, key=lambda k: k.get("created_at") or "")
        fields = {k: int(model[k]) for k in _OPTIONS if model.get(k) is not None}
        if model.get("language_support"):
            fields["language_support"] = model["language_support"]
    else:
        fields = dict(FIRST_OPTIONS)
    lines, counts = spec.build(now)
    pdf = render_pdf(lines)
    created = bolna.create_knowledgebase(fields, (spec.file_name, pdf))
    kb = wait_processed(created["rag_id"])
    if storage.storage_enabled():
        storage.save_kb_pdf(kb["rag_id"], pdf)
    old_ids = {k["vector_id"] for k in old if k.get("vector_id")}
    targets = {a["id"]: False for a in agents_using(old_ids)} if old_ids else {}
    targets.update({a: True for a in spec.agents})
    agents = [switch_agent(a, old_ids, kb["vector_id"], attach) for a, attach in targets.items()]
    still = [a["name"] for a in agents_using(old_ids)] if old_ids else []
    deleted, kept = [], []
    for k in old:
        if still:
            kept.append(k["rag_id"])
            continue
        bolna.delete_knowledgebase(k["rag_id"])
        if storage.storage_enabled():
            storage.delete_kb_pdf(k["rag_id"])
        deleted.append(k["rag_id"])
    if still:
        raise RuntimeError(f"agents still on the old knowledge base after the switch: {', '.join(sorted(still))}")
    return {"rag_id": kb["rag_id"], "vector_id": kb["vector_id"], "counts": counts, "agents": agents,
            "deleted": deleted, "kept": kept, "pdf_bytes": len(pdf)}


# ---------------------------------------------------------------- supply list (Supply Closure Tracker's properties)

# Stage / status exactly as the Supply Closure Tracker computes them (supply-dashboard/public/helpers.js getStage /
# getStatus, its source of truth); the columns are its `properties` table in the same Properties DB.
_STAGES = (("listing_submitted_at", "Listed"), ("final_submitted_at", "Key Handover"),
           ("cp_bill_submitted_at", "AMA Signed"), ("pending_request_submitted_at", "AMA Signed"),
           ("ama_submitted_at", "AMA Req"), ("token_deal_submitted_at", "Token Transferred"),
           ("token_submitted_at", "Token Requested"), ("visit_submitted_at", "Visit Completed"),
           ("schedule_submitted_at", "Visit Scheduled"))
_NONE = "—"
_RANK = {_NONE: 0, "Visit Scheduled": 1, "Visit Completed": 2, "Followup": 3, "Future Prospect": 3,
         "Negotiation": 4, "Token Requested": 5, "Token Transferred": 6, "AMA Req": 7, "AMA Signed": 9,
         "Key Handover": 10, "Listed": 11}
_TERMINAL = ("Dead - Legal", "Dead - Sold", "Dead - Not Interested", "Cancelled Post Token", "Duplicacy",
             "OH Rejected", "Seller Rejected")
SUPPLY_STATUSES = ("AMA Signed", "Key Handover", "Listed")  # flats closed with Openhouse (user, 2026-11-30)


def supply_status(p: dict) -> str:
    if p["is_dead"]:
        return "Visit Cancelled"
    auto = "Cancelled Post Token" if p["is_token_refunded"] else next((st for col, st in _STAGES if p[col]), _NONE)
    manual = p["status_override"] or ""
    if "Cancelled Post Token" in (auto, manual):
        return "Cancelled Post Token"
    if not manual:
        return auto
    if manual in _TERMINAL:
        return manual
    return manual if _RANK.get(manual, 0) >= _RANK.get(auto, 0) else auto


def fetch_supply() -> list[dict]:
    cols = ", ".join(c for c, _ in _STAGES)
    return _properties_query(
        f"SELECT uid, city, society_name, tower_no, unit_no, created_at, replicated, is_dead, is_token_refunded, "
        f"status_override, {cols} FROM properties")


def build_supply_lines(rows: list[dict], now: datetime) -> tuple[list[str], dict]:
    """Rows marked replicated are skipped; per flat (society + tower + unit) the newest lead wins; only flats whose
    status is in SUPPLY_STATUSES are listed, one paragraph per City / Society."""
    newest: dict[tuple, dict] = {}
    for r in rows:
        if r["replicated"]:
            continue
        unit = (r["unit_no"] or "").strip().lower()
        key = ((r["society_name"] or "").strip().lower(), (r["tower_no"] or "").strip().lower(), unit or r["uid"])
        if key not in newest or (r["created_at"] or now) > (newest[key]["created_at"] or now):
            newest[key] = r
    groups: dict[tuple[str, str], list[str]] = {}
    counts = {s: 0 for s in SUPPLY_STATUSES}
    for r in newest.values():
        st = supply_status(r)
        if st not in SUPPLY_STATUSES:
            continue
        counts[st] += 1
        tower, unit = (r["tower_no"] or "").strip(), (r["unit_no"] or "").strip()
        flat = ", ".join(x for x in (f"Tower {tower}" if tower else "", f"Unit {unit}" if unit else "unit not recorded") if x)
        groups.setdefault(((r["city"] or "").strip(), (r["society_name"] or "").strip()), []).append(f"{flat} [{st}]")
    lines = [
        "Openhouse Supply Flats (closed with Openhouse)",
        "Each line: City / Society: Tower, Unit [status]; next flat ... Use this to know whether a flat an owner "
        "mentions is already with Openhouse.",
        "Status: [AMA Signed] = the owner has signed Openhouse's agreement; [Key Handover] = Openhouse holds the keys; "
        "[Listed] = Openhouse has listed the flat for sale. A flat not in this list is not with Openhouse.",
        f"Updated {now.astimezone(IST):%d %b %Y %H:%M} IST: " + ", ".join(f"{counts[s]} {s}" for s in SUPPLY_STATUSES) + ".",
        "",
    ]
    for (city, soc), items in sorted(groups.items(), key=lambda g: (g[0][0].lower(), g[0][1].lower())):
        lines += [f"{city} / {soc}: " + "; ".join(sorted(items, key=str.lower)), ""]
    return lines, counts


# ---------------------------------------------------------------- the lists

@dataclass(frozen=True)
class KbSpec:
    key: str
    title: str
    file_name: str
    build: Callable[[datetime], tuple[list[str], dict]]
    agents: tuple[str, ...] = ()  # Bolna agent ids that must use this list (attached when missing)
    every_hours: int | None = None  # None = daily from 03:00 IST


SPECS: dict[str, KbSpec] = {
    "societies": KbSpec("societies", "Society list", FILE_NAME,
                        lambda now: build_lines(fetch_master(), json.loads(EXTRA.read_text())["societies"], now)),
    "supply": KbSpec("supply", "Supply flats", "Openhouse_Supply_Flats.pdf",
                     lambda now: build_supply_lines(fetch_supply(), now),
                     agents=("8a0211b0-1979-4d80-824e-6e0ced2b8067",   # JMD Seller Qualification
                             "9be784d2-354f-4326-a394-2db6165dbec6",   # JMD Seller - WhatsApp Form Follow-up
                             "9e0be14d-22d6-459e-9dd3-793b13a8cb88",   # Openhouse Meta Supply Agent
                             "8ef0b633-feee-40e0-8405-34211896d449"),  # Openhouse Home Loan - Pre-sanction
                     every_hours=4),
}
