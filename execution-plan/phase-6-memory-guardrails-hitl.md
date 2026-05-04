# Phase 6 — Memory + Guardrails + HITL

**Status:** SKELETON — refine before sprint pull.

**Goal:** agents have long-term memory (vector + episodic), are
guarded at input + output, and humans can intervene mid-run via the
HITL gateway.

**Duration target:** 8 weeks.

---

## Section A — Memory layer

### P6-001 — Implement IVectorStore Protocol + PgVectorStore (default)

**Size:** L | **Labels:** memory, backend

- [ ] Protocol covers upsert / similarity search / delete / list.
- [ ] PgVectorStore uses pgvector with HNSW index.
- [ ] Search p95 < 100ms on 1M-vector index.

### P6-002 — Implement QdrantVectorStore (optional alt provider)

**Size:** M | **Labels:** memory, backend, provider

- [ ] Same Protocol.
- [ ] Selected via `provider` qualifier.
- [ ] Conformance tests reuse same suite as PgVector.

### P6-003 — Implement memory IR nodes (read, write) with namespace patterning

**Size:** L | **Labels:** memory, compiler, codegen

- [ ] IR supports `memory_read` + `memory_write` nodes.
- [ ] Namespaces support templating (`session/${user_id}`).
- [ ] Codegen emits LangGraph-compatible memory wrapper.

### P6-004 — Implement embedding provider with caching

**Size:** M | **Labels:** memory, backend

- [ ] AbstractEmbedder Protocol; OpenAI + Cohere implementations.
- [ ] Cache keyed by content hash (Redis).
- [ ] Cache hit reduces embedding cost in test by ≥ 50%.

### P6-005 — Implement episodic store (per-run history in Postgres)

**Size:** M | **Labels:** memory, backend, db

- [ ] Run history queryable by run_id, time range, tenant.
- [ ] Retention policy configurable (default 30 days).
- [ ] Cross-run replay possible (used by P6-018).

---

## Section B — Guardrails

### P6-006 — Implement guardrail Protocol + lifecycle (input + output)

**Size:** M | **Labels:** guardrails, backend

- [ ] Protocol with `check_input(text, ctx)` + `check_output(text,
  ctx)` returning Allow / Deny / Modify.
- [ ] Modify carries the rewritten text + reason.
- [ ] Composable: multiple guardrails chained.

### P6-007 — Implement built-in content-filter guardrail

**Size:** M | **Labels:** guardrails, backend

- [ ] Detects toxicity, jailbreak attempts via configurable provider.
- [ ] Default provider: a small local classifier; OpenAI moderation
  optional.
- [ ] Threshold configurable per workspace.

### P6-008 — Implement built-in PII redaction guardrail

**Size:** M | **Labels:** guardrails, backend

- [ ] Detects emails, phones, addresses, SSNs (regex + ML hybrid).
- [ ] Redacts inline by default; "block" mode optional.
- [ ] Audit log records redactions (count, not content).

### P6-009 — Implement built-in input-length guardrail

**Size:** XS | **Labels:** guardrails, backend

- [ ] Enforces token-budget per workspace tier.
- [ ] Configurable per-agent override.

### P6-010 — Implement user-defined Python guardrail (sandboxed)

**Size:** L | **Labels:** guardrails, backend, security

- [ ] User submits a Python function via the Studio.
- [ ] Sandbox restricts imports + execution time.
- [ ] Failure modes: timeout, unsafe import, exception.

---

## Section C — HITL gateway

### P6-011 — Implement hitl-gateway service skeleton (WebSocket hub)

**Size:** L | **Labels:** backend, hitl

- [ ] Approver clients connect via WS.
- [ ] Routing: each pending checkpoint goes to assigned approver(s).
- [ ] Heartbeat + reconnect handling.

### P6-012 — Implement pending-checkpoint persistence + TTL

**Size:** M | **Labels:** backend, hitl, db

- [ ] Checkpoints persist with state, expected approver, TTL.
- [ ] On TTL: fallback policy (auto-deny / auto-allow / escalate).
- [ ] Resumption restores state on agent re-load.

### P6-013 — Implement approve / reject / modify / timeout APIs

**Size:** M | **Labels:** backend, hitl

- [ ] Each action emits a typed event.
- [ ] Modify includes a JSON patch on the state.
- [ ] Authz: only assigned approvers (or admin) can act.

### P6-014 — Implement Studio HITL inbox (bell + list view)

**Size:** L | **Labels:** frontend, hitl, studio

- [ ] Bell icon shows count of pending checkpoints assigned to user.
- [ ] Inbox lists checkpoints with agent + run context.
- [ ] Open checkpoint: render the runtime state, action buttons.

### P6-015 — Implement per-agent open-checkpoints view

**Size:** M | **Labels:** frontend, hitl, studio

- [ ] Per-agent view of all open checkpoints across runs.
- [ ] Bulk approve/reject (with confirmation).

---

## Section D — Test gates

### P6-016 — E2E: HITL-gated agent (gate triggered → approve in UI → resume)

**Size:** L | **Labels:** e2e, test, hitl

- [ ] Build agent with HITL node.
- [ ] Trigger gate via test input.
- [ ] Approve in Studio (playwright).
- [ ] Agent resumes and completes; final state reflects approval.

### P6-017 — E2E: PII redaction in audit log

**Size:** S | **Labels:** e2e, test, security

- [ ] Send agent input containing email + phone.
- [ ] Audit log shows redaction count, not content.
- [ ] LLM provider logs (where mocked) confirm redacted form sent.

### P6-018 — E2E: cross-session memory recall

**Size:** M | **Labels:** e2e, test, memory

- [ ] Session A writes a fact to memory.
- [ ] Session B (same user) recalls it.
- [ ] Session B (different user) cannot access it.

### P6-019 — Performance test: vector search at 1M vectors

**Size:** M | **Labels:** test, memory

- [ ] Seed 1M vectors.
- [ ] p95 search < 100ms.
- [ ] Memory < 4GB on a single Postgres instance.

---

## Phase 6 acceptance gate

- [ ] All P6 stories `Done`.
- [ ] Memory across two sessions verified.
- [ ] Guardrail audit trail complete.
- [ ] HITL approvals + timeouts both exercised in tests.
