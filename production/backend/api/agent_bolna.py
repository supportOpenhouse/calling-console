"""Every Bolna agent v2 endpoint except delete agent (https://www.bolna.ai/docs/api-reference/agent/v2/overview):
create, the full configuration (get / PUT), partial edits (PATCH), stop queued calls, pronunciation status and
versions (list, save, get, update, rename / tags, delete, make live). Owners only, every write audited; the local
agent table is re-synced after a change to the live agent."""
from __future__ import annotations

import re

from flask import Blueprint, g, jsonify, request

from ..db import get_conn
from ..services import bolna, rbac
from ..services import sync as sync_svc
from ..services.audit import audit
from ..services.errors import bad_request, not_found
from .auth import require_auth

bp = Blueprint("agent_bolna", __name__, url_prefix="/api")
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _owner():
    rbac.require(g.user, "owner", "SUPPLY")


def _bolna_id(conn, agent_id: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT bolna_agent_id FROM agent WHERE id = %s", (agent_id,))
        row = cur.fetchone()
    if not row:
        raise not_found()
    return row["bolna_agent_id"]


def _version(version_id: str) -> str:
    if not _UUID.fullmatch(version_id):
        raise bad_request("not a version id")
    return version_id


def _full_body(body) -> tuple[dict, dict]:
    """{agent_config, agent_prompts} as Bolna requires them for create / PUT / versions."""
    if not isinstance(body, dict):
        raise bad_request("body must be {agent_config, agent_prompts}")
    cfg, prompts = body.get("agent_config"), body.get("agent_prompts")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("agent_name"), str) or not cfg["agent_name"].strip():
        raise bad_request("agent_config.agent_name is required")
    if not isinstance(cfg.get("tasks"), list) or not cfg["tasks"]:
        raise bad_request("agent_config.tasks needs at least one task")
    if not isinstance(prompts, dict) or not prompts or not all(
            isinstance(v, dict) and isinstance(v.get("system_prompt"), str) for v in prompts.values()):
        raise bad_request("agent_prompts needs task_1 … with a system_prompt each")
    return bolna.clean_agent_config(cfg), prompts


def _write(action: str, agent_id: str | None, meta: dict, resync: bool) -> None:
    conn = get_conn()
    try:
        audit(conn, g.user["id"], action, "agent", agent_id, meta)
        conn.commit()
        if resync:
            sync_svc.sync_agents(conn)
    finally:
        conn.close()


def _with_bolna_id(agent_id: str) -> str:
    conn = get_conn()
    try:
        return _bolna_id(conn, agent_id)
    finally:
        conn.close()


@bp.post("/agents")
@require_auth()
def create_agent():
    """Create on Bolna, then sync agents so it appears here (as SUPPLY; set its department on its page)."""
    _owner()
    cfg, prompts = _full_body(request.get_json(silent=True))
    r = bolna.create_agent(cfg, prompts)
    _write("agent.create", None, {"bolna_agent_id": r.get("agent_id"), "name": cfg["agent_name"]}, resync=True)
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM agent WHERE bolna_agent_id = %s", (r.get("agent_id"),))
            row = cur.fetchone()
    finally:
        conn.close()
    return jsonify({**r, "id": row["id"] if row else None})


@bp.get("/agents/<agent_id>/bolna")
@require_auth()
def get_config(agent_id):
    """The agent as Bolna returns it, plus `editable`: {agent_config, agent_prompts} ready for PUT / versions."""
    _owner()
    full = bolna.get_agent(_with_bolna_id(agent_id))
    return jsonify({"agent": full, "editable": {"agent_config": bolna.clean_agent_config(full),
                                                "agent_prompts": full.get("agent_prompts") or {}}})


@bp.put("/agents/<agent_id>/bolna")
@require_auth()
def put_config(agent_id):
    """Replace the live configuration (PUT). The previous one is kept in the audit trail."""
    _owner()
    cfg, prompts = _full_body(request.get_json(silent=True))
    bid = _with_bolna_id(agent_id)
    before = bolna.get_agent(bid)
    r = bolna.put_agent(bid, cfg, prompts)
    _write("agent.put", agent_id, {"before": before}, resync=True)
    return jsonify(r)


@bp.patch("/agents/<agent_id>/bolna")
@require_auth()
def patch_config(agent_id):
    """Partial edit: {agent_config: {<PATCH_AGENT_FIELDS>}, agent_prompts?}. Only what is sent changes."""
    _owner()
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body or set(body) - {"agent_config", "agent_prompts"}:
        raise bad_request("send agent_config and / or agent_prompts")
    cfg = body.get("agent_config", {})
    if not isinstance(cfg, dict) or set(cfg) - set(bolna.PATCH_AGENT_FIELDS):
        raise bad_request("agent_config may only hold " + ", ".join(bolna.PATCH_AGENT_FIELDS))
    if "telephony_provider" in cfg and cfg["telephony_provider"] not in bolna.TELEPHONY_PROVIDERS:
        raise bad_request("telephony_provider must be one of " + ", ".join(bolna.TELEPHONY_PROVIDERS))
    g_ = cfg.get("calling_guardrails")
    if g_ is not None and not (isinstance(g_, dict) and all(
            isinstance(g_.get(k), int) and 0 <= g_[k] <= 23 for k in ("call_start_hour", "call_end_hour"))):
        raise bad_request("calling_guardrails needs call_start_hour and call_end_hour (0-23)")
    if "call_summary_enabled" in cfg and not isinstance(cfg["call_summary_enabled"], bool):
        raise bad_request("call_summary_enabled must be true or false")
    if "agent_prompts" in body and not (isinstance(body["agent_prompts"], dict) and all(
            isinstance(v, dict) and isinstance(v.get("system_prompt"), str) for v in body["agent_prompts"].values())):
        raise bad_request("agent_prompts needs a system_prompt per task")
    bid = _with_bolna_id(agent_id)
    before = bolna.get_agent(bid)
    r = bolna.patch_agent(bid, body)
    _write("agent.patch", agent_id, {"changed": sorted(cfg) + (["agent_prompts"] if "agent_prompts" in body else []),
                                     "before": {k: before.get(k) for k in cfg} |
                                               ({"agent_prompts": before.get("agent_prompts")} if "agent_prompts" in body else {})},
           resync=True)
    return jsonify(r)


@bp.post("/agents/<agent_id>/stop-queued")
@require_auth()
def stop_queued(agent_id):
    """Stop every call Bolna has queued for this agent (all its batches, console or not)."""
    _owner()
    r = bolna.stop_agent_calls(_with_bolna_id(agent_id))
    _write("agent.stop_queued", agent_id, {"stopped": len(r.get("stopped_executions") or [])}, resync=False)
    return jsonify(r)


@bp.get("/agents/<agent_id>/pronunciation-status")
@require_auth()
def pronunciation(agent_id):
    _owner()
    return jsonify(bolna.pronunciation_status(_with_bolna_id(agent_id)))


@bp.get("/agents/<agent_id>/versions")
@require_auth()
def versions(agent_id):
    _owner()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        raise bad_request("page must be a number")
    return jsonify(bolna.list_agent_versions(_with_bolna_id(agent_id), page, 50))


@bp.post("/agents/<agent_id>/versions")
@require_auth()
def save_version(agent_id):
    """Save {agent_config, agent_prompts} as a new version (optional version_name, tags); the live agent stays."""
    _owner()
    body = request.get_json(silent=True) or {}
    cfg, prompts = _full_body(body)
    extra = _name_tags(body)
    r = bolna.save_agent_version(_with_bolna_id(agent_id), {"agent_config": cfg, "agent_prompts": prompts, **extra})
    _write("agent.version_save", agent_id, {**extra, "version_id": r.get("version_id")}, resync=False)
    return jsonify(r)


def _name_tags(body: dict) -> dict:
    out = {}
    if body.get("version_name") is not None:
        if not isinstance(body["version_name"], str) or not body["version_name"].strip():
            raise bad_request("version_name must be text")
        out["version_name"] = body["version_name"].strip()
    if body.get("tags") is not None:
        if not isinstance(body["tags"], list) or not all(isinstance(t, str) and t.strip() for t in body["tags"]):
            raise bad_request("tags must be a list of text")
        out["tags"] = [t.strip() for t in body["tags"]]
    return out


@bp.get("/agents/<agent_id>/versions/<version_id>")
@require_auth()
def get_version(agent_id, version_id):
    _owner()
    v = bolna.get_agent_version(_with_bolna_id(agent_id), _version(version_id))
    return jsonify({"version": v, "editable": {"agent_config": bolna.clean_agent_config(v),
                                               "agent_prompts": v.get("agent_prompts") or {}}})


@bp.put("/agents/<agent_id>/versions/<version_id>")
@require_auth()
def put_version(agent_id, version_id):
    """Update a saved (not live) version; Bolna answers with its new version_id."""
    _owner()
    cfg, prompts = _full_body(request.get_json(silent=True))
    r = bolna.update_agent_version(_with_bolna_id(agent_id), _version(version_id), cfg, prompts)
    _write("agent.version_update", agent_id, {"version_id": version_id, "new_version_id": r.get("version_id")}, resync=False)
    return jsonify(r)


@bp.patch("/agents/<agent_id>/versions/<version_id>")
@require_auth()
def patch_version(agent_id, version_id):
    """Rename and / or replace tags (works on the live version too)."""
    _owner()
    extra = _name_tags(request.get_json(silent=True) or {})
    if not extra:
        raise bad_request("send version_name and / or tags")
    r = bolna.patch_agent_version(_with_bolna_id(agent_id), _version(version_id), extra)
    _write("agent.version_rename", agent_id, {"version_id": version_id, **extra}, resync=False)
    return jsonify(r)


@bp.delete("/agents/<agent_id>/versions/<version_id>")
@require_auth()
def delete_version(agent_id, version_id):
    _owner()
    r = bolna.delete_agent_version(_with_bolna_id(agent_id), _version(version_id))
    _write("agent.version_delete", agent_id, {"version_id": version_id}, resync=False)
    return jsonify(r)


@bp.post("/agents/<agent_id>/versions/<version_id>/set-current")
@require_auth()
def set_current(agent_id, version_id):
    """Make a version live: its configuration replaces the agent's."""
    _owner()
    bid = _with_bolna_id(agent_id)
    before = bolna.get_agent(bid)
    r = bolna.set_current_agent_version(bid, _version(version_id))
    _write("agent.version_live", agent_id, {"version_id": version_id, "before": before}, resync=True)
    return jsonify(r)
