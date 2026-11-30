from .conftest import auth_headers
from .factories import make_agent, make_user

V = "3f1d2b9a-6c8e-4f0a-9b7d-2e5c4a1f8d60"
FULL = {"agent_config": {"agent_name": "New", "id": "x", "agent_status": "processed", "dispositions": [],
                         "tasks": [{"task_type": "conversation"}]},
        "agent_prompts": {"task_1": {"system_prompt": "hi"}}}


def _setup(conn, bolna_stub, role="ADMIN"):
    a = make_agent(conn, bolna_agent_id="bx")
    bolna_stub.agents = [{"agent_id": "bx", "id": "bx", "agent_name": "A", "agent_welcome_message": "w",
                          "agent_prompts": {"task_1": {"system_prompt": "old"}}, "tasks": [{}], "updated_at": "t"}]
    u = make_user(conn, role=role, vertical="BOTH")
    conn.commit()
    return a, auth_headers(u)


def _calls(stub, name):
    return [c[1] for c in stub.calls if c[0] == name]


def test_everything_is_owner_only(client, conn, bolna_stub):
    a, h = _setup(conn, bolna_stub, role="HEAD")
    for method, path in [("get", f"/api/agents/{a['id']}/bolna"), ("patch", f"/api/agents/{a['id']}/bolna"),
                         ("put", f"/api/agents/{a['id']}/bolna"), ("post", "/api/agents"),
                         ("post", f"/api/agents/{a['id']}/stop-queued"), ("get", f"/api/agents/{a['id']}/versions"),
                         ("post", f"/api/agents/{a['id']}/versions/{V}/set-current")]:
        assert getattr(client, method)(path, headers=h, json={}).status_code == 403, path
    assert not [c for c in bolna_stub.calls if c[0] not in ("get_agent", "list_agents")]


def test_get_gives_an_editable_copy_and_put_strips_read_only_fields(client, conn, bolna_stub):
    a, h = _setup(conn, bolna_stub)
    r = client.get(f"/api/agents/{a['id']}/bolna", headers=h).json
    assert r["agent"]["updated_at"] == "t" and "updated_at" not in r["editable"]["agent_config"]
    assert r["editable"]["agent_prompts"] == {"task_1": {"system_prompt": "old"}}
    assert client.put(f"/api/agents/{a['id']}/bolna", headers=h, json=FULL).status_code == 200
    bid, cfg, prompts = _calls(bolna_stub, "put_agent")[0]
    assert bid == "bx" and cfg == {"agent_name": "New", "tasks": [{"task_type": "conversation"}]} and prompts == FULL["agent_prompts"]
    assert client.put(f"/api/agents/{a['id']}/bolna", headers=h, json={"agent_config": {"agent_name": "x"}}).status_code == 400


def test_patch_sends_only_documented_fields(client, conn, bolna_stub):
    a, h = _setup(conn, bolna_stub)
    body = {"agent_config": {"agent_name": "B", "webhook_url": None, "call_summary_enabled": True,
                             "calling_guardrails": {"call_start_hour": 10, "call_end_hour": 19}, "telephony_provider": "plivo"}}
    assert client.patch(f"/api/agents/{a['id']}/bolna", headers=h, json=body).status_code == 200
    assert _calls(bolna_stub, "patch_agent") == [("bx", body)]
    for bad in ({"agent_config": {"tasks": []}}, {"agent_config": {"telephony_provider": "zoom"}},
                {"agent_config": {"calling_guardrails": {"call_start_hour": 25, "call_end_hour": 1}}},
                {"agent_config": {"call_summary_enabled": "yes"}}, {"other": 1}, {}):
        assert client.patch(f"/api/agents/{a['id']}/bolna", headers=h, json=bad).status_code == 400, bad
    assert len(_calls(bolna_stub, "patch_agent")) == 1


def test_create_stop_status_and_versions(client, conn, bolna_stub):
    a, h = _setup(conn, bolna_stub)
    r = client.post("/api/agents", headers=h, json=FULL)
    assert r.status_code == 200 and r.json["agent_id"] == "bnew"
    assert client.post(f"/api/agents/{a['id']}/stop-queued", headers=h).json["stopped_executions"] == ["e1", "e2"]
    assert client.get(f"/api/agents/{a['id']}/pronunciation-status", headers=h).json == {"status": "active"}
    assert client.get(f"/api/agents/{a['id']}/versions", headers=h).json["total"] == 0
    r = client.post(f"/api/agents/{a['id']}/versions", headers=h, json={**FULL, "version_name": "v9", "tags": ["kb"]})
    assert r.json["version_id"] == "v-new" and _calls(bolna_stub, "save_agent_version")[0][1]["version_name"] == "v9"
    assert client.get(f"/api/agents/{a['id']}/versions/{V}", headers=h).json["editable"]["agent_prompts"]["task_1"]["system_prompt"] == "p"
    assert client.put(f"/api/agents/{a['id']}/versions/{V}", headers=h, json=FULL).json["version_id"] == "v-2"
    assert client.patch(f"/api/agents/{a['id']}/versions/{V}", headers=h, json={"tags": ["a"]}).status_code == 200
    assert client.patch(f"/api/agents/{a['id']}/versions/{V}", headers=h, json={}).status_code == 400
    assert client.delete(f"/api/agents/{a['id']}/versions/{V}", headers=h).status_code == 200
    assert client.post(f"/api/agents/{a['id']}/versions/{V}/set-current", headers=h).status_code == 200
    assert client.post(f"/api/agents/{a['id']}/versions/not-a-uuid/set-current", headers=h).status_code == 400
    with conn.cursor() as cur:
        cur.execute("SELECT action FROM audit_log WHERE action LIKE 'agent.%%' ORDER BY created_at")
        assert {r["action"] for r in cur.fetchall()} >= {"agent.create", "agent.stop_queued", "agent.version_save",
            "agent.version_update", "agent.version_rename", "agent.version_delete", "agent.version_live"}
