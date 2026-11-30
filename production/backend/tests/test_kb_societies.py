import copy
import re
from datetime import datetime, timezone

import pytest

from .. import config
from ..services import bolna, kb_societies as kb, storage, sync
from ..services.settings_store import get_setting, set_setting

NOW = datetime(2026, 11, 27, 22, 0, tzinfo=timezone.utc)  # 28 Nov 03:30 IST
OLD_V, NEW_V = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
MASTER = [
    {"society_name": "DLF Park Place", "city": "Gurgaon", "micro_market": "Golf Course Road", "locality": "Sector 54", "active": True},
    {"society_name": "ROF Alante", "city": "Gurgaon", "micro_market": "Dwarka Exp", "locality": "Sector 108", "active": False},
    {"society_name": "Ardee City", "city": "Gurgaon", "micro_market": "Sohna Road", "locality": "", "active": True},
]
EXTRAS = [{"city": "Delhi", "micro_market": "South Delhi", "text": "DLF Kings Court (Greater Kailash 2)"},
          {"city": "Gurgaon", "micro_market": "Golf Course Road", "text": "The DLF Park Place Apartments (Sector 54)"}]


def pdf_text(pdf: bytes) -> list[str]:
    rows = re.findall(rb"\(((?:[^()\\]|\\.)*)\) Tj", pdf)
    return [re.sub(rb"\\(.)", rb"\1", r).decode("cp1252") for r in rows]


def test_build_lines_tags_every_society_and_drops_extras_now_in_master():
    lines, counts = kb.build_lines(MASTER, EXTRAS, NOW)
    assert counts == {"active": 2, "inactive": 2, "not_in_master": 1}  # the 2nd extra is DLF Park Place: dropped
    assert "Updated 28 Nov 2026 from the society master: 2 active, 2 inactive." in lines
    assert not any("not in master" in l for l in lines)
    body = [l for l in lines[4:] if l]
    assert body == ["Delhi / South Delhi: DLF Kings Court (Greater Kailash 2) [inactive]",
                    "Gurgaon / Dwarka Exp: ROF Alante (Sector 108) [inactive]",
                    "Gurgaon / Golf Course Road: DLF Park Place (Sector 54) [active]",
                    "Gurgaon / Sohna Road: Ardee City [active]"]


def test_render_pdf_is_readable_text_across_pages():
    lines = ["Title (with brackets) and a back\\slash – dash"] + [f"line {i}" for i in range(130)]
    pdf = kb.render_pdf(lines)
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF") and pdf.count(b"/Type /Page ") == 3
    assert pdf_text(pdf) == lines
    long = kb.render_pdf(["x " * 100])
    assert pdf_text(long) == [("x " * 55).strip(), "  " + ("x " * 45).strip()]


class Agents:
    """Bolna agents in a dict; update_agent stores what it is given (minus what `drop` names)."""
    def __init__(self, monkeypatch, configs, drop=()):
        self.configs, self.puts, self.drop = configs, [], drop
        monkeypatch.setattr(bolna, "list_agents", lambda: [{"id": i} for i in self.configs])
        monkeypatch.setattr(bolna, "get_agent", lambda i: copy.deepcopy(self.configs[i]))
        monkeypatch.setattr(bolna, "update_agent", self.update)

    def update(self, agent_id, agent, system_prompt=None):
        self.puts.append(agent_id)
        stored = copy.deepcopy(agent)
        for k in self.drop:
            stored.pop(k, None)
        self.configs[agent_id] = stored
        return {"agent_id": agent_id, "state": "updated"}


def agent(name, vids, **kw):
    return {"agent_name": name, "updated_at": "t0", "dispositions": [{"name": "call_tag"}], "tasks": [{"tools_config": {
        "llm_agent": {"agent_type": "knowledgebase_agent", "llm_config": {"model": "m", "rag_config": {"vector_store": {
            "provider": "LanceDB", "provider_config": {"vector_ids": list(vids)}}}}}}}], **kw}


@pytest.fixture
def world(monkeypatch, bolna_stub):
    copies = {}
    monkeypatch.setattr(storage, "storage_enabled", lambda: True)
    monkeypatch.setattr(storage, "save_kb_pdf", lambda r, d: copies.__setitem__(r, d))
    monkeypatch.setattr(storage, "delete_kb_pdf", lambda r: copies.pop(r, None))
    monkeypatch.setattr(kb, "fetch_master", lambda: MASTER)
    monkeypatch.setattr(kb, "sleep", lambda s: None)
    bolna_stub.kbs = {"old": {"rag_id": "old", "file_name": kb.FILE_NAME, "vector_id": OLD_V, "status": "processed",
                              "chunk_size": 512.0, "similarity_top_k": 15.0, "overlapping": 20.0, "language_support": None,
                              "created_at": "2026-10-23T07:35:14"},
                      "other": {"rag_id": "other", "file_name": "faq.pdf", "vector_id": "v-faq", "status": "processed"}}
    new = {"rag_id": "3c90c3d0d444b5088228dd25736052af", "file_name": kb.FILE_NAME, "vector_id": NEW_V}
    states = iter(["processing", "processing", "processed"])
    orig_get = bolna_stub.get_knowledgebase
    monkeypatch.setattr(bolna, "get_knowledgebase",
                        lambda r: {**new, "status": next(states)} if r == new["rag_id"] else orig_get(r))
    return {"copies": copies, "stub": bolna_stub, "new": new}


def test_refresh_uploads_switches_every_agent_then_deletes_the_old(world, monkeypatch):
    agents = Agents(monkeypatch, {"a1": agent("JMD Seller", [OLD_V]), "a2": agent("CP", [OLD_V, "v-faq"]),
                                  "a3": agent("No KB", [])})
    r = kb.refresh(NOW)
    create = [c for c in world["stub"].calls if c[0] == "create_knowledgebase"][0][1]
    assert create[0] == {"chunk_size": 512, "similarity_top_k": 15, "overlapping": 20}  # the replaced one's options
    assert create[1][0] == kb.FILE_NAME and "Gurgaon / Dwarka Exp: ROF Alante (Sector 108) [inactive]" in pdf_text(create[1][1])
    assert agents.puts == ["a1", "a2"]
    assert [kb._vector_id_lists(agents.configs[a]) for a in ("a1", "a2", "a3")] == [[[NEW_V]], [[NEW_V, "v-faq"]], [[]]]
    assert ("delete_knowledgebase", ("old",)) in world["stub"].calls
    assert not [c for c in world["stub"].calls if c == ("delete_knowledgebase", ("other",))]
    assert set(world["copies"]) == {world["new"]["rag_id"]}
    assert r["agents"] == ["JMD Seller", "CP"] and r["deleted"] == ["old"] and r["vector_id"] == NEW_V
    extra = kb.build_lines(MASTER, kb.json.loads(kb.EXTRA.read_text())["societies"], NOW)[1]["not_in_master"]
    assert r["counts"] == {"active": 2, "inactive": 1 + extra, "not_in_master": extra}


def test_refresh_stops_when_the_agent_put_changes_anything_else(world, monkeypatch):
    agents = Agents(monkeypatch, {"a1": agent("JMD Seller", [OLD_V])}, drop=("dispositions",))
    with pytest.raises(RuntimeError, match="also changed .dispositions"):
        kb.refresh(NOW)
    assert not [c for c in world["stub"].calls if c[0] == "delete_knowledgebase"]  # old kept


def test_refresh_never_touches_agents_when_bolna_fails_to_process(world, monkeypatch):
    agents = Agents(monkeypatch, {"a1": agent("JMD Seller", [OLD_V])})
    monkeypatch.setattr(bolna, "get_knowledgebase", lambda r: {"rag_id": r, "status": "error"})
    with pytest.raises(RuntimeError, match="did not process"):
        kb.refresh(NOW)
    assert agents.puts == [] and not [c for c in world["stub"].calls if c[0] == "delete_knowledgebase"]


def test_agents_using_reads_the_agent_configs(monkeypatch):
    Agents(monkeypatch, {"a1": agent("JMD Seller", [OLD_V]), "a2": agent("CP", ["v-faq"])})
    assert kb.agents_using({OLD_V}) == [{"id": "a1", "name": "JMD Seller"}]


def test_run_kb_refresh_first_run_is_manual_then_daily(conn, monkeypatch):
    monkeypatch.setattr(config, "PROPERTIES_DATABASE_URL", "postgresql://properties")
    runs = []
    result = {"rag_id": "r1", "agents": ["JMD Seller"]}
    monkeypatch.setattr(kb, "refresh_list", lambda spec, now: runs.append((spec.key, now)) or dict(result))
    clock = [NOW]
    monkeypatch.setattr(sync, "_utcnow", lambda: clock[0])
    assert sync.run_kb_refresh() is None and runs == []  # never run: only "Refresh now" starts it
    set_setting(conn, sync.KB_REQUESTED, {"by": None, "at": NOW.isoformat()})
    conn.commit()
    r = sync.run_kb_refresh()
    assert r["rag_id"] == "r1" and r["last_ok_at"] == NOW.isoformat() and get_setting(conn, sync.KB_REQUESTED) is None
    assert sync.run_kb_refresh() is None  # done today
    clock[0] = datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc)  # 29 Nov 01:30 IST: before 03:00
    assert sync.run_kb_refresh() is None
    clock[0] = datetime(2026, 11, 28, 22, 0, tzinfo=timezone.utc)  # 29 Nov 03:30 IST
    monkeypatch.setattr(kb, "refresh_list", lambda spec, now: (_ for _ in ()).throw(RuntimeError("Bolna 502")))
    r = sync.run_kb_refresh()
    assert r["error"] == "Bolna 502" and r["last_ok_at"] == NOW.isoformat()  # agents stay; tomorrow again
    assert sync.run_kb_refresh() is None
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM audit_log WHERE action = 'knowledgebase.refresh'")
        assert cur.fetchone()["n"] == 2


def test_list_shows_the_agents_from_their_configs(client, conn, bolna_stub, monkeypatch):
    from .conftest import auth_headers
    from .factories import make_user
    Agents(monkeypatch, {"a1": agent("JMD Seller", [OLD_V]), "a2": agent("CP", [OLD_V]), "a3": agent("Loan", [])})
    bolna_stub.kbs = {"old": {"rag_id": "old", "file_name": kb.FILE_NAME, "vector_id": OLD_V, "agent_count": 0.0}}
    u = make_user(conn, role="VIEWER", vertical="BOTH")
    conn.commit()
    assert client.get("/api/knowledgebases", headers=auth_headers(u)).json["items"][0]["used_by"] == ["JMD Seller", "CP"]



def prop(uid, society="Ardee City", tower="T1", unit="101", created=1, **kw):
    base = {"uid": uid, "city": "Gurgaon", "society_name": society, "tower_no": tower, "unit_no": unit,
            "created_at": datetime(2026, 11, created, tzinfo=timezone.utc), "replicated": False, "is_dead": False,
            "is_token_refunded": False, "status_override": None}
    base.update({c: None for c, _ in kb._STAGES})
    base.update(kw)
    return base


def test_supply_status_matches_the_tracker():
    t = NOW
    assert kb.supply_status(prop("a", final_submitted_at=t)) == "Key Handover"
    assert kb.supply_status(prop("a", cp_bill_submitted_at=t)) == "AMA Signed"
    assert kb.supply_status(prop("a", ama_submitted_at=t, status_override="Key Handover")) == "Key Handover"  # higher wins
    assert kb.supply_status(prop("a", listing_submitted_at=t, status_override="Negotiation")) == "Listed"  # lower loses
    assert kb.supply_status(prop("a", listing_submitted_at=t, status_override="Dead - Sold")) == "Dead - Sold"  # terminal
    assert kb.supply_status(prop("a", listing_submitted_at=t, is_dead=True)) == "Visit Cancelled"
    assert kb.supply_status(prop("a", final_submitted_at=t, is_token_refunded=True)) == "Cancelled Post Token"
    assert kb.supply_status(prop("a")) == "\u2014"


def test_supply_list_keeps_closed_flats_newest_lead_per_flat():
    rows = [prop("old", created=1, final_submitted_at=NOW),             # same flat, older lead
            prop("new", created=5, listing_submitted_at=NOW),           # newest lead of that flat wins
            prop("copy", created=9, replicated=True, is_dead=True),     # replicated: skipped
            prop("ama", unit="202", cp_bill_submitted_at=NOW),
            prop("open", unit="303", visit_submitted_at=NOW),           # not closed: left out
            prop("dead", unit="404", final_submitted_at=NOW, is_dead=True),
            prop("nounit", unit="", tower="", society="Vatika City", final_submitted_at=NOW)]
    lines, counts = kb.build_supply_lines(rows, NOW)
    assert counts == {"AMA Signed": 1, "Key Handover": 1, "Listed": 1}
    body = [l for l in lines[4:] if l]
    assert body == ["Gurgaon / Ardee City: Tower T1, Unit 101 [Listed]; Tower T1, Unit 202 [AMA Signed]",
                    "Gurgaon / Vatika City: unit not recorded [Key Handover]"]


def test_first_supply_upload_is_attached_to_its_agents(world, monkeypatch):
    spec = kb.SPECS["supply"]
    agents = Agents(monkeypatch, {a: agent(f"agent {a[:4]}", [OLD_V]) for a in spec.agents} | {"cp": agent("CP", [OLD_V])})
    monkeypatch.setattr(kb, "fetch_supply", lambda: [prop("x", final_submitted_at=NOW)])
    new = world["new"]
    monkeypatch.setattr(bolna, "get_knowledgebase", lambda r: {**new, "status": "processed"})
    r = kb.refresh_list(spec, NOW)
    create = [c for c in world["stub"].calls if c[0] == "create_knowledgebase"][0][1]
    assert create[0] == kb.FIRST_OPTIONS and create[1][0] == spec.file_name
    assert sorted(agents.puts) == sorted(spec.agents)  # CP untouched
    for a in spec.agents:
        assert kb._vector_id_lists(agents.configs[a]) == [[OLD_V, NEW_V]]  # added beside the society list
    assert kb._vector_id_lists(agents.configs["cp"]) == [[OLD_V]] and r["deleted"] == []


def test_supply_list_runs_every_4_hours_once_built(conn, monkeypatch):
    monkeypatch.setattr(config, "PROPERTIES_DATABASE_URL", "postgresql://properties")
    runs = []
    monkeypatch.setattr(kb, "refresh_list", lambda spec, now: runs.append(spec.key) or {"rag_id": "r"})
    clock = [NOW]
    monkeypatch.setattr(sync, "_utcnow", lambda: clock[0])
    set_setting(conn, sync.kb_keys("supply")[1], {"by": None, "at": NOW.isoformat()})
    conn.commit()
    assert sync.run_kb_refresh()["list"] == "supply" and runs == ["supply"]
    from datetime import timedelta
    clock[0] = NOW + timedelta(hours=3, minutes=59)
    assert sync.run_kb_refresh() is None
    clock[0] = NOW + timedelta(hours=4)
    assert sync.run_kb_refresh()["list"] == "supply" and runs == ["supply", "supply"]
