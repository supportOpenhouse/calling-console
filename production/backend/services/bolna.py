"""Server-side Bolna API client (ported from the old lib/bolna.ts)."""
from __future__ import annotations

import copy
import csv
import io
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .. import config

TIMEOUT = 30
# Bolna rate limits (500/min on executions, agent and /call; 1,000/min elsewhere, per organisation): a 429 means it
# did nothing, so the request is retried (docs: back off and retry; /call's 429 gives retry_after_seconds).
RETRIES_ON_429 = 2

# Fields Bolna rejects on PUT.
READONLY_AGENT_FIELDS = [
    "id", "agent_id", "created_at", "updated_at", "created_by", "parent_agent_id", "source_agent_id",
    "agent_status", "creation_source", "restricted", "ingest_lookup_key", "agent_prompts", "dispositions",
    "inbound_phone_number", "ingest_source_config",
]


class BolnaError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"Bolna {status}: {str(body)[:300]}")
        self.status = status
        self.body = body


def _req(method: str, path: str, *, json=None, data=None, files=None):
    key = config.BOLNA_API_KEY
    if not key:
        raise RuntimeError("BOLNA_API_KEY is not set")
    url = config.BOLNA_BASE_URL.rstrip("/") + path
    for attempt in range(RETRIES_ON_429 + 1):
        res = requests.request(
            method, url, headers={"Authorization": f"Bearer {key}"},
            json=json, data=data, files=files, timeout=TIMEOUT,
        )
        if res.status_code != 429 or attempt == RETRIES_ON_429:
            break
        try:
            wait = float(res.json().get("retry_after_seconds") or 0)
        except (ValueError, AttributeError):
            wait = 0
        time.sleep(min(wait or 2 ** attempt, 10))  # ponytail: capped at 10 s so the sync lock isn't held long
    if not 200 <= res.status_code < 300:
        raise BolnaError(res.status_code, res.text)
    try:
        return res.json()
    except ValueError:
        raise BolnaError(res.status_code, res.text) from None


def list_agents() -> list[dict]:
    return _req("GET", "/v2/agent/all")


def get_user() -> dict:
    """GET /user/me: the account, incl. `wallet` (cents, see services/budget.py) and `concurrency`."""
    return _req("GET", "/user/me")


def get_agent(agent_id: str) -> dict:
    return _req("GET", f"/v2/agent/{agent_id}")


def update_agent(agent_id: str, agent: dict, system_prompt: str | None = None) -> dict:
    cfg = copy.deepcopy(agent)
    for k in READONLY_AGENT_FIELDS:
        cfg.pop(k, None)
    prompt = system_prompt if system_prompt is not None else (
        ((agent.get("agent_prompts") or {}).get("task_1") or {}).get("system_prompt") or ""
    )
    try:
        cfg["tasks"][0]["tools_config"]["llm_agent"]["llm_config"]["prompt"] = prompt
    except (KeyError, IndexError, TypeError):
        pass  # shape differs; Bolna takes agent_prompts anyway
    return _req("PUT", f"/v2/agent/{agent_id}", json={
        "agent_config": cfg, "agent_prompts": {"task_1": {"system_prompt": prompt}},
    })


def clean_agent_config(agent: dict) -> dict:
    """An agent as GET returns it -> an agent_config Bolna accepts on PUT / create (READONLY_AGENT_FIELDS dropped)."""
    cfg = copy.deepcopy(agent)
    for k in READONLY_AGENT_FIELDS:
        cfg.pop(k, None)
    return cfg


def create_agent(agent_config: dict, agent_prompts: dict) -> dict:
    return _req("POST", "/v2/agent", json={"agent_config": agent_config, "agent_prompts": agent_prompts})


def put_agent(agent_id: str, agent_config: dict, agent_prompts: dict) -> dict:
    """PUT /v2/agent/{id}: replaces the whole configuration, tasks and prompts."""
    return _req("PUT", f"/v2/agent/{agent_id}", json={"agent_config": agent_config, "agent_prompts": agent_prompts})


def patch_agent(agent_id: str, body: dict) -> dict:
    """PATCH /v2/agent/{id}: only the attributes sent change (see PATCH_AGENT_FIELDS)."""
    return _req("PATCH", f"/v2/agent/{agent_id}", json=body)


# agent_config attributes PATCH /v2/agent/{id} accepts (plus top-level agent_prompts)
PATCH_AGENT_FIELDS = ("agent_name", "agent_welcome_message", "webhook_url", "synthesizer", "ingest_source_config",
                      "telephony_provider", "calling_guardrails", "call_summary_enabled")
TELEPHONY_PROVIDERS = ("twilio", "plivo", "exotel", "vobiz", "trunk", "sip-trunk", "default")


def stop_agent_calls(agent_id: str) -> dict:
    return _req("POST", f"/v2/agent/{agent_id}/stop")


def pronunciation_status(agent_id: str) -> dict:
    return _req("GET", f"/v2/agent/{agent_id}/pronunciation-dictionary-status")


def list_agent_versions(agent_id: str, page: int, page_size: int) -> dict:
    return _req("GET", f"/v2/agent/{agent_id}/versions?page_number={page}&page_size={page_size}")


def save_agent_version(agent_id: str, body: dict) -> dict:
    """body: agent_config, agent_prompts, optional version_name, tags. The live agent does not change."""
    return _req("POST", f"/v2/agent/{agent_id}/versions", json=body)


def get_agent_version(agent_id: str, version_id: str) -> dict:
    return _req("GET", f"/v2/agent/{agent_id}/versions/{version_id}")


def update_agent_version(agent_id: str, version_id: str, agent_config: dict, agent_prompts: dict) -> dict:
    return _req("PUT", f"/v2/agent/{agent_id}/versions/{version_id}",
                json={"agent_config": agent_config, "agent_prompts": agent_prompts})


def patch_agent_version(agent_id: str, version_id: str, body: dict) -> dict:
    return _req("PATCH", f"/v2/agent/{agent_id}/versions/{version_id}", json=body)


def delete_agent_version(agent_id: str, version_id: str) -> dict:
    return _req("DELETE", f"/v2/agent/{agent_id}/versions/{version_id}")


def set_current_agent_version(agent_id: str, version_id: str) -> dict:
    return _req("POST", f"/v2/agent/{agent_id}/versions/{version_id}/set_current")


def agent_template_variables(agent: dict) -> list[str]:
    text = "\n".join([
        agent.get("agent_welcome_message") or "",
        ((agent.get("agent_prompts") or {}).get("task_1") or {}).get("system_prompt") or "",
    ])
    return list(dict.fromkeys(re.findall(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", text)))


def list_knowledgebases() -> list[dict]:
    return _req("GET", "/knowledgebase/all")


def get_knowledgebase(rag_id: str) -> dict:
    return _req("GET", f"/knowledgebase/{rag_id}")


def create_knowledgebase(fields: dict, pdf: tuple[str, bytes] | None = None) -> dict:
    """POST /knowledgebase as multipart/form-data: `fields` (url, chunk_size, similarity_top_k, overlapping,
    language_support -- whichever are set) and/or a PDF as (filename, bytes). Every part goes in `files`, so the body
    is multipart even without a file."""
    parts = {k: (None, str(v)) for k, v in fields.items()}
    if pdf:
        parts["file"] = (pdf[0], pdf[1], "application/pdf")
    return _req("POST", "/knowledgebase", files=parts)


def delete_knowledgebase(rag_id: str) -> dict:
    return _req("DELETE", f"/knowledgebase/{rag_id}")


EXECUTIONS_MAX_RANGE = timedelta(days=7)


def _utc_ms(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def list_agent_executions(agent_id: str, page: int, page_size: int, *, since: datetime, until: datetime,
                          batch_id: str | None = None, status: str | None = None) -> tuple[list[dict], bool]:
    """One page of the agent's executions created in [since, until] (both inclusive, at most 7 days apart).

    Bolna requires the range: without from/to it answers with an arbitrary subset (1 Dec 2026: 7,800 of JMD's 60k+).
    Inside a range the order is "by last run", not created_at, so callers page a range to its end. With `status`
    (one value), the page is newest-updated first (checked live 1 Dec 2026): sync_active_batches reads a running
    batch's changes that way. `batch_id` narrows to one batch."""
    if until - since > EXECUTIONS_MAX_RANGE:
        raise ValueError(f"executions range over 7 days: {since} - {until}")
    extra = (f"&batch_id={batch_id}" if batch_id else "") + (f"&status={status}" if status else "")
    r = _req("GET", f"/v2/agent/{agent_id}/executions?page_number={page}&page_size={page_size}"
                    f"&from={_utc_ms(since)}&to={_utc_ms(until)}{extra}")
    if isinstance(r, list):
        return r, len(r) == page_size
    data = r.get("data") or []
    has_more = r.get("has_more")
    return data, (len(data) == page_size) if has_more is None else bool(has_more)


def get_batch(batch_id: str) -> dict:
    return _req("GET", f"/batches/{batch_id}")


def create_batch(agent_id: str, from_number: str, csv_text: str, filename: str = "contacts.csv") -> dict:
    return _req("POST", "/batches",
                # the spec's field is a list: requests sends it as a repeated form field
                data={"agent_id": agent_id, "from_phone_numbers": [from_number]},
                files={"file": (filename, csv_text, "text/csv")})


def schedule_batch(batch_id: str, when: datetime) -> dict:
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    iso = when.isoformat(timespec="milliseconds")  # numeric offset: Bolna answers a "Z" suffix with HTTP 500
    return _req("POST", f"/batches/{batch_id}/schedule", data={"scheduled_at": iso})


def stop_batch(batch_id: str) -> dict:
    return _req("POST", f"/batches/{batch_id}/stop")


def place_call(agent_id: str, to: str, from_number: str, user_data: dict) -> dict:
    return _req("POST", "/call", json={
        "agent_id": agent_id, "recipient_phone_number": to,
        "from_phone_number": from_number, "user_data": user_data,
    })


def list_phone_numbers() -> list[dict]:
    return _req("GET", "/phone-numbers/all")


def build_batch_csv(rows: list[dict], variables: list[str]) -> str:
    """contact_number first, then one column per template variable."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["contact_number", *variables])
    for r in rows:
        w.writerow([r["phone"], *[(r.get("variables") or {}).get(v) or "" for v in variables]])
    return buf.getvalue().rstrip("\n")
