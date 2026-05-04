# Architecture Decision Records

This directory contains Architecture Decision Records (ADRs) for the Builder platform.
Each ADR documents a significant architectural decision, its context, and its consequences.

ADRs are numbered sequentially and never deleted — superseded decisions are marked
`Superseded by ADR-XXXX` in their Status field. This gives us a complete history of
why the architecture looks the way it does.

---

## Format

Every ADR follows this template:

```markdown
# ADR-NNNN: Short Title

**Date:** YYYY-MM-DD
**Status:** Proposed | Accepted | Rejected | Deprecated | Superseded by ADR-XXXX

## Context

What is the situation that requires a decision? What forces are at play?
What constraints or requirements must be satisfied?
Describe the problem, not the solution.

## Decision

What decision was made? State it clearly in the active voice:
"We will use X" or "We will not use Y because...".

Include enough detail that a reader can understand what was decided
without having to read the code.

## Consequences

What are the results of this decision?

### Positive consequences
- ✅ Benefit 1
- ✅ Benefit 2

### Negative consequences / trade-offs
- ❌ Drawback 1
- ❌ Drawback 2

### Alternatives considered
Briefly describe alternatives that were considered and why they were rejected.
```

---

## Index

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [ADR-0001](0001-execution-plan-structure.md) | Execution plan structure — detailed phases 0–3, skeleton phases 4–9 | Accepted | 2026-05-04 |

---

## When to write an ADR

Write an ADR when:
- A decision will be hard to reverse (adding a protocol, choosing a framework)
- A decision will be surprising to future contributors
- There are non-obvious trade-offs that should be understood
- Multiple options were considered and the rejected ones are worth documenting

You do NOT need an ADR for:
- Routine implementation choices (which file a class goes in)
- Decisions already fully described in the architecture docs
- Trivial bug fixes or dependency upgrades

---

## Process

1. Copy the template above into a new file `NNNN-short-slug.md`
2. Fill in all sections
3. Set Status to `Proposed`
4. Open a PR — discussion happens in the PR comments
5. After merging, update the Index table in this README
6. When accepted, set Status to `Accepted` and the date to the merge date
