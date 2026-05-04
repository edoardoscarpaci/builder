# 00 — Story Conventions

Every story in this plan follows the same shape. Read this once; refer
back when authoring or grooming stories.

---

## 1. Story template

```markdown
### P{phase}-{seq:03d} — {imperative title}

**Epic:** {phase name}                        ← P0 — Foundations, P1 — Auth, …
**Size:** {XS|S|M|L|XL|Spike}                 ← see §2
**Labels:** {label}, {label}                  ← see §3
**Depends on:** {P0-001, P0-007} | none       ← hard dependencies only
**Touches:** {package or service paths}        ← what code is in scope
**References:** [arch/00-overview.md](...), [tech-design/packages/auth.md](...)

**Goal:** one sentence stating the user-visible (or developer-visible) value.

**Description:** 2–4 sentences of context and scope. Refer to design docs
for the *how*; this section explains the *what* and *why this story exists*.

**Acceptance criteria:**
- [ ] Concrete, testable, binary outcome.
- [ ] Each box ticks when an automated test or runbook check passes.
- [ ] No "and/or" — split into separate bullets if compound.

**Out of scope:** explicit list of related-but-not-included items. Cite
the story ID that *will* cover them ("see P1-014").

**Notes (optional):** edge cases, gotchas, hints discovered during grooming.
```

**Naming rule:** the title is **imperative voice in present tense**:
"Add OIDC discovery", not "OIDC discovery added" or "Adding OIDC
discovery". This matches commit-message convention and reads cleanly in
PR titles.

---

## 2. Sizing

| Size | Time-box | Typical shape |
|------|----------|---------------|
| **XS** | ≤ 1 day | One file edited; obvious change; trivial test. |
| **S**  | 1–2 days | One package touched; clear acceptance; ≤ 200 LOC diff. |
| **M**  | 2–3 days | One package + integration test; or two packages with a clean seam. |
| **L**  | 3–5 days | Multi-package vertical slice; new Protocol + first impl; new endpoint group. |
| **XL** | 5–8 days | Cross-service feature with migration + UI + tests. **Avoid — split if possible.** |
| **Spike** | ≤ 3 days | Time-boxed research, no production code expected. Output is a written decision. |

**Rule:** if a story sizes XL during grooming, prefer to split it into a
sequence of smaller stories that integrate behind a feature flag. The
only exception is when the work is genuinely indivisible (e.g., a single
schema migration that must land atomically).

If you cannot estimate within 30 minutes of reading the story plus its
referenced docs, mark it `Spike` and write a follow-up story afterward.
The first artefact of a spike is a written decision in
`architecture/15-open-questions.md` or a new ADR.

---

## 3. Labels

Use one or more of these tags to make filtering easy. Labels are
lowercase, kebab-case, in `Labels:` field.

| Label | Meaning |
|-------|---------|
| `infra` | Build, CI, scaffolding, dev tooling. |
| `backend` | Python service or package code (server-side). |
| `frontend` | React Studio code. |
| `db` | Database schema, migrations, RLS policies. |
| `auth` | Authentication (OIDC, tokens, API keys). |
| `authz` | Authorization (RBAC, ABAC, ACL, Casbin). |
| `protocol` | A2A, MCP, OpenAI-compat protocol surfaces. |
| `compiler` | YAML → IR pipeline. |
| `codegen` | IR → generated project pipeline. |
| `runner` | Runner service / runtime execution. |
| `studio` | Studio API service (BFF). |
| `provider` | Concrete provider implementation behind a Protocol. |
| `test` | Test infrastructure, fixtures, golden files. |
| `e2e` | End-to-end test that crosses multiple services. |
| `docs` | Documentation work distinct from a feature. |
| `security` | Security-hardening work (review-required). |
| `observability` | Tracing, metrics, audit, telemetry. |
| `helm` | Kubernetes / Helm chart work. |
| `compose` | Local-dev Docker Compose work. |

A story tagged `security` requires a second pair of eyes on the PR
**before merge**, not after. Same for `db` if the change includes a
schema migration on existing tables.

---

## 4. Dependencies

`Depends on:` lists only **hard blockers** — stories that must be merged
before this one can begin. If two stories merely *should* land together
for a sensible release, that's a soft coupling and goes in `Notes:`,
not `Depends on:`.

Cycles are forbidden. If you spot one during grooming, it's a sign that
the boundary between two stories is wrong; merge or re-split them.

The implicit base-dependency for every story is the *prior phase being
substantially complete*. Don't list "all of phase 0" as a dependency —
that's understood.

---

## 5. Definition of Done — applies to every story

A story is **only** `Done` when **all** of the following are true:

1. **All acceptance-criteria boxes ticked** in this file.
2. **PR merged** to main (or feature branch is merged into main if
   parent feature is itself a story).
3. **Tests written and passing** at the level required by the story:
   - `test` marker `unit` for pure logic — required for every story
     touching `packages/`.
   - `integration` marker for any story listing a service in
     `Touches:`.
   - `e2e` marker for any story tagged `e2e`.
4. **Lint + type-check green** locally and in CI (`make lint`,
   `make types`).
5. **Coverage gate met** — overall package coverage does not drop;
   newly added code ≥ 80 %.
6. **Docs touched if user-facing**: README snippets, API docs, runbook
   entries — whichever applies.
7. **Telemetry added** if the change introduces a new external call,
   queue subscription, or DB write — at minimum a span around the call.
8. **Audit log entry added** if the change introduces a new permission
   check or state mutation that affects the security posture.
9. **Profile-aware** — if the change is profile-sensitive, all three
   profiles (`local-dev`, `self-hosted`, `saas`) are explicitly
   considered. If a profile isn't covered, an icebox story is filed
   for the gap.
10. **No `# TODO:` or `# FIXME:` comments** introduced without a story
    ID and follow-up issue link.

Stories that *cannot* meet a DoD item must explicitly say so under
`Notes:` ("DoD #5 waived — pure-types package, no runtime code").

---

## 6. Story states (informal)

This plan uses checkboxes, not a kanban board. The states are implied:

| Visual cue | State |
|------------|-------|
| Header line as written | `Backlog` (default — refined and ready). |
| `### 🚧 P1-007 …` (pencil emoji) | `In Progress`. |
| `### ✅ P1-007 …` (check emoji) | `Done` — all boxes ticked. |
| `### ~~P1-007~~ …` (strikethrough) | `Cancelled` — superseded; cite reason. |

A `Spike` is `Done` when its written decision lands in `architecture/`
(an ADR or an updated `15-open-questions.md` entry) — not when the
spike's code lands.

---

## 7. Branch & PR convention

| Type | Branch prefix | Example |
|------|---------------|---------|
| Story | `feat/` | `feat/P1-007-api-key-verification` |
| Bugfix to a story already merged | `fix/` | `fix/P1-007-api-key-rotation-race` |
| Spike | `spike/` | `spike/P0-022-mypy-strict-coverage-baseline` |
| Documentation-only | `docs/` | `docs/P0-001-readme-quickstart-edits` |

PR title format:

```
P1-007: Verify API keys against the platform key store
```

PR body must include:
- A link back to the story heading in this file.
- A "How to verify" section pointing at the specific test commands.
- A "Risk" section if the story is `db` or `security` labelled.

---

## 8. Estimation hygiene

- Estimates are **commitments at grooming time**, not a punishment if
  reality differs. If a story actively in progress is going to overrun,
  comment on the PR/story explaining what was missed in grooming.
- Re-estimating mid-flight is allowed once. After that, **split the
  story** rather than re-estimating again.
- The author of an estimate should not also be the sole reviewer of it.
  Either a second contributor agrees with the size during grooming, or
  the story is marked `Spike`.

---

## 9. Cross-story patterns to watch for

When grooming the next sprint, check for these smells:

- **The "and" smell** — "Add X and migrate Y" → two stories.
- **The "polish" smell** — "Improve performance of compiler" →
  unfocused; rewrite as "Reduce compile p95 to <500 ms on 100-node IR
  fixture" so it's measurable.
- **The "future-proofing" smell** — "Add a registry so we can later add
  X" → defer to when X actually lands; build the smallest thing needed
  today.
- **The "epic in disguise" smell** — XL story with three M's hidden in
  the description → split before pulling.
- **The orphan story** — no `References:` field → likely speculative;
  pause and find or write the design doc first.
