# ADR-0001: Execution plan structure — detailed phases 0–3, skeleton phases 4–9

**Date:** 2026-05-04
**Status:** Accepted

## Context

The Builder platform is a complex system with many interdependent components:
multi-tenant agent execution, a visual canvas editor, HITL workflows, MCP/A2A
interoperability, observability pipelines, and a security model spanning
authentication, authorization, secrets, and KMS.

When writing the execution plan, we faced a choice:

1. **Detail all phases upfront** — write complete story lists with acceptance
   criteria for Phases 0–9 before any code exists.

2. **Detail phases just-in-time** — write detailed stories only for the current
   and next phase; keep future phases as skeletons until we understand the
   problem better.

3. **No phases at all** — write stories ad-hoc as features are requested.

Software projects of this complexity routinely discover that detailed upfront
planning for months-ahead work is waste: the designs change as early phases
reveal constraints, integration points, and performance characteristics that
were not visible from the planning horizon.

Specifically, Phases 4–9 depend heavily on:
- The exact shape of the IR (`core_types`) — not finalized until Phase 0–1
- Codegen template architecture — not finalized until Phase 2
- Runner execution model — validated experimentally in Phase 3
- Security boundary decisions — informed by HITL and multi-tenancy learnings

Planning Phases 4–9 in the same detail as Phases 0–3 would produce plans that
need significant revision before they could be executed. The effort is better
spent executing and learning from Phases 0–3.

## Decision

We will use a **progressive refinement** structure for the execution plan:

- **Phases 0–3** are written with full story detail: size estimates, acceptance
  criteria, dependency graphs, and references to architecture docs. These can
  be executed directly by contributors without additional planning work.

- **Phases 4–9** exist as skeleton phases: high-level epic descriptions and a
  rough story list without acceptance criteria. They will be detailed one phase
  at a time, just before that phase begins, using learnings from the preceding
  phases.

The refinement trigger: when a phase reaches 80% completion (by story count),
the tech lead writes the detailed story list for the next phase.

## Consequences

### Positive consequences

- ✅ Planning effort is applied where it delivers value (phases 0–3 which
  are imminent) rather than speculative future work
- ✅ Later phases incorporate real architecture decisions made during earlier
  phases — no rework of plan documents that were written before the constraints
  were known
- ✅ Contributors working on Phase 0 have complete, actionable stories and do
  not need to ask for clarification
- ✅ The skeleton structure is visible in the repo from day one — stakeholders
  can see the overall shape of the roadmap without being given false precision
  about Phase 7 delivery dates

### Negative consequences / trade-offs

- ❌ Stakeholders cannot get a full list of Phase 5 acceptance criteria today —
  this requires explicit communication that later phases are not yet detailed
- ❌ Capacity planning beyond Phase 3 is approximate — team size and velocity
  assumptions embedded in Phase 4+ story points may need revision
- ❌ Dependencies between Phase 3 and Phase 4 stories must be re-examined when
  Phase 4 is detailed — some Phase 3 designs may need adjustment

### Alternatives considered

**Detail all phases upfront**
Rejected because the IR shape, codegen architecture, and runner execution model
are architectural unknowns that Phase 0–3 will resolve. Writing 200 detailed
stories for Phase 4–9 today would require major revision after Phase 2.

**No phases — rolling backlog**
Rejected because the project has clear technical dependencies (you cannot build
the runner before you have an IR, cannot build codegen before compiler). A
phase structure makes these dependencies visible and prevents thrashing.

**Phases 0–1 detailed, 2+ skeleton**
Considered and rejected in favour of 0–3 because Phase 2 (compiler + codegen)
and Phase 3 (runner + observability) are technically well-understood enough to
plan now. Stopping at Phase 1 would leave a planning gap during which Phase 2
work would begin without acceptance criteria.
