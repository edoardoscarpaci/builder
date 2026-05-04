# Phase 4 — Visual Builder Canvas

**Status:** SKELETON — refine in detail before pulling into a sprint.

**Goal:** users can build agents in a drag-and-drop canvas without
writing YAML. The canvas's output is the *same* YAML that Phase 2
already compiles, so the round-trip is byte-equivalent.

**Duration target:** 8 weeks. Phase 4 historically slips because UI
polish is open-ended — set a hard scope and resist scope creep.

> Skeleton stories carry only **title + acceptance criteria + size**.
> Add `References:`, `Touches:`, `Description:` during grooming.

---

## Section A — Canvas core

### P4-001 — Bootstrap xyflow canvas in Studio

**Size:** M | **Labels:** frontend, studio

- [ ] xyflow installed and rendering on `/agents/:id/build`.
- [ ] Pan + zoom + selection work.
- [ ] Empty canvas saves successfully.

### P4-002 — Implement node palette (drag from sidebar onto canvas)

**Size:** M | **Labels:** frontend, studio

- [ ] All IR node types present in palette (LLM, transform, router,
  memory r/w, fan-out, fan-in, sub-agent, tool, http-call, hitl,
  code-execute stub).
- [ ] Drag onto canvas creates node with default config.
- [ ] Palette is searchable.

### P4-003 — Implement edge connection (port-to-port wiring)

**Size:** M | **Labels:** frontend, studio

- [ ] Drag from output port to input port creates an edge.
- [ ] Type-incompatible connections rejected with toast.
- [ ] Existing edges can be reconnected to a different target.

### P4-004 — Implement multi-select + group operations (move, delete, copy)

**Size:** S | **Labels:** frontend, studio

- [ ] Marquee selection works.
- [ ] Bulk delete confirms before applying.
- [ ] Cut/copy/paste maintains relative positions.

### P4-005 — Implement undo/redo stack

**Size:** M | **Labels:** frontend, studio

- [ ] Undo/redo via Cmd+Z/Cmd+Shift+Z.
- [ ] Stack persists across page reloads (per agent).
- [ ] Undo of "delete node with edges" restores edges too.

---

## Section B — Configuration panels

### P4-006 — LLM node config panel (provider, model, prompt, vars)

**Size:** L | **Labels:** frontend, studio

- [ ] Provider dropdown populates from credentials in workspace.
- [ ] Model auto-completes per provider.
- [ ] Prompt template editor with variable autocomplete.
- [ ] Live tokenization estimate in panel footer.

### P4-007 — Transform node config panel (Python expression with sandbox preview)

**Size:** M | **Labels:** frontend, studio

- [ ] Monaco editor with Python syntax.
- [ ] "Test transform" runs against sample input.
- [ ] Errors highlighted on the canvas + in the panel.

### P4-008 — Router node config panel (branch conditions)

**Size:** M | **Labels:** frontend, studio

- [ ] Add/remove branches.
- [ ] Each branch is a CEL expression (subset).
- [ ] Default branch toggle.

### P4-009 — HITL, Memory, FanOut/In, SubAgent, Tool config panels

**Size:** L (split into per-panel sub-stories during grooming) | **Labels:** frontend, studio

- [ ] Each node type has a working panel.
- [ ] Required-field validation prevents save until complete.
- [ ] Help text + links to docs in each panel.

---

## Section C — Preview + validation overlays

### P4-010 — Real-time YAML preview pane (Monaco, read-only)

**Size:** M | **Labels:** frontend, studio

- [ ] Pane renders the canvas's serialised YAML.
- [ ] Updates within 100ms of canvas changes.
- [ ] Toggleable via shortcut.

### P4-011 — Real-time generated-code preview pane

**Size:** M | **Labels:** frontend, studio

- [ ] Calls codegen service with current YAML.
- [ ] Renders generated `agent.py` in Monaco.
- [ ] Debounced 500ms to avoid hammering codegen on every keystroke.

### P4-012 — Validation overlay on canvas (errors highlighted on nodes/edges)

**Size:** M | **Labels:** frontend, studio

- [ ] Compile errors map back to canvas nodes/edges via spans.
- [ ] Hovering shows error message inline.
- [ ] Quick-fix link where applicable.

---

## Section D — Versioning + persistence

### P4-013 — Implement draft vs published distinction

**Size:** M | **Labels:** backend, studio

- [ ] Save creates a draft (autosave every 5s while editing).
- [ ] Publish copies draft to a numbered version.
- [ ] Drafts auto-expire after 30 days.

### P4-014 — Implement version diff view

**Size:** M | **Labels:** frontend, studio

- [ ] Side-by-side YAML diff between any two versions.
- [ ] Visual diff overlay on canvas (added/removed/changed nodes
  highlighted).

### P4-015 — Implement one-click rollback

**Size:** S | **Labels:** backend, studio

- [ ] Rollback creates a new version from the chosen older one.
- [ ] Audit log entry per rollback.
- [ ] Rollback to a deleted version (purged) returns clear error.

### P4-016 — Implement optimistic-lock save (conflict toast)

**Size:** M | **Labels:** backend, studio

- [ ] Save uses `If-Match: <updated_at>`.
- [ ] Conflict shows a "your changes are stale" toast with merge
  options.
- [ ] No silent overwrite.

---

## Section E — Test gates

### P4-017 — Round-trip test: hand-written YAML → canvas → YAML byte-equal

**Size:** L | **Labels:** test, frontend

- [ ] All Phase 2 fixtures load correctly.
- [ ] Save → reload → re-save produces byte-identical YAML.
- [ ] Canvas position is preserved per node.

### P4-018 — E2E: build triage agent in canvas + matches Phase 2 fixture

**Size:** M | **Labels:** e2e, test

- [ ] Manual user (or playwright) builds the fixture.
- [ ] Resulting YAML matches `triage_with_router.yaml`.
- [ ] Generated code matches the golden bundle.

---

## Phase 4 acceptance gate

- [ ] All P4 stories `Done`.
- [ ] Round-trip test (P4-017) green for every Phase 2 fixture.
- [ ] Performance: canvas with 50 nodes pans/zooms at 60 fps on a
  mid-tier laptop.
