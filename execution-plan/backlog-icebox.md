# Backlog & Icebox — Post-v1 / V2 Stories

**Status:** UNGROOMED. Titles + source-of-decision only.

These are features the product team has decided are *not* in v1 but
which we want to remember. Pull into a phase file when scheduled.

---

## V1.1 candidates (~3 months post-launch)

| # | Title | Source |
|---|-------|--------|
| IB-001 | Code-execute sandbox (e2b / gVisor / Wasm pick) | [Q4](../architecture/15-open-questions.md) |
| IB-002 | OAuth2 server for generated agents | [Q38](../architecture/15-open-questions.md) |
| IB-003 | Time-bound role assignments | [Q33](../architecture/15-open-questions.md) |
| IB-004 | OpenAI Responses API compat | [Q23](../architecture/15-open-questions.md) |
| IB-005 | WebAuthn for MFA | architectural readiness preserved |
| IB-006 | CrewAI codegen backend | [Q17](../architecture/15-open-questions.md) |
| IB-007 | Qdrant vector store option | [Q11](../architecture/15-open-questions.md) |
| IB-008 | Additional auth providers (WorkOS, Clerk) for SaaS | [Q5](../architecture/15-open-questions.md) deferred |
| IB-009 | Dedicated runner pools (per workspace) | [Q8](../architecture/15-open-questions.md) |
| IB-010 | Replay-from-prod tooling | [arch/11](../architecture/11-testing-strategy.md) |
| IB-011 | Built-in dataset collection from prod runs | feature gap |
| IB-012 | Programmatic CLI for full agent lifecycle | dogfood ask |

---

## V2 / longer term

| # | Title | Source |
|---|-------|--------|
| IB-101 | AI copilot for agent generation | [Q24](../architecture/15-open-questions.md) |
| IB-102 | Plugin marketplace | [Q26](../architecture/15-open-questions.md) |
| IB-103 | Mobile HITL app (iOS/Android) | [Q25](../architecture/15-open-questions.md) |
| IB-104 | Multi-region SaaS | future |
| IB-105 | Studio multiplayer editing (Yjs/CRDT) | [Q20](../architecture/15-open-questions.md) |
| IB-106 | Air-gapped ergonomics revisit (connector packs) | [Q47](../architecture/15-open-questions.md) |
| IB-107 | OPA sidecar option for ABAC | [Q31 alt](../architecture/15-open-questions.md) |
| IB-108 | AutoGen / DSPy codegen backends | [Q17](../architecture/15-open-questions.md) |
| IB-109 | Compliance pursuits — SOC2, ISO 27001, HIPAA-ready | [Q28](../architecture/15-open-questions.md) |
| IB-110 | Workflow visual debugger (time-travel) | UX wishlist |
| IB-111 | Built-in evaluation harness with LLM-as-judge | UX wishlist |
| IB-112 | Cost optimisation advisor (model routing recommendations) | UX wishlist |

---

## Speculative / parking lot

Ideas without strong evidence. Keep here so they're not lost; promote
to V1.1 / V2 only with a data-backed proposal.

- Prompt-versioning + A/B testing harness with statistical lift.
- "Agent → A2A connector" auto-publish to a public registry.
- Self-improving agent loop (RLAIF) as a first-class node type.
- WebSocket-based live tail of any agent's execution.
- "Replay-with-different-LLM-provider" diff tooling (regression
  guard against provider drift).
- Built-in tracing alignment with OpenInference & OpenLLMetry.
- Agent-as-MCP-server publish flow with per-tenant auth proxy.
- "Soft delete with auto-restore" for accidental destructive
  operations (covers user error, not malicious).

---

## How to promote a story from icebox to a phase

1. Make sure the case is documented (data, customer asks, strategic
   alignment) — link from the table or the speculative section.
2. Add a story block in the chosen `phase-N-*.md` with full template.
3. Strike through the icebox row with a link to the new story:
   `~~IB-001~~ → P10-014`.
4. Don't delete from icebox — strike through is durable history.
