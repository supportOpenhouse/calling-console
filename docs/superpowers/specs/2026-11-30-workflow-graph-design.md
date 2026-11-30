# Workflow graph view — design (2026-11-30)

## Why
Bolna shows an agent's call flow as a graph. The user wants the same kind of picture for **workflows** (use case → data →
call → what happens after → follow-up steps), and wants to build/edit a workflow from that picture, choosing options per
box. Other pages stay as they are.

## Approaches
- **Graph editor, fixed layout (chosen).** Boxes laid out automatically left→right from the workflow's own fields; click a
  box → side panel with that box's options (the same fields/dropdowns as the form). `+` adds a rule / action / follow-up
  step. Nothing can be drawn that the backend can't save. No new library.
- Free-drag canvas (React Flow): closest to Bolna's look, but a workflow has a fixed shape, so most drawings would be
  rejected on save; new dependency. Rejected.
- View-only diagram: cheapest, but you can't build from it. Rejected.

## Design
- **Where:** workflow edit + new pages (`WorkflowBuilder`) get a `Form | Graph` toggle (remembered in localStorage).
  Workflow detail (view) page shows the same graph read-only in place of the "Rules" chip list; clicking a box opens edit
  with that box selected.
- **One state, two views.** `WorkflowBuilder` keeps all its state and its `submit()`. Each form section (Purpose, Agent and
  number, Trigger, Data, Redial policy, each Rule) becomes a render function; Form mode renders them all as today, Graph
  mode renders the graph + only the selected section in a side panel. Save button and summary unchanged.
- **Boxes (columns):**
  1. Trigger (type + schedule / "after <parent> when tags…")
  2. Who: dataset + segment summary (or "parent's leads" for a follow-up step)
  3. Call: use case, agent, from number, redial policy summary
  4. One branch per rule: condition box ("tag is callback_requested / outcome not picked") → its action boxes (Hand-off,
     WhatsApp <template>, Redial in 1 day, Do-not-call, Stop, Continue to follow-up)
  5. Follow-up steps (existing children, from `workflow list`): box per child, click → its page. Read-only here.
  Plus the use case's built-in branches, greyed, not editable here: good/soft tags → Hand-off, DNC tags → Do-not-call.
- **Editing from the graph:** `+ rule` (new branch), `+` on a rule (action MultiSelect), `×` on rule/action, click any box
  to edit. `+ follow-up step` box → existing `/workflows/new?parent=<id>` page (only on a saved, non-step workflow — each
  step is its own saved workflow, same as today).
- **Drawing:** CSS grid/flex columns; connectors are a small absolutely-positioned SVG computed from box positions
  (getBoundingClientRect after layout). Horizontal scroll on narrow screens.

## Non-goals
- No drag/free positioning, no saved coordinates, no backend or API change, no change to how workflows run.
- No editing of a child step's contents from the parent's graph.

## Builder's calls
Box styling, colours, connector curve shape, side-panel width.
