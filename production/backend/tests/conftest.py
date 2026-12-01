import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://localhost/calling_console_test"
)
os.environ["JWT_SECRET"] = "test-secret"
os.environ["FRONTEND_ORIGIN"] = "http://localhost:5173"
os.environ["BOLNA_API_KEY"] = "test"
os.environ["GOOGLE_OAUTH_CLIENT_ID"] = ""
os.environ["ALLOWED_EMAIL_DOMAIN"] = "openhouse.in"
os.environ["BOLNA_BASE_URL"] = "https://api.bolna.ai"
os.environ["LOG_LEVEL"] = "INFO"
# backend/.env holds PRODUCTION settings and config.py loads it: blank every key it has (load_dotenv never overrides
# a set variable), so a test can never reach real DI, R2, Interakt or Neon. Tests that need one monkeypatch config.
from dotenv import dotenv_values  # noqa: E402
for _k in dotenv_values(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")):
    os.environ.setdefault(_k, "")

import pytest  # noqa: E402



def pytest_configure(config):
    # botocore still calls datetime.utcnow(); silence only that library's warning.
    config.addinivalue_line("filterwarnings", "ignore::DeprecationWarning:botocore")

from backend.app import create_app  # noqa: E402


@pytest.fixture
def client():
    return create_app().test_client()


@pytest.fixture(scope="session", autouse=True)
def _migrated():
    from backend.scripts import migrate
    assert migrate.main() == 0


def _reset(conn):
    """Truncate every table except department, then restore department defaults."""
    with conn.cursor() as cur:
        cur.execute("select tablename from pg_tables where schemaname='public' and tablename <> 'department'")
        tables = ", ".join(f'"{r["tablename"]}"' for r in cur.fetchall())
        cur.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
        cur.execute("DELETE FROM department WHERE key = 'BOTH'")
        cur.execute(
            "INSERT INTO department (key, name) VALUES ('SUPPLY','Supply'),('DEMAND','Demand') "
            "ON CONFLICT (key) DO UPDATE SET window_start='10:00', window_end='19:00', "
            "line_share=5, cooling_days=7, settings=NULL"
        )
    conn.commit()


@pytest.fixture
def conn():
    from backend.db import get_conn
    c = get_conn()
    _reset(c)
    try:
        yield c
    finally:
        c.rollback()
        _reset(c)
        c.close()


class BolnaStub:
    """Replaces the network functions of backend.services.bolna."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.executions: dict[str, list[list[dict]]] = {}
        self.agents: list[dict] = []
        self.fail_on: set[str] = set()
        self.fail_agents: set[str] = set()
        self.ranges: list[tuple] = []
        self.wallet: float = 1e9  # cents; tests of the budget lower it  # (agent_id, since, until) of every list_agent_executions call
        self.batches: dict[str, dict] = {}
        self.kbs: dict[str, dict] = {}
        self._n = {"batch": 0, "call": 0}

    def _rec(self, name, *args):
        from backend.services.bolna import BolnaError
        self.calls.append((name, args))
        if name in self.fail_on:
            raise BolnaError(500, "<html>")

    def list_agents(self):
        self._rec("list_agents")
        return self.agents

    def get_agent(self, agent_id):
        from backend.services.bolna import BolnaError
        self._rec("get_agent", agent_id)
        for a in self.agents:
            if agent_id in (a.get("agent_id"), a.get("id")):
                return a
        raise BolnaError(404, "not found")

    def update_agent(self, agent_id, agent, system_prompt=None):
        self._rec("update_agent", agent_id, agent, system_prompt)
        return {"agent_id": agent_id, "state": "updated"}

    def list_agent_executions(self, agent_id, page, page_size, *, since, until, batch_id=None, status=None):
        """Like Bolna: only executions created in [since, until] (one without created_at always passes), of
        `batch_id` / `status` when given; with `status`, newest updated_at first, re-paged by `page_size`."""
        from backend.services.bolna import BolnaError, EXECUTIONS_MAX_RANGE
        from backend.services.classify import _parse_utc
        assert until - since <= EXECUTIONS_MAX_RANGE
        self._rec("list_agent_executions", agent_id, page, page_size)
        self.ranges.append((agent_id, since, until))
        if batch_id or status:
            rows = [e for p in self.executions.get(agent_id, []) for e in p
                    if (not batch_id or e.get("batch_id") == batch_id) and (not status or e.get("status") == status)
                    and ((t := _parse_utc(e.get("created_at"))) is None or since <= t <= until)]
            rows.sort(key=lambda e: e.get("updated_at") or "", reverse=True)
            chunk = rows[(page - 1) * page_size: page * page_size]
            return chunk, page * page_size < len(rows)
        if agent_id in self.fail_agents:
            raise BolnaError(502, "<html>")
        # like Bolna: pages hold only the range's executions (a test's page layout is kept, empty pages dropped)
        pages = [kept for p in self.executions.get(agent_id, [])
                 if (kept := [e for e in p if (t := _parse_utc(e.get("created_at"))) is None or since <= t <= until])]
        if page < 1 or page > len(pages):
            return [], False
        return pages[page - 1], page < len(pages)

    def get_user(self):  # a read: not in `calls`, whose emptiness the tests use to mean "nothing was sent to Bolna"
        return {"wallet": self.wallet, "concurrency": {"max": 10, "current": 0}}

    def get_batch(self, batch_id):
        self._rec("get_batch", batch_id)
        return self.batches.get(batch_id, {"batch_id": batch_id, "status": "completed"})

    def create_batch(self, agent_id, from_number, csv_text, filename="contacts.csv"):
        self._rec("create_batch", agent_id, from_number, csv_text, filename)
        self._n["batch"] += 1
        return {"batch_id": f"bb{self._n['batch']}"}

    def schedule_batch(self, batch_id, when):
        self._rec("schedule_batch", batch_id, when)
        return {"state": "scheduled"}

    def stop_batch(self, batch_id):
        self._rec("stop_batch", batch_id)
        return {"state": "stopped"}

    def place_call(self, agent_id, to, from_number, user_data):
        self._rec("place_call", agent_id, to, from_number, user_data)
        self._n["call"] += 1
        return {"status": "queued", "execution_id": f"ex{self._n['call']}"}

    def list_phone_numbers(self):
        self._rec("list_phone_numbers")
        return []

    def _generic(self, name, *args, result=None):
        self._rec(name, *args)
        return result if result is not None else {"state": "ok"}

    def create_agent(self, agent_config, agent_prompts):
        return self._generic("create_agent", agent_config, agent_prompts, result={"agent_id": "bnew", "state": "created"})

    def put_agent(self, agent_id, agent_config, agent_prompts):
        return self._generic("put_agent", agent_id, agent_config, agent_prompts)

    def patch_agent(self, agent_id, body):
        return self._generic("patch_agent", agent_id, body, result={"message": "success", "state": "updated"})

    def stop_agent_calls(self, agent_id):
        return self._generic("stop_agent_calls", agent_id, result={"stopped_executions": ["e1", "e2"]})

    def pronunciation_status(self, agent_id):
        return self._generic("pronunciation_status", agent_id, result={"status": "active"})

    def list_agent_versions(self, agent_id, page, page_size):
        return self._generic("list_agent_versions", agent_id, page, page_size,
                             result={"versions": [], "current_version_id": None, "total": 0, "has_more": False})

    def save_agent_version(self, agent_id, body):
        return self._generic("save_agent_version", agent_id, body, result={"version_id": "v-new", "state": "saved"})

    def get_agent_version(self, agent_id, version_id):
        return self._generic("get_agent_version", agent_id, version_id,
                             result={"agent_name": "A", "id": agent_id, "tasks": [{}], "agent_prompts": {"task_1": {"system_prompt": "p"}}})

    def update_agent_version(self, agent_id, version_id, agent_config, agent_prompts):
        return self._generic("update_agent_version", agent_id, version_id, agent_config, agent_prompts,
                             result={"version_id": "v-2", "state": "updated"})

    def patch_agent_version(self, agent_id, version_id, body):
        return self._generic("patch_agent_version", agent_id, version_id, body)

    def delete_agent_version(self, agent_id, version_id):
        return self._generic("delete_agent_version", agent_id, version_id)

    def set_current_agent_version(self, agent_id, version_id):
        return self._generic("set_current_agent_version", agent_id, version_id)

    def list_knowledgebases(self):
        self._rec("list_knowledgebases")
        return list(self.kbs.values())

    def get_knowledgebase(self, rag_id):
        from backend.services.bolna import BolnaError
        self._rec("get_knowledgebase", rag_id)
        if rag_id not in self.kbs:
            raise BolnaError(404, "not found")
        return self.kbs[rag_id]

    def create_knowledgebase(self, fields, pdf=None):
        self._rec("create_knowledgebase", fields, pdf)
        return {"rag_id": "3c90c3d0d444b5088228dd25736052af", "file_name": pdf[0] if pdf else fields["url"],
                "source_type": "pdf" if pdf else "url", "status": "processing",
                "language_support": fields.get("language_support")}

    def delete_knowledgebase(self, rag_id):
        self._rec("delete_knowledgebase", rag_id)
        return {"message": "success", "state": "deleted"}


@pytest.fixture
def bolna_stub(monkeypatch):
    from backend.services import bolna
    stub = BolnaStub()
    for name in ("list_agents", "get_agent", "update_agent", "list_agent_executions", "get_batch", "get_user",
                 "create_batch", "schedule_batch", "stop_batch", "place_call", "list_phone_numbers",
                 "list_knowledgebases", "get_knowledgebase", "create_knowledgebase", "delete_knowledgebase",
                 "create_agent", "put_agent", "patch_agent", "stop_agent_calls", "pronunciation_status",
                 "list_agent_versions", "save_agent_version", "get_agent_version", "update_agent_version",
                 "patch_agent_version", "delete_agent_version", "set_current_agent_version"):
        monkeypatch.setattr(bolna, name, getattr(stub, name))
    return stub


def auth_headers(user) -> dict:
    from backend.api.auth import issue_jwt
    return {"Authorization": f"Bearer {issue_jwt(user)}"}


@pytest.fixture(autouse=True)
def _no_real_wallet_read(monkeypatch):
    """Every dial path reads the Bolna wallet (services/budget.py): never from the real API in tests. A test with
    `bolna_stub` gets the stub's `wallet` instead (it patches get_user again)."""
    from backend.services import bolna
    monkeypatch.setattr(bolna, "get_user", lambda: {"wallet": 1e9, "concurrency": {"max": 10, "current": 0}})
