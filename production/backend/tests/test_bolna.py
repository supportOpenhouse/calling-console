import pytest
from datetime import datetime, timedelta, timezone

from backend.services import bolna
from backend.services.bolna import BolnaError, agent_template_variables, build_batch_csv, update_agent


class Resp:
    def __init__(self, status=200, body="{}", js=True):
        self.status_code, self.text, self._js = status, body, js

    def json(self):
        if not self._js:
            raise ValueError("no json")
        return {"ok": True}


def test_build_batch_csv_quotes_and_keeps_hindi():
    out = build_batch_csv([{"phone": "+919810043058", "variables": {"owner_name": "राम, जी"}}], ["owner_name"])
    assert out == 'contact_number,owner_name\n+919810043058,"राम, जी"'


def test_update_agent_strips_readonly_and_sets_prompt(monkeypatch):
    seen = {}

    def fake(method, url, **kw):
        seen.update(method=method, url=url, **kw)
        return Resp()

    monkeypatch.setattr(bolna.requests, "request", fake)
    agent = {"agent_id": "a1", "created_at": "x", "agent_name": "N",
             "tasks": [{"tools_config": {"llm_agent": {"llm_config": {"prompt": "old"}}}}]}
    update_agent("a1", agent, "NEW")
    body = seen["json"]
    assert seen["method"] == "PUT" and seen["url"].endswith("/v2/agent/a1")
    assert "agent_id" not in body["agent_config"] and "created_at" not in body["agent_config"]
    assert body["agent_prompts"]["task_1"]["system_prompt"] == "NEW"
    assert body["agent_config"]["tasks"][0]["tools_config"]["llm_agent"]["llm_config"]["prompt"] == "NEW"
    assert agent["agent_id"] == "a1"  # input not mutated


def test_non_json_success_raises(monkeypatch):
    monkeypatch.setattr(bolna.requests, "request", lambda *a, **k: Resp(200, "<html>", js=False))
    with pytest.raises(BolnaError):
        bolna.get_batch("b1")


def test_non_2xx_raises(monkeypatch):
    monkeypatch.setattr(bolna.requests, "request", lambda *a, **k: Resp(500, "boom"))
    with pytest.raises(BolnaError) as e:
        bolna.list_agents()
    assert e.value.status == 500


def test_missing_key_raises(monkeypatch):
    monkeypatch.setattr(bolna.config, "BOLNA_API_KEY", "")
    with pytest.raises(RuntimeError):
        bolna.list_agents()


def test_template_variables():
    a = {"agent_welcome_message": "Hi {{ owner_name }}",
         "agent_prompts": {"task_1": {"system_prompt": "{{society_name}} and {{owner_name}}"}}}
    assert agent_template_variables(a) == ["owner_name", "society_name"]


def test_stub_patches_module_attributes(bolna_stub):
    bolna_stub.executions["a"] = [[{"id": "1"}], [{"id": "2"}]]
    r = {"since": datetime(2026, 11, 1, tzinfo=timezone.utc), "until": datetime(2026, 11, 2, tzinfo=timezone.utc)}
    assert bolna.list_agent_executions("a", 1, 50, **r) == ([{"id": "1"}], True)
    assert bolna.list_agent_executions("a", 2, 50, **r) == ([{"id": "2"}], False)
    assert bolna.list_agent_executions("zz", 1, 50, **r) == ([], False)
    assert bolna.create_batch("a", "+91", "csv", "f.csv") == {"batch_id": "bb1"}
    bolna_stub.fail_agents.add("a")
    with pytest.raises(BolnaError):
        bolna.list_agent_executions("a", 1, 50, **r)
    assert bolna_stub.calls[0][0] == "list_agent_executions"


def test_list_agent_executions_sends_the_range(monkeypatch):
    paths = []
    monkeypatch.setattr(bolna, "_req", lambda m, p: paths.append(p) or {"data": [{"id": "1"}], "has_more": False})
    t = datetime(2026, 11, 1, 18, 30, 0, 123456, tzinfo=timezone.utc)
    assert bolna.list_agent_executions("a", 2, 50, since=t, until=t + timedelta(days=7)) == ([{"id": "1"}], False)
    assert paths == ["/v2/agent/a/executions?page_number=2&page_size=50"
                     "&from=2026-11-01T18:30:00.123Z&to=2026-11-08T18:30:00.123Z"]
    with pytest.raises(ValueError, match="7 days"):
        bolna.list_agent_executions("a", 1, 50, since=t, until=t + timedelta(days=7, seconds=1))


class _R:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        return self._body


def test_create_and_schedule_batch_send_the_documented_fields(monkeypatch):
    seen = []
    monkeypatch.setattr(bolna.requests, "request", lambda m, u, **kw: seen.append((u, kw["data"])) or _R(200, {}))
    bolna.create_batch("ag", "+918000000002", "contact_number\n+91981\n")
    assert seen[0][1] == {"agent_id": "ag", "from_phone_numbers": ["+918000000002"]}  # a list, per the spec
    bolna.schedule_batch("b1", datetime(2026, 12, 1, 15, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))))
    assert seen[1][1] == {"scheduled_at": "2026-12-01T09:30:00.000+00:00"}  # numeric offset, never "Z"


def test_429_is_retried_then_raised(monkeypatch):
    waits, answers = [], []
    monkeypatch.setattr(bolna.time, "sleep", waits.append)
    monkeypatch.setattr(bolna.requests, "request", lambda m, u, **kw: answers.pop(0))
    answers[:] = [_R(429, {"retry_after_seconds": 3}), _R(200, {"ok": 1})]
    assert bolna._req("GET", "/user/me") == {"ok": 1} and waits == [3.0]
    answers[:] = [_R(429, {}), _R(429, {}), _R(429, {})]
    with pytest.raises(BolnaError) as e:
        bolna._req("GET", "/user/me")
    assert e.value.status == 429 and waits[1:] == [1, 2]
