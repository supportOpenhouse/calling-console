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
_GENERIC = {"the", "apartment", "apartments", "society", "cghs", "and"}


def name_key(s: str) -> str:
    """Society name for matching: lower case, (notes) and punctuation dropped, generic words dropped."""
    s = re.sub(r"\([^()]*(\([^()]*\))?[^()]*\)", " ", (s or "").lower())
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in _GENERIC)


def fetch_master() -> list[dict]:
    if not config.PROPERTIES_DATABASE_URL:
        raise RuntimeError("PROPERTIES_DATABASE_URL is not set")
    src = psycopg2.connect(config.PROPERTIES_DATABASE_URL, cursor_factory=RealDictCursor)
    try:
        src.set_session(readonly=True)
        with src.cursor() as cur:
            cur.execute("SELECT society_name, city, micro_market, locality, active FROM master_societies")
            return [dict(r) for r in cur.fetchall()]
    finally:
        src.close()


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


def switch_agent(agent_id: str, old: set[str], new: str) -> str:
    """Point one agent's knowledge base lists from `old` vector ids to `new` (a full PUT, as the prompt editor), then
    read it back: anything else that changed raises. Returns the agent's name."""
    before = bolna.get_agent(agent_id)
    want = copy.deepcopy(before)
    for ids in _vector_id_lists(want):
        ids[:] = list(dict.fromkeys(new if v in old else v for v in ids))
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
    """Build, upload, switch the agents, delete the older ones. Returns {rag_id, vector_id, societies, agents,
    deleted, kept}; raises on any failure (the agents then stay where they were)."""
    old = [k for k in bolna.list_knowledgebases() if k.get("file_name") == FILE_NAME]
    if not old:
        raise RuntimeError(f"no {FILE_NAME} knowledge base in Bolna to replace")
    model = max(old, key=lambda k: k.get("created_at") or "")
    fields = {k: int(model[k]) for k in _OPTIONS if model.get(k) is not None}
    if model.get("language_support"):
        fields["language_support"] = model["language_support"]
    lines, counts = build_lines(fetch_master(), json.loads(EXTRA.read_text())["societies"], now)
    pdf = render_pdf(lines)
    created = bolna.create_knowledgebase(fields, (FILE_NAME, pdf))
    kb = wait_processed(created["rag_id"])
    if storage.storage_enabled():
        storage.save_kb_pdf(kb["rag_id"], pdf)
    old_ids = {k["vector_id"] for k in old if k.get("vector_id")}
    agents = [switch_agent(a["id"], old_ids, kb["vector_id"]) for a in agents_using(old_ids)]
    still = [a["name"] for a in agents_using(old_ids)]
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
    return {"rag_id": kb["rag_id"], "vector_id": kb["vector_id"], "societies": counts, "agents": agents,
            "deleted": deleted, "kept": kept, "pdf_bytes": len(pdf)}
