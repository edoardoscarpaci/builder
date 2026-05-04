# Execution Plan

> **Goal:** translate the architecture and tech-design docs into pull-able,
> agile-style **stories** that a single contributor can pick up, ship, and
> close in a defined time-box. Each story declares its scope, dependencies,
> acceptance criteria, and links back to the design docs that describe
> *what* and *why*.

This folder is the **work backlog**, not architecture. If you find
yourself describing *how the system works*, that belongs in
[`architecture/`](../architecture/) or [`tech-design/`](../tech-design/) —
not here. Stories should reference those docs, not duplicate them.

---

## Layout

```
execution-plan/
├── README.md                          ← this file
├── 00-conventions.md                  ← story format, sizing, labels, DoD
├── phase-0-foundations.md             ← P0-001..P0-NNN — ready
├── phase-1-auth-authz.md              ← P1-001..P1-NNN — ready
├── phase-2-compiler-codegen.md        ← P2-001..P2-NNN — ready
├── phase-3-runner-protocols.md        ← P3-001..P3-NNN — ready
├── phase-4-visual-builder.md          ← skeleton (refine before sprint)
├── phase-5-credentials-mcp.md         ← skeleton
├── phase-6-memory-guardrails-hitl.md  ← skeleton
├── phase-7-self-hosted-ga.md          ← skeleton
├── phase-8-saas-ga.md                 ← skeleton (post-v1)
├── phase-9-hardening.md               ← skeleton
└── backlog-icebox.md                  ← post-v1 / v2 ideas
```

**Detailed phases (0–3)** are sized, dependency-mapped, and ready for
sprint pull. **Skeleton phases (4–9)** carry titles + acceptance criteria
only. Refine them when the preceding phase is ~80 % complete.

This split is deliberate — agile practice refines the next 1–2 sprints
in detail and leaves the rest as epic-level placeholders, because later
stories *will* mutate as we learn from earlier ones. Spending a week
detail-planning Phase 7 today is wasted work.

---

## How to use this plan

1. **Pick a story** from the current phase whose `Depends on:` items are
   all `Done`.
2. **Cut a branch**: `feat/P1-007-api-key-verification`. The story ID
   goes in the branch name and the PR title.
3. **Read the linked design docs** (`References:` field) before coding.
   The story is the *what*, the design doc is the *how*.
4. **Open a PR early** — every story should produce a PR, even if small.
5. **Tick acceptance criteria boxes** in this file as you complete them.
   The story is `Done` when every box is ticked *and* the PR is merged.
6. **Run the relevant test marker** locally before pushing: `uv run
   pytest -m unit` for unit, `-m integration` for integration, etc.

The `Definition of Done` in [`00-conventions.md`](./00-conventions.md)
applies to **every** story without restating it on each one.

---

## Phase summary

| Phase | Theme | Detail level | Stories | Approx duration |
|-------|-------|--------------|---------|-----------------|
| 0 | Foundations & scaffolding | Detailed | ~22 | 4 wk |
| 1 | Auth + authz + Studio shell | Detailed | ~38 | 6 wk |
| 2 | IR + compiler + LangGraph codegen | Detailed | ~22 | 8 wk |
| 3 | Runner + A2A/MCP/OpenAI surface | Detailed | ~24 | 8 wk |
| 4 | Visual builder canvas | Skeleton | ~18 | 8 wk |
| 5 | Credentials + MCP catalog | Skeleton | ~12 | 6 wk |
| 6 | Memory + guardrails + HITL | Skeleton | ~16 | 8 wk |
| 7 | Self-hosted GA + Helm | Skeleton | ~12 | 8 wk — **v1 launch** |
| 8 | SaaS GA | Skeleton | ~14 | 10 wk |
| 9 | Hardening + v1 polish | Skeleton | ~10 | 6 wk |
| Icebox | V1.1 / V2 backlog | Titles only | — | — |

Total v1 scope: **~138 detailed/skeleton stories** across phases 0–7.

---

## Cross-references

| If you want to know… | Look in… |
|----------------------|----------|
| Architectural context for a feature | `architecture/<NN>-*.md` |
| Class layouts, file paths, class signatures | `tech-design/packages/<package>.md` or `tech-design/services/<service>.md` |
| Phase goals, deliverables, acceptance gates | `architecture/13-roadmap.md` |
| Decisions that were made and why | `architecture/15-open-questions.md` |
| Story format, sizing, labels, DoD | [`00-conventions.md`](./00-conventions.md) |

---

## When to update this plan

- **Story added or split:** edit the relevant `phase-N-*.md` file.
- **Estimate revised after grooming:** update the `Size:` field;
  comment briefly in the PR.
- **Story becomes obsolete (architecture change):** strike through the
  block (`~~P2-013~~`) and add a one-line note pointing to the
  superseding decision in `15-open-questions.md`.
- **Phase complete:** mark the file header with `STATUS: ✅ DONE`,
  archive any unchecked boxes to `backlog-icebox.md` if still relevant.

Never silently delete stories — strike them through. The history of
*what we decided not to do* is as valuable as what we did.
