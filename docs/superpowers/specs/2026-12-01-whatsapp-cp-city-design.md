# WhatsApp by CP city — design (1 Dec 2026)

## Intent
After a call with a Channel Partner (CP), a workflow result rule sends a fixed WhatsApp template chosen by the CP's
city. The templates are static: no body variables, and their header is already set inside the template. They are
hard-coded for now.

## Decided (user)
- New rule action **"WhatsApp by CP city"**. The rule's existing `when` (outcomes / tags) decides when it fires.
- City → template, hard-coded:
  - Gurgaon → `partnerpowersale_gurgaon`
  - Noida → `partner_power_sale__noida`
  - Ghaziabad → `partnerpowersale_gzb`
- Language `en`. No body values. Header: already in the template, so nothing is sent for it.
- **Once per CP per template, ever.**
- Env: the user sets `INTERAKT_API_KEY` and `INTERAKT_FROM` on Render.

## Non-goals
- A template management page. Per-blank field mapping. Reading templates from Interakt. Header or button values.

## Approaches
- (picked) **A new action type, `whatsapp_cp_city`**, with the map in `services/whatsapp.py`. The existing free-text
  `whatsapp` action is untouched.
- (rejected) A magic template value on the existing action: it overloads one field with two meanings.
- (rejected) A templates page with mappings: the user's templates are static, so there is nothing to map.

## Behaviour
- **City** = `dataset_lead.city` of the call's lead (`lead.dataset_lead_id`). Prod values are Gurgaon / Noida /
  Ghaziabad, plus 117 rows holding the literal text `'None'`.
- **No match** (no lead, no dataset row, or a city outside the map): nothing is sent. The result reads
  `whatsapp_cp_city:error:no template for city '<city>'`.
- **Once-only**: new table `whatsapp_sent (phone, template, call_id, sent_at)`, primary key `(phone, template)`.
  - Sending happens after the rules commit, like the existing WhatsApp action.
  - Before the send, the row is claimed with `INSERT … ON CONFLICT DO NOTHING`. A conflict means "already sent", and
    the result reads `whatsapp_cp_city:skipped:already_sent:<template>`.
  - If Interakt fails, the claim is deleted (so a later call can retry), and the result reads
    `whatsapp_cp_city:error:<msg>`.
  - A success reads `whatsapp_cp_city:<template>`.
- **UI**: a builder option "WhatsApp by CP city" with no input; the graph label reads "WhatsApp · by CP city".

## Risk flagged
If Interakt still wants `headerValues` (a media URL) for these media templates, sends will fail with Interakt's
error, visible in the rule results. Fix: add the URL to the map.

## Left to the builder
The migration number (004), test names, and where the claim helper lives.
