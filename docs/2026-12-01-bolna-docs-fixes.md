# Bolna API: what to fix and how (1 Dec 2026)

This list comes from comparing our backend with Bolna's docs (https://www.bolna.ai/docs/llms-full.txt; every API page has its spec at `<page>.md`). Prod numbers come from read-only queries on the last 7 days of calls.
All paths below are under `production/backend/`.

| # | Fix | Severity | Size |
|---|-----|----------|------|
| 1 | Classify outcomes from `termination_reason` | High | Medium |
| 2 | `call-disconnected` is not final | High | Small |
| 3 | Batch caller number field name | High (latent) | Small |
| 4 | `scheduled_at` with a `Z` suffix | Medium | One line |
| 5 | No handling for 429 (rate limit) | Medium | Small |
| 6 | Webhooks / batch call list endpoint | Optional | Large |

Suggested order: fixes 4, 3 and 2 in one change, then 1, then 5.

---

## 1. Classify outcomes from `termination_reason`

**Problem.** Since 26 Oct 2026, every Bolna execution has a top-level `termination_reason`. Bolna's docs say that when `status` and `termination_reason` disagree about how a call ended, `termination_reason` is authoritative. The same docs list `answered_by_voice_mail` (boolean) as a call field. `services/classify.py` `classify_execution` reads neither; it guesses from hangup codes, the transcript and the duration.

In prod over the last 7 days:

| `termination_reason` | Our outcome | Calls | Why |
|---|---|---|---|
| `busy` | CARRIER_BLOCKED | 2,897 | We check code 3010 before the status. The reason says "Call recipient was busy". |
| `agent_ended_call` | VOICEMAIL | 306 | Our rule: no human turns and ≥25 s means voicemail |
| `inactivity_timeout` | VOICEMAIL | 260 | Same rule |
| `user_hung_up` | NOT_PICKED | 756 | Our rule: tagless, ≤1 turn, <20 s counts as hung up on the opener |
| `insufficient_balance` | VOICEMAIL | 6 | Status wasn't `balance-low`, so the balance check never fired |

What this breaks: the dashboard's "Carrier blocked" and "Voicemail" numbers, and the blocked-number rotation in `services/redial.py:123`, which runs for busy numbers. Redials still happen, because CARRIER_BLOCKED is in `retry_outcomes`.

Our code labels 4010 as Voicemail and 3020 as No answer. Bolna's hangup-code table files 4010 under "Plivo" and 3020 under Callee/Carrier, so neither label is reliable.

**Fix.** In `classify_execution`, map `termination_reason` first. Keep today's rules only for rows without one: executions before 26 Oct, and calls still in progress.

```python
# termination_reason -> outcome (https://www.bolna.ai/docs/post-call/termination-reasons)
_REACHED = {"user_hung_up", "agent_ended_call", "call_transferred", "max_duration_reached", "inactivity_timeout"}
_BY_REASON = {
    "insufficient_balance": "BALANCE_LOW",
    "voicemail_reached": "VOICEMAIL",
    "number_blocked": "CARRIER_BLOCKED",          # DND / barred / geo permission
    **dict.fromkeys(("no_answer", "dial_timeout", "abandoned", "ivr_not_completed", "busy", "declined",
                     "canceled_via_api"), "NOT_PICKED"),
    **dict.fromkeys(("invalid_number", "number_unreachable", "network_error", "agent_llm_error",
                     "agent_transcription_error", "agent_voice_error", "agent_realtime_error",
                     "agent_network_error", "provider_account_balance", "account_suspended", "rate_limited",
                     "concurrency_limit_reached", "caller_id_rejected", "provider_error", "platform_error"),
                    "FAILED"),
}

term = (e.get("termination_reason") or "").lower()
if e.get("answered_by_voice_mail") is True:
    outcome = "VOICEMAIL"
elif term in _BY_REASON:
    outcome = _BY_REASON[term]
elif term in _REACHED:
    outcome = "CONNECTED" if human_turns > 0 else "NOT_PICKED"   # see decision below
else:
    ...  # today's rules, unchanged (null / "unknown" termination_reason)
```

**Decisions for you:**

- **`user_hung_up` with a short, tagless call (756 calls).** Bolna counts these as reached. Our "hung up on the opener" rule makes them NOT_PICKED, which sends them to redial. Pick one:
  - (a) keep our rule inside the `_REACHED` branch, or
  - (b) count them as CONNECTED, like Bolna.
- **Answered but silent** (`inactivity_timeout` / `agent_ended_call` with 0 human turns; 566 calls). These used to be VOICEMAIL. Bolna's voicemail detector didn't flag them, so the sketch makes them NOT_PICKED. You could keep VOICEMAIL instead.
- **Never-dialled reasons** (`rate_limited`, `concurrency_limit_reached`, `caller_id_rejected`, `provider_*`, `platform_error`). Today these count as a dial attempt, because their status is `failed` or `error`. To stop that, add a `not_dialed` check on `termination_reason` next to `NOT_DIALED_STATUSES` (`services/sync.py` around line 413), and in the dashboard's "Dialed" filter.

**Backfill.** Write a one-off script that re-runs `classify_execution(raw)` on stored calls with `raw ? 'termination_reason'` and updates only `call.outcome`. Don't re-run workflow rules, lead updates or the DI push for old calls. Run it with the user's OK, because it touches prod.

**Tests** (`tests/test_classify.py`): one case per group above, plus:
- busy with code 3010 is NOT_PICKED, not CARRIER_BLOCKED;
- `answered_by_voice_mail: true` wins over everything;
- a row without `termination_reason` gets the same result as today.

---

## 2. `call-disconnected` is not final

**Problem.** Bolna's docs (Errors, Get execution, Make call): `call-disconnected` is a soft terminal status. `conversation_duration`, `total_cost`, `recording_url` and `extracted_data` are still null or 0, and `completed` follows a few seconds later. We put it in `classify.TERMINAL_STATUSES`, so on a `call-disconnected` row:

- `workflows.apply_rules` runs and stamps `rules_applied_at`, so the rules never run again on the finished data;
- `di_push` can push the call without its recording or summary, and never re-pushes it;
- `lead_update_from_call` sets the lead's final status from unfinished data.

Prod has 3 calls stuck at `call-disconnected` with rules applied and a 0 s duration.

**Fix.** Remove `"call-disconnected"` from `TERMINAL_STATUSES` in `services/classify.py`. Leave it in `sync.BATCH_STATUSES`; that list is what we poll, and we must keep polling it.

**Check before merging.** `_TERMINAL` is also used to decide when a campaign is complete (`services/sync.py` lines 694, 797, 830 and 874). A call that stays at `call-disconnected` forever must still be released by the stuck-call path (line 874, `STUCK_CALL_AFTER`). Add a test: a campaign whose last call sits at `call-disconnected` completes after `STUCK_CALL_AFTER`.

**Not changing.** Bolna's docs call `stopped` final, but leave it out of `TERMINAL_STATUSES`. It is in `NOT_DIALED_STATUSES`, and `close_stale_queued` owns stopped batches; adding it would run result rules on calls that never dialled. Add a comment there saying so.

**Tests:**
- a `call-disconnected` execution does not apply rules or get pushed to DI;
- the same execution, re-read later as `completed`, does both.

---

## 3. Batch caller number field name

**Problem.** `services/bolna.py:206` `create_batch` sends the form field `from_phone_number`. Bolna's API spec for `POST /batches` only has `from_phone_numbers`, a list of E.164 strings. Prod has only ever dialled from +918031793430 (8,723 calls, all matching their batch's number), so we can't tell whether Bolna honours our field or silently uses the account default. It would show the first time a second number is used.

**Fix.**

```python
def create_batch(agent_id, from_number, csv_text, filename="contacts.csv"):
    return _req("POST", "/batches",
                data={"agent_id": agent_id, "from_phone_numbers": [from_number]},
                files={"file": (filename, csv_text, "text/csv")})
```

`requests` sends a list in `data` as a repeated form field, which is how the spec describes the array.

**Verify.** Run one small test batch from a number that is NOT the account default. Check that its executions' `telephony_data.from_number` is that number. If Bolna wants a JSON string instead, the 400 response will say so.

**Test** (`tests/test_bolna.py`): monkeypatch `requests.request` and assert the form carries `from_phone_numbers` and not `from_phone_number`.

---

## 4. `scheduled_at` with a `Z` suffix

**Problem.** `services/bolna.py:213` `schedule_batch` turns `+00:00` into `Z`. Bolna's Errors, Limits and Create batch pages all say a `Z` suffix returns HTTP 500 and to send a numeric offset. It works in prod today, but it's the documented failure, and a 500 from schedule leaves the batch in the `_may_still_dial` path.

**Fix.** Drop the `.replace("+00:00", "Z")`:

```python
iso = when.astimezone(timezone.utc).isoformat(timespec="milliseconds")   # 2026-12-01T09:30:00.000+00:00
```

Other scheduling rules from the docs that we should respect:
- the time must be at least 2 minutes ahead (else 400);
- a batch less than 10 minutes ahead starts immediately; later ones start at the time, rounded up to the next 10-minute mark;
- the limit is 30 days ahead.

**Test:** `schedule_batch` sends a `scheduled_at` ending in `+00:00`.

---

## 5. No handling for 429 (rate limit)

**Problem.** Bolna's rate limits: 500 requests a minute on `/v2/agent/{id}/executions`, `/v2/agent/{id}` and `/call`, and 1,000 a minute on everything else, shared across the organisation. The docs ask clients to back off and retry on a 429. Today `_req` raises `BolnaError(429)` and the sync run fails.

`POST /call` also returns a 429 with `retry_after_seconds` while a newly bought number is being activated; no call is queued.

A 429 means Bolna did nothing, so retrying is safe even for POSTs. This is documented API behaviour, not a speculative fallback.

**Fix,** in `services/bolna.py` `_req`:

```python
for attempt in range(3):
    res = requests.request(...)
    if res.status_code != 429 or attempt == 2:
        break
    try:
        wait = float(res.json().get("retry_after_seconds") or 0)
    except ValueError:
        wait = 0
    time.sleep(min(wait or 2 ** attempt, 10))   # ponytail: capped at 10 s so the sync lock isn't held long
```

A `retry_after_seconds` above 10 s still fails after 3 attempts, which is correct: tell the user to retry later.

**Test:** a stubbed 429 then 200 returns the 200. Three 429s raise `BolnaError(429)`.

---

## 6. Optional: webhooks and the batch call list endpoint

Not bugs; the docs recommend these over what we do.

- **Webhooks instead of polling.** The agent's `webhook_url` receives every status change of every call. Its source IPs are 13.203.39.153, 13.126.9.249 and 13.202.133.53. The `webhook_url` on `POST /batches` fires when the batch is processed and again when all its calls finish. Most of `sync_active_batches` exists only because polling filters on `created_at`, the batch upload time. This is a big change: a new public endpoint, auth, and a dedupe path into `upsert_execution`. Only worth it if polling cost or lag becomes a problem.
- **Batch call list endpoint.** `GET /batches/{batch_id}/executions` takes `page_size` up to 1,000. It could replace the per-status loop in `sync_active_batches` (about 12 requests per batch per tick). Check its sort order live before relying on it; the docs don't state one.

---

## Already matching the docs (no change)

- The executions list's `from`/`to` range: required, at most 7 days, UTC with milliseconds.
- Page size ≤ 50 on the executions list.
- The agent PATCH fields (`PATCH_AGENT_FIELDS`), with `agent_prompts` at the top level.
- The knowledge-base upload fields: `file` or `url`, `chunk_size`, `similarity_top_k`, `overlapping`, `language_support=multilingual`.
- Batch CSV: `contact_number` first, E.164 numbers (`normalize_phone` gives `+91…`).
- `GET /user/me` `wallet`: the docs' example is `42.42`, but you confirmed it is in cents against the dashboard; keep it as is.

## Verify after the fixes

```
cd production && backend/.venv/bin/python -m pytest backend/tests -q
```

Then one small prod batch (about 20 leads) from a non-default number. Check: the caller number, the start time, outcomes against `termination_reason`, and that nothing acts on `call-disconnected`.
