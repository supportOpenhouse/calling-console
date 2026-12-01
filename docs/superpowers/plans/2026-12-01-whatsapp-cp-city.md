# WhatsApp by CP city Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A workflow result-rule action `whatsapp_cp_city` that sends a hard-coded static Interakt template chosen by
the CP's city, at most once per phone per template.

**Architecture:** The city→template map and a once-only claim live in `services/whatsapp.py`, plus a new
`whatsapp_sent` table. `workflows.apply_result_rules` collects the action during the rule loop and sends after the
commit, the same way as the existing `whatsapp` action. The API validates the new action type, and the builder and
graph get a no-input option.

**Tech Stack:** Python 3.12 / Flask / psycopg2, raw SQL migrations; React (Vite).

**Spec:** `docs/superpowers/specs/2026-12-01-whatsapp-cp-city-design.md`

## Global Constraints

- Map, exact strings: `{"Gurgaon": "partnerpowersale_gurgaon", "Noida": "partner_power_sale__noida", "Ghaziabad": "partnerpowersale_gzb"}`.
- Language `"en"`. Body values `[]`. No header values.
- City = `dataset_lead.city` of `lead.dataset_lead_id`, exact match (no case folding, no defaults).
- Result strings: `whatsapp_cp_city:<template>`, `whatsapp_cp_city:skipped:already_sent:<template>`,
  `whatsapp_cp_city:error:no template for city '<city>'`, `whatsapp_cp_city:error:<msg>`.
- Never commit (the user commits). Verify with
  `cd production && backend/.venv/bin/python -m pytest backend/tests -q` and `cd production/frontend && npm run build`,
  then load the workflow builder page.

## Review Focus

- **City stored as the literal text `'None'`** (117 prod rows): no send; the result reads `no template for city 'None'`.
  Test in Task 1.
- **Lead with no `dataset_lead_id`, or no lead at all**: no send; the result reads `no template for city ''`.
  Test in Task 1.
- **Interakt fails**: the claim is removed, so the next matching call sends. Test in Task 1.
- **The same CP on a second call**: skipped, no Interakt request. Test in Task 1.
- **Both `whatsapp` and `whatsapp_cp_city` on one rule**: both run, independently. Test in Task 1.

---

### Task 1: Backend action, claim table, validation

**Files:**
- Create: `production/backend/migrations/004_whatsapp_sent.sql`
- Modify: `production/backend/services/whatsapp.py`
- Modify: `production/backend/services/workflows.py` (`apply_result_rules`, ~lines 420-460)
- Modify: `production/backend/api/workflows.py:23` (`_ACTIONS`)
- Test: `production/backend/tests/test_workflows.py`, `production/backend/tests/test_api_workflows.py`

**Interfaces:**
- Produces:
  - `whatsapp.CP_CITY_TEMPLATES: dict[str, str]`
  - `whatsapp.claim_send(conn, phone: str, template: str, call_id: str) -> bool`: True if newly claimed; commits.
  - `whatsapp.release_send(conn, phone: str, template: str) -> None`: commits.
  - The action JSON `{"type": "whatsapp_cp_city"}`. Task 2 relies on this exact type string.

- [ ] **Step 1: Migration.** `004_whatsapp_sent.sql`, idempotent:
  `CREATE TABLE IF NOT EXISTS whatsapp_sent (phone text NOT NULL, template text NOT NULL, call_id text, sent_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (phone, template));`

- [ ] **Step 2: Write the failing tests** in `test_workflows.py`. Add helper `_cp_setup(conn, city)`: call
  `_rules_setup(..., tag="qualified", rules=CP_RULE)`, then
  `_set(conn, "dataset_lead", lead["dataset_lead_id"], city=city)` and `conn.commit()`. Here
  `CP_RULE = [{"when": {"tags": ["qualified"]}, "actions": [{"type": "whatsapp_cp_city"}]}]`.
  Monkeypatch `whatsapp.send_template` to record its args.
  - `test_cp_city_sends_city_template`: city `"Noida"` gives result `["whatsapp_cp_city:partner_power_sale__noida"]`
    and sent `[(P(1), "partner_power_sale__noida", [], "en")]` (record `language_code`). One `whatsapp_sent` row.
  - `test_cp_city_once_per_phone_and_template`: a second call to the same phone and lead (`make_call` + `_set` tag,
    `apply_result_rules`) gives `["whatsapp_cp_city:skipped:already_sent:partner_power_sale__noida"]`, and the sender
    was called once in total.
  - `test_cp_city_unknown_city_not_sent`: city `"None"` gives
    `["whatsapp_cp_city:error:no template for city 'None'"]`; nothing sent, no row.
  - `test_cp_city_without_dataset_row_not_sent`: set the lead's `dataset_lead_id` to NULL; gives
    `["whatsapp_cp_city:error:no template for city ''"]`.
  - `test_cp_city_failed_send_releases_claim`: the sender raises `RuntimeError("Interakt 400: bad")` and the result is
    `["whatsapp_cp_city:error:Interakt 400: bad"]`, with no `whatsapp_sent` row. A second call with a working sender
    then sends.
  - `test_cp_city_alongside_plain_whatsapp`: a rule with both actions gives both `whatsapp:seller_followup` and
  `whatsapp_cp_city:partnerpowersale_gurgaon` (city `"Gurgaon"`).

  In `test_api_workflows.py`, `test_cp_city_action_accepted`: creating a workflow whose rule has
  `{"type": "whatsapp_cp_city"}` returns 201. Follow that file's existing create-with-rules test.

- [ ] **Step 3: Run.** `cd production && backend/.venv/bin/python -m pytest backend/tests/test_workflows.py backend/tests/test_api_workflows.py -q -k "cp_city"`.
  Expected: FAIL. The rule loop raises `unknown action type whatsapp_cp_city`, and the API answers 400.

- [ ] **Step 4: Implement.**
  - `whatsapp.py`: add `CP_CITY_TEMPLATES` (exact map from Global Constraints), `claim_send` (`INSERT … ON CONFLICT DO NOTHING RETURNING 1`) and `release_send` (`DELETE`).
  - `workflows.py`, in the rule loop: `elif kind == "whatsapp_cp_city": cp_city = True` (any matching rule).
  - After the commit, if `cp_city`:
    - read `city` with `SELECT city FROM dataset_lead WHERE id = %s` on `lead["dataset_lead_id"]`; use `''` when there
      is no lead, no id or no row;
    - `template = CP_CITY_TEMPLATES.get(city)`; if none, add the error result;
    - else if `not claim_send(...)`, add the skipped result;
    - else `send_template(call["phone"], template, [], "en")`. On an exception, call `release_send` and add
      `error:<str(e)[:80]>`; on success add `whatsapp_cp_city:<template>`.
  - `api/workflows.py`: add `"whatsapp_cp_city"` to `_ACTIONS`.

- [ ] **Step 5: Run the full suite.** `cd production && backend/.venv/bin/python -m pytest backend/tests -q`.
  Expected: all pass (`test_migrate_is_idempotent` covers 004).

- [ ] **Step 6: Don't commit.** The user commits.

### Task 2: Builder option and graph label

**Files:**
- Modify: `production/frontend/src/components/WorkflowBuilder.jsx:10-16` (`ACTIONS`)
- Modify: `production/frontend/src/components/WorkflowGraph.jsx:10-17` (`ACTION_LABEL`, `TONE`)

**Interfaces:**
- Consumes: the action JSON `{"type": "whatsapp_cp_city"}` from Task 1.

- [ ] **Step 1: Implement.**
  - Add `['whatsapp_cp_city', 'WhatsApp by CP city']` to `ACTIONS`, after `whatsapp`. The existing `MultiSelect`
    `onChange` already creates `{ type: t }` for it, so no input chip is needed.
  - In the graph, add `ACTION_LABEL.whatsapp_cp_city = () => 'WhatsApp · by CP city'` and
    `TONE.whatsapp_cp_city = 'info'`.
- [ ] **Step 2: Build.** `cd production/frontend && npm run build`. Expected: `✓ built`.
- [ ] **Step 3: Load the page** (a vite build doesn't catch runtime errors). Use the local dev servers (`CLAUDE.md`,
  "Run locally") and Playwright with a dev login.
  - Open a demand workflow with `?edit=1`, add the action and save.
  - Expected: the rule shows the "WhatsApp by CP city" chip; the graph view shows "WhatsApp · by CP city"; no page
    errors.
  - Stop only your own server PIDs.
- [ ] **Step 4: Don't commit.**
