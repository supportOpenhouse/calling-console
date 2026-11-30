# Workflow Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A fixed-layout graph of a workflow (trigger → who → call → rule branches → actions, use-case defaults, follow-up steps), editable from the builder and read-only on the workflow page.

**Architecture:** One presentational component `WorkflowGraph` draws boxes in a CSS grid and connectors in an SVG overlay measured from the DOM. `WorkflowBuilder` keeps all state; its form sections become render functions so Graph mode shows the graph plus the selected section in a side panel. `WorkflowDetail` renders the graph read-only.

**Tech Stack:** React 18 + Vite, plain CSS (styles.css). No new dependency. No backend change.

**Spec:** docs/superpowers/specs/2026-11-30-workflow-graph-design.md

## Global Constraints
- No new npm dependency; no API/backend change; workflow save body unchanged.
- Form | Graph choice remembered in localStorage key `cc_wf_view` (wrapped in try/catch).
- Other pages unchanged.

## Review Focus
- Workflow with zero rules → graph shows only use-case default branches + `+ rule`.
- Follow-up step (AFTER_STEP) → "Who" box reads "parent's leads", trigger box names the parent workflow.
- Rule with no condition or no action → its boxes show "pick a tag / outcome" / "no action" (not blank).
- Narrow screen → graph scrolls horizontally inside its card, page doesn't.
- Dark theme → boxes/lines use tokens (var(--border), var(--surface), var(--accent)).

---

### Task 1: WorkflowGraph component + CSS
**Files:** Create `production/frontend/src/components/WorkflowGraph.jsx`; Modify `production/frontend/src/styles.css` (append `.wf-graph*`).
**Interfaces — Produces:** `default function WorkflowGraph({ trigger, parentName, who, call, rules, taxonomy, steps, selected, onSelect, onAddRule, onRemoveRule, addStepHref, stepHref })`
- `who`, `call`: `{ title, lines: string[] }`; `rules`: workflow rules array; `taxonomy`: use case `tag_taxonomy`; `steps`: `[{id, name, trigger}]`.
- `onSelect(key)` with key in `'purpose'|'agent'|'trigger'|'data'|'policy'|'rule:<i>'`; `onSelect` undefined ⇒ read-only (no `+`/`×`, boxes still clickable if `onOpen` given — detail page passes `onSelect` that navigates to edit).
- [ ] Grid columns: trigger | who | call | condition | actions; call spans all branch rows; branch rows = rules, then greyed defaults (good+soft → Hand-off, dnc → Do-not-call, only when those lists are non-empty), then `+ rule`; steps row under actions with `+ follow-up step` link when `addStepHref`.
- [ ] Connectors: SVG absolutely positioned over the grid; curves from right-middle of source box to left-middle of target, recomputed via `ResizeObserver` on the grid.
- [ ] Verify: `npm run build` passes.

### Task 2: Builder Form | Graph toggle
**Files:** Modify `production/frontend/src/components/WorkflowBuilder.jsx`.
**Interfaces — Consumes:** Task 1. **Produces:** new optional prop `steps` (children), `initialSelected` (section key).
- [ ] Sections become `section(key)` render; rules card split into `ruleCard(i)`; Form mode renders exactly today's cards.
- [ ] Graph mode: `WorkflowGraph` full width above a side panel showing `section(selected)`; `onAddRule` appends `{when:{tags:[]},actions:[]}` and selects it; `onRemoveRule` removes + clears selection.
- [ ] Verify: build passes; Playwright: toggle to Graph, click Trigger box → trigger fields show; `+ rule` adds a branch.

### Task 3: Read-only graph on the workflow page
**Files:** Modify `production/frontend/src/pages/WorkflowDetail.jsx`.
- [ ] Replace the "Rules" card body with `WorkflowGraph` (full width card "Flow"); clicking a box (manager) → `?edit=1&box=<key>`, builder opens in Graph mode with that box selected. Pass `children` as `steps` to the builder when editing.
- [ ] Verify: build; Playwright screenshot of a seeded workflow page in light + dark.
