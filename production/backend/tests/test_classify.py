import pytest

from backend.services.classify import (classify_execution, extract_tag, flatten_extracted,
                                       is_terminal_status, lead_status_for, normalize_phone)
from backend.tests.factories import bolna_execution

CASES = [
    (dict(status="balance-low"), "BALANCE_LOW"),
    (dict(telephony_data={"hangup_provider_code": 3010}), "CARRIER_BLOCKED"),
    (dict(telephony_data={"hangup_provider_code": 4010}), "VOICEMAIL"),
    (dict(telephony_data={"hangup_reason": "answering machine detected"}), "VOICEMAIL"),
    (dict(telephony_data={"hangup_provider_code": 3080}), "CARRIER_BLOCKED"),
    (dict(status="no-answer", transcript=None), "NOT_PICKED"),
    (dict(telephony_data={"hangup_reason": "x 3040 y"}, transcript=None), "NOT_PICKED"),
    (dict(transcript="assistant: hello\nuser: haan ji kaun", conversation_duration=40), "CONNECTED"),
    (dict(transcript="assistant: hello sir", conversation_duration=30, extracted_data=None), "VOICEMAIL"),
    (dict(transcript="assistant: hello\nuser: ha", conversation_duration=12, extracted_data=None), "NOT_PICKED"),
    (dict(transcript="assistant: aap ghar bechna chahte hain kya\nuser: aap ghar bechna chahte hain kya",
          conversation_duration=10, extracted_data=None), "NOT_PICKED"),  # echo
]


@pytest.mark.parametrize("overrides,expected", CASES)
def test_classify_outcomes(overrides, expected):
    assert classify_execution(bolna_execution(**overrides))["outcome"] == expected


def test_classify_fields():
    c = classify_execution(bolna_execution())
    assert c["hangup_code"] == 4000 and c["duration_sec"] == 60 and c["human_turns"] == 1
    assert c["tag"] == "qualified" and c["phone"] == "+919999900001"
    assert c["started_at"].tzinfo is not None and c["cost"] == 4.1


def test_terminal_status():
    assert is_terminal_status("Completed") and is_terminal_status("cancelled")
    assert not is_terminal_status("in-progress") and not is_terminal_status(None)


def test_extract_tag_nested_objective():
    assert extract_tag({"Seller Details": {"call_tag": {"objective": "qualified"}}}) == "qualified"
    assert extract_tag(None) is None


def test_flatten_extracted():
    assert flatten_extracted({"G": {"ask_price": {"objective": "1.5 Cr"}}}) == {"ask_price": "1.5 Cr"}


def test_lead_status_for():
    assert lead_status_for("CONNECTED", "qualified") == "DONE"
    assert lead_status_for("CONNECTED", "callback_requested") == "CONNECTED"
    assert lead_status_for("CONNECTED", "angry") == "DNC"
    assert lead_status_for("BALANCE_LOW", None) == "PENDING"
    assert lead_status_for("CARRIER_BLOCKED", None) == "BLOCKED"
    assert lead_status_for("NOT_PICKED", None) == "NOT_CONNECTED"


def test_normalize_phone():
    for raw in ["9810043058", "+91 98100 43058", "09810043058", "919810043058", 9810043058, 9810043058.0, "9810043058.0"]:
        assert normalize_phone(raw) == "+919810043058"
    for raw in ["9.81E+09", "12345", "", None, "abc"]:
        assert normalize_phone(raw) is None


def test_started_at_is_utc_aware():
    from datetime import datetime, timezone
    naive = classify_execution(bolna_execution(created_at="2026-11-11T08:03:24.123456"))["started_at"]
    assert naive == datetime(2026, 11, 11, 8, 3, 24, 123456, tzinfo=timezone.utc)
    off = classify_execution(bolna_execution(created_at="2026-11-11T13:33:24+05:30"))["started_at"]
    assert off == datetime(2026, 11, 11, 8, 3, 24, tzinfo=timezone.utc)
    assert off.utcoffset().total_seconds() == 0


def test_extract_tag_inside_list():
    assert extract_tag({"calls": [{"x": 1}, {"call_tag": {"objective": "booked"}}]}) == "booked"


def test_flatten_extracted_js_stringify():
    out = flatten_extracted({"G": {"a": True, "b": False, "c": 1.0, "d": None, "e": {"objective": {"k": 1}}}, "H": 2.0})
    assert out == {"a": "true", "b": "false", "c": "1", "d": "", "e": '{"k":1}', "H": "2"}


TALK = "assistant: Hello\nuser: haan bolo\nassistant: Selling?\nuser: yes, 3 BHK\n"


def _tr(reason, **kw):
    """An execution ended with Bolna's termination_reason `reason` (authoritative since 26 Oct 2026)."""
    return classify_execution(bolna_execution(termination_reason=reason, **kw))["outcome"]


def test_termination_reason_decides_the_outcome():
    assert _tr("busy", status="busy") == "NOT_PICKED"
    # these Plivo codes are carrier blocked whatever the reason (user, 2 Dec 2026)
    for code, reason in ((3010, "busy"), (3020, "no_answer"), (3070, "number_unreachable"),
                         (3080, "network_error"), (3110, "declined")):
        tel = {"to_number": "+919810000001", "hangup_provider_code": code}
        assert _tr(reason, status="busy", telephony_data=tel) == "CARRIER_BLOCKED", code
    assert _tr("number_blocked", status="failed") == "CARRIER_BLOCKED"
    assert _tr("no_answer", status="no-answer") == "NOT_PICKED"
    assert _tr("invalid_number", status="failed") == "FAILED"
    assert _tr("insufficient_balance", status="failed") == "BALANCE_LOW"
    assert _tr("voicemail_reached", status="completed") == "VOICEMAIL"


def test_reached_calls_split_on_talk():
    long_talk = {"status": "completed", "transcript": TALK, "conversation_duration": 90}
    assert _tr("user_hung_up", **long_talk) == "CONNECTED"
    # answered but silent: Not picked, not voicemail (user, 1 Dec 2026)
    assert _tr("inactivity_timeout", status="completed", transcript="assistant: Hello?\n",
               conversation_duration=40) == "NOT_PICKED"
    assert _tr("agent_ended_call", status="completed", transcript="", conversation_duration=30) == "NOT_PICKED"
    # hung up on the opener (short, untagged, one reply): Not picked, redialled (user kept this rule)
    assert _tr("user_hung_up", status="completed", transcript="assistant: Hello\nuser: kaun?\n",
               conversation_duration=8, extracted_data=None) == "NOT_PICKED"


def test_voicemail_flag_wins_and_old_rows_keep_the_old_rules():
    assert _tr("user_hung_up", status="completed", transcript=TALK, conversation_duration=90,
               answered_by_voice_mail=True) == "VOICEMAIL"
    old = bolna_execution(status="busy", telephony_data={"to_number": "+919810000001", "hangup_provider_code": 3010})
    old.pop("termination_reason", None)
    assert classify_execution(old)["outcome"] == "CARRIER_BLOCKED"  # no termination_reason: unchanged


def test_never_dialled_reasons_are_not_dials():
    from backend.services.classify import is_dialled
    assert not is_dialled("failed", "rate_limited") and not is_dialled("error", "caller_id_rejected")
    assert not is_dialled("balance-low") and not is_dialled("queued")
    assert is_dialled("failed", "invalid_number") and is_dialled("completed", "user_hung_up") and is_dialled("busy")


def test_a_call_that_never_rang_has_no_result():
    assert _tr("canceled_via_api", status="stopped") == "UNKNOWN"  # its batch was stopped before it dialled
    assert _tr("canceled_via_api", status="canceled") == "UNKNOWN"
    assert _tr("insufficient_balance", status="balance-low") == "BALANCE_LOW"


def test_started_at_is_when_dialling_began():
    # Bolna created_at = when the batch was uploaded (every contact the same); initiated_at = when dialling actually
    # started (prod 2 Dec 2026: median 43 min, up to 3.4 h later). Both come as UTC, initiated_at without a suffix.
    from datetime import datetime, timezone
    e = bolna_execution(created_at="2026-12-02T06:38:16.621269+00:00", initiated_at="2026-12-02T06:56:03.678347")
    assert classify_execution(e)["started_at"] == datetime(2026, 12, 2, 6, 56, 3, 678347, tzinfo=timezone.utc)
    # never dialled (queued / stopped / balance-low): no initiated_at, the record's own time
    q = bolna_execution(created_at="2026-12-02T06:38:16.621269+00:00", status="stopped", initiated_at=None)
    assert classify_execution(q)["started_at"] == datetime(2026, 12, 2, 6, 38, 16, 621269, tzinfo=timezone.utc)
