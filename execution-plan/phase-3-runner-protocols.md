# Phase 3 — Runner + Protocol Surface (A2A + MCP + OpenAI-compatible)

**Goal:** a published agent is deployable into a runner instance and
reachable through three concurrent protocols on the same agent
identity. Every external call (LLM, tool, MCP, sub-agent) flows
through the `MediatedCallExecutor`, where budget, telemetry, audit,
and guardrails are enforced.

**Duration target:** 8 weeks. Phase 3 is the heart of the runtime —
the largest single behavioral surface in the platform.

> All stories inherit the
> [Definition of Done](./00-conventions.md#5-definition-of-done---applies-to-every-story).

---

## Section A — Runner core

### P3-001 — Define runner_core agent loader Protocol

**Epic:** P3 — Runner & Protocols
**Size:** S
**Labels:** runner, backend, di
**Depends on:** P0-012, P2-017
**Touches:** `packages/runner_core/src/runner_core/loader.py`
**References:** [tech-design/packages/runner_core.md](../tech-design/packages/runner_core.md)

**Goal:** an abstraction that loads an agent definition from the registry and produces an executable.

**Description:** `AgentLoader.load(deployment_id) -> RunnableAgent`.
Loader fetches IR + generated bundle + credentials from the registry,
imports the bundle dynamically (in an isolated module namespace so
multiple agents coexist), and returns a `RunnableAgent` wrapping
the imported `build_graph()`.

**Acceptance criteria:**
- [ ] Two deployments with conflicting module names load
  independently (verified via separate `sys.modules` namespaces).
- [ ] Reload (re-deployment) of an agent works without process
  restart.
- [ ] Failed import → `AgentLoadError` with bundle hash + trace.

---

### P3-002 — Implement RunnableAgent execution wrapper

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** runner, backend
**Depends on:** P3-001
**Touches:** `packages/runner_core/src/runner_core/runnable.py`
**References:** [tech-design/packages/runner_core.md](../tech-design/packages/runner_core.md)

**Goal:** `RunnableAgent.invoke(input, ctx)` and `RunnableAgent.stream(input, ctx)` execute the loaded graph with the right state, callbacks, and isolation.

**Description:** Wraps the LangGraph `CompiledGraph` with: run-id
generation, `TenantContext` propagation, OTel root span, callbacks
that drive HITL/audit/budget. `stream()` yields `RunEvent`s (an
internal envelope) that protocol adapters translate.

**Acceptance criteria:**
- [ ] `invoke` returns final state.
- [ ] `stream` yields events incrementally; consumer can cancel.
- [ ] Two concurrent invocations of the same agent don't share
  state.
- [ ] Failed invocation produces a typed `RunFailedError`.

---

### P3-003 — Implement MediatedCallExecutor

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** runner, backend, security
**Depends on:** P3-002
**Touches:** `packages/runner_core/src/runner_core/executor.py`
**References:** [arch/09-security.md §12.2](../architecture/09-security.md), [tech-design/packages/runner_core.md](../tech-design/packages/runner_core.md)

**Goal:** every outbound call (tool, MCP, sub-agent) flows through one Executor that runs the cross-cutting concerns in a fixed order.

**Description:** `MediatedCallExecutor.call(spec, input)` resolves the
target (tool / MCP / sub-agent) → applies guardrails (P6) → consults
budget → emits OTel span → emits audit event → invokes target →
records result (cost, latency) → reapplies output guardrails. Order
is fixed per ADR — change requires an ADR update.

**Acceptance criteria:**
- [ ] All four interceptor classes from
  `providify_extensions/interceptors/` are invoked in declared order.
- [ ] Test: tool call exceeding budget short-circuits before invoke.
- [ ] Test: tool call past guardrails has the call attempted; output
  guardrail can still redact.
- [ ] Audit log entry has `mediated_call_kind`, `target_id`,
  `cost_estimated_usd`, `latency_ms`.

---

### P3-004 — Wire BudgetInterceptor + TelemetryInterceptor + AuditInterceptor into runner

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** runner, observability, backend
**Depends on:** P3-003, P0-011
**Touches:** `packages/runner_core/src/runner_core/di.py`, `packages/budget/src/builder_budget/`
**References:** [tech-design/packages/runner_core.md](../tech-design/packages/runner_core.md), [arch/10-observability-and-budget.md](../architecture/10-observability-and-budget.md)

**Goal:** the interceptor skeletons from P0-011 become real, enforcing budget + emitting telemetry + writing audit.

**Description:** `BudgetInterceptor` consults
`packages/budget`'s store with `(tenant_id, period, scope)` and
denies if exceeded. `TelemetryInterceptor` adds GenAI semantic
attributes per `10-observability-and-budget.md`. `AuditInterceptor`
emits to NATS for the `audit-writer` consumer.

**Acceptance criteria:**
- [ ] BudgetInterceptor blocks a tool call when budget is exceeded.
- [ ] TelemetryInterceptor span has attributes
  `gen_ai.system`, `gen_ai.request.model`, `gen_ai.usage.*`.
- [ ] AuditInterceptor emits entries on every mediated call.
- [ ] Order verified by an integration test using a fake target.

---

### P3-005 — Implement runner service main + agent-pool manager

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** runner, backend
**Depends on:** P3-001, P3-002
**Touches:** `services/runner/src/runner/main.py`, `…/pool.py`
**References:** [arch/05-services/runner.md](../architecture/05-services/runner.md), [arch/15-open-questions.md Q8](../architecture/15-open-questions.md)

**Goal:** the runner service holds a per-deployment agent pool, loading on demand and idle-evicting after TTL.

**Description:** `AgentPool` is in-process (single tenant per process
optional in v2). New deployment → load → cache. Idle TTL = 30 min.
Eviction on memory pressure. Health endpoint reports pool size.

**Acceptance criteria:**
- [ ] First call: cold-load latency measurable (target < 5s on
  representative fixture).
- [ ] Second call: hot, < 50 ms overhead.
- [ ] Pool eviction reclaims memory (RSS drop measured).
- [ ] `/runner/pool` admin endpoint shows currently-loaded agents.

---

## Section B — A2A protocol surface

### P3-006 — Implement A2A AgentCard endpoint

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** protocol, backend, runner
**Depends on:** P3-005
**Touches:** `services/runner/src/runner/protocols/a2a/agent_card.py`, `packages/a2a/src/a2a/types/agent_card.py`
**References:** [arch/06-protocols/a2a.md](../architecture/06-protocols/a2a.md), [tech-design/packages/a2a.md](../tech-design/packages/a2a.md) (write if missing)

**Goal:** `GET /.well-known/agent-card.json` returns the canonical A2A AgentCard for the current agent.

**Description:** AgentCard derived from IR: name, description, url,
input/output modalities, skills (one per top-level "intent" exposed),
auth schemes (defaults to platform JWT). Versioned with API_VERSION.

**Acceptance criteria:**
- [ ] AgentCard validates against the official A2A schema.
- [ ] Two deployments produce different AgentCards.
- [ ] Endpoint is publicly reachable (no auth on the card itself).
- [ ] Cards include `auth.bearer` describing platform JWT
  requirements.

---

### P3-007 — Implement A2A POST /a2a/v1/tasks (sync + queued)

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** protocol, backend, runner
**Depends on:** P3-006
**Touches:** `packages/a2a/src/a2a/server.py`, `services/runner/src/runner/protocols/a2a/tasks.py`
**References:** [arch/06-protocols/a2a.md](../architecture/06-protocols/a2a.md)

**Goal:** A2A clients can submit a task and receive a task id.

**Description:** Validates the A2A request envelope. Resolves the
selected skill to an IR entry point. Persists a `Task` row. Synchronous
short tasks return final result; longer ones return a queued state +
poll URL. `streaming=true` opens an SSE channel via P3-008.

**Acceptance criteria:**
- [ ] Task creation persists in `runs` (Postgres).
- [ ] Sync mode handles tasks ≤ 5s.
- [ ] Async mode returns `state: queued` with a `task_id`.
- [ ] Task is auth-required (platform JWT).
- [ ] `tenant_id` derived from JWT — cross-tenant task creation
  rejected.

---

### P3-008 — Implement A2A SSE streaming for task events

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** protocol, backend, runner
**Depends on:** P3-007
**Touches:** `packages/a2a/src/a2a/streaming.py`
**References:** [arch/06-protocols/a2a.md](../architecture/06-protocols/a2a.md)

**Goal:** `POST /a2a/v1/tasks?streaming=true` opens an SSE stream that emits the agent's progress events.

**Description:** Convert internal `RunEvent`s to A2A
`TaskStatusUpdate` / `TaskMessage` / `TaskArtifactUpdate` events.
Heartbeat every 15s. Client cancellation halts the run.

**Acceptance criteria:**
- [ ] Streamed events are valid A2A envelope schemas.
- [ ] Cancellation propagates within 1s.
- [ ] Heartbeats prevent intermediary timeouts.
- [ ] Stream ends with `TaskCompleted` or `TaskFailed`.

---

### P3-009 — Implement A2A GET /a2a/v1/tasks/{id} (poll + history)

**Epic:** P3 — Runner & Protocols
**Size:** S
**Labels:** protocol, backend, runner
**Depends on:** P3-007
**Touches:** `services/runner/src/runner/protocols/a2a/tasks.py`
**References:** [arch/06-protocols/a2a.md](../architecture/06-protocols/a2a.md)

**Goal:** clients can poll for task status + history without SSE.

**Description:** Returns `Task` with current state + array of past
events. Pagination if history > 100 events.

**Acceptance criteria:**
- [ ] Poll on a running task returns latest state.
- [ ] Poll on an unknown task returns 404.
- [ ] Cross-tenant access returns 404 (not 403 — leaks existence).
- [ ] Pagination cursor works.

---

## Section C — MCP protocol surface

### P3-010 — Implement mcp_server: streamable HTTP transport

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** protocol, backend, runner
**Depends on:** P3-005
**Touches:** `packages/mcp_server/src/mcp_server/app.py`, `…/jsonrpc.py`, `…/session.py`
**References:** [arch/06-protocols/mcp.md](../architecture/06-protocols/mcp.md), [tech-design/packages/mcp_server.md](../tech-design/packages/mcp_server.md) (write if missing)

**Goal:** the runner exposes MCP over HTTP with session management.

**Description:** Implement Streamable HTTP transport per MCP spec.
Sessions tracked via `MCP-Session-Id`. JSON-RPC framing. Server
announces tools/resources/prompts on `initialize`.

**Acceptance criteria:**
- [ ] `initialize` handshake works with the official MCP SDK client.
- [ ] Session resumption with the same `MCP-Session-Id` works after
  network blips.
- [ ] Spec compliance: at least 5 standard tests from the MCP test
  suite pass.

---

### P3-011 — Implement mcp_server: tools/list + tools/call handlers

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** protocol, backend, runner
**Depends on:** P3-010, P3-003
**Touches:** `packages/mcp_server/src/mcp_server/handlers/tools.py`
**References:** [arch/06-protocols/mcp.md](../architecture/06-protocols/mcp.md)

**Goal:** tools defined in the agent IR are exposed via MCP `tools/list` + `tools/call`.

**Description:** Map each IR tool node to an MCP tool definition
(name, description, JSON schema). `tools/call` flows through
`MediatedCallExecutor` so authz/budget/audit apply.

**Acceptance criteria:**
- [ ] An MCP-enabled client (e.g. Claude Desktop config) lists the
  agent's tools.
- [ ] Calling a tool produces output matching the JSON schema.
- [ ] Authorization enforced — unauthorized client gets a typed JSON-
  RPC error.

---

### P3-012 — Implement mcp_server: resources/list + resources/read handlers

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** protocol, backend, runner
**Depends on:** P3-010
**Touches:** `packages/mcp_server/src/mcp_server/handlers/resources.py`
**References:** [arch/06-protocols/mcp.md](../architecture/06-protocols/mcp.md)

**Goal:** the agent's memory namespaces are exposed as MCP resources (read-only by default).

**Description:** Each memory namespace declared in IR maps to an MCP
resource. `resources/read` returns the namespace's entries (paginated).
Writes via MCP are forbidden in v1 (memory writes are agent-internal).

**Acceptance criteria:**
- [ ] Resources list reflects IR declarations.
- [ ] Read returns paginated content.
- [ ] Write attempts return 405-equivalent JSON-RPC error.

---

### P3-013 — Implement mcp_server: prompts/list + prompts/get handlers

**Epic:** P3 — Runner & Protocols
**Size:** S
**Labels:** protocol, backend, runner
**Depends on:** P3-010
**Touches:** `packages/mcp_server/src/mcp_server/handlers/prompts.py`
**References:** [arch/06-protocols/mcp.md](../architecture/06-protocols/mcp.md)

**Goal:** the agent's named prompts (a curated subset) are exposed via MCP `prompts/list` + `prompts/get`.

**Description:** Only prompts marked `expose_via_mcp=true` in IR are
listed. Variables in prompts become MCP `Argument`s.

**Acceptance criteria:**
- [ ] Listed prompts match the IR-marked subset.
- [ ] `prompts/get` with arguments substitutes variables and returns
  formatted prompt.
- [ ] Unmarked prompts are not accessible.

---

## Section D — OpenAI-compatible surface

### P3-014 — Implement openai_compat: POST /v1/chat/completions (sync)

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** protocol, backend, runner
**Depends on:** P3-002
**Touches:** `packages/openai_compat/src/openai_compat/server.py`, `…/types.py`, `…/tool_call_mapper.py`
**References:** [arch/06-protocols/openai-compat.md](../architecture/06-protocols/openai-compat.md), [tech-design/packages/openai_compat.md](../tech-design/packages/openai_compat.md) (write if missing)

**Goal:** the agent is reachable via OpenAI's `chat/completions` envelope.

**Description:** Validate `ChatCompletionRequest`. Map the messages
into the agent's `LlmMessage` input. After invocation, map back to
`ChatCompletionResponse`. `tool_calls` round-trip via mapper.
`model` field is interpreted as agent identifier (e.g.,
`builder/triage-bot:v3`).

**Acceptance criteria:**
- [ ] `curl` with OpenAI request shape returns valid response.
- [ ] `tool_calls` work both ways.
- [ ] Standard OpenAI SDK can invoke the endpoint with no patches.
- [ ] Unknown model id returns 404 in OpenAI's error envelope.

---

### P3-015 — Implement openai_compat: SSE streaming (chat.completions.delta)

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** protocol, backend, runner
**Depends on:** P3-014
**Touches:** `packages/openai_compat/src/openai_compat/streaming.py`
**References:** [arch/06-protocols/openai-compat.md](../architecture/06-protocols/openai-compat.md)

**Goal:** `stream=true` returns `data: {...}\n\n` chunks until `data: [DONE]\n\n`.

**Description:** Translate `RunEvent`s to OpenAI delta envelopes.
Tool-call deltas are split incrementally (function-name first, then
arguments token-by-token).

**Acceptance criteria:**
- [ ] OpenAI SDK in streaming mode receives correct chunk format.
- [ ] Tool-call deltas reconstruct to the same call object as
  non-streaming.
- [ ] Stream ends with `[DONE]`.
- [ ] Cancellation propagates within 1s.

---

### P3-016 — Implement openai_compat tool-call mapper (round-trip)

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** protocol, backend
**Depends on:** P3-014
**Touches:** `packages/openai_compat/src/openai_compat/tool_call_mapper.py`
**References:** [arch/06-protocols/openai-compat.md](../architecture/06-protocols/openai-compat.md)

**Goal:** OpenAI tool_call objects round-trip losslessly with our internal `MediatedCallExecutor`.

**Description:** Map name + arguments JSON. Result becomes a `tool`
message. Errors become a tool message with `error` field. Function-
calling-only fallback handled (`functions` instead of `tools`).

**Acceptance criteria:**
- [ ] Round-trip on 3 representative tools.
- [ ] Missing required argument → OpenAI-style error envelope.
- [ ] Tool error → tool message with `error.type`, `error.message`.

---

## Section E — Studio integration

### P3-017 — Implement studio "Deploy" action (BFF + UI button)

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** studio, frontend, backend
**Depends on:** P2-019, P3-005
**Touches:** `services/studio-api/src/studio_api/routes/deploy.py`, `frontend/src/pages/Agent/DeployButton.tsx`
**References:** [tech-design/services/studio-api.md](../tech-design/services/studio-api.md)

**Goal:** clicking "Deploy" in Studio publishes a version + asks the runner to load it.

**Description:** BFF endpoint creates an `agent_deployment` row,
uploads the bundle to object storage, fires
`AgentDeploymentRequested` on NATS. Runner consumer picks up + loads.
Studio polls for deployment status and shows "Deploying / Ready /
Failed".

**Acceptance criteria:**
- [ ] Deploy → ready transition observed in UI within 30s.
- [ ] Failed deploy shows error in UI.
- [ ] Authz enforced: viewer cannot deploy.
- [ ] Audit log entry per deployment attempt.

---

### P3-018 — Implement studio "Test" tab (chat UI + live trace)

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** studio, frontend
**Depends on:** P3-017, P3-014
**Touches:** `frontend/src/pages/Agent/TestTab.tsx`, `frontend/src/components/TracePanel.tsx`
**References:** [arch/08-frontend/](../architecture/08-frontend/)

**Goal:** users can chat with the deployed agent in-browser and see live trace.

**Description:** Chat UI streams via OpenAI-compat + EventSource.
Trace panel consumes a complementary OTel-derived stream
(`/api/v1/runs/{id}/trace`). Step mode pauses between each LangGraph
node — uses LangGraph's debug interrupts.

**Acceptance criteria:**
- [ ] Streaming responses render incrementally.
- [ ] Trace panel shows nodes as they execute.
- [ ] Step mode toggle works (resumes via API call).
- [ ] Chat history persists per session in browser local storage.

---

## Section F — Test gates

### P3-019 — Conformance tests: A2A SDK against runner

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** e2e, test, protocol
**Depends on:** P3-007, P3-008, P3-009
**Touches:** `tests/e2e/test_a2a_conformance.py`
**References:** [arch/06-protocols/a2a.md](../architecture/06-protocols/a2a.md)

**Goal:** the official A2A client SDK works against our runner with no patches.

**Description:** Use the published A2A SDK in test code. Discover
agent via card. Submit task. Stream events. Cancel. Re-poll.

**Acceptance criteria:**
- [ ] All SDK happy-path examples succeed.
- [ ] Cancel-and-resume flow works.
- [ ] Cross-tenant access fails with 404.

---

### P3-020 — Conformance tests: MCP SDK against runner

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** e2e, test, protocol
**Depends on:** P3-010, P3-011, P3-012, P3-013
**Touches:** `tests/e2e/test_mcp_conformance.py`
**References:** [arch/06-protocols/mcp.md](../architecture/06-protocols/mcp.md)

**Goal:** the official MCP client SDK works against our server.

**Description:** Initialize. List tools/resources/prompts. Call a
tool. Read a resource. Get a prompt. Disconnect + reconnect (session
resume).

**Acceptance criteria:**
- [ ] All SDK initialize + list/read calls succeed.
- [ ] At least one tool call returns expected result.
- [ ] Session resume after disconnect works.

---

### P3-021 — Conformance tests: OpenAI SDK against runner

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** e2e, test, protocol
**Depends on:** P3-014, P3-015, P3-016
**Touches:** `tests/e2e/test_openai_compat.py`
**References:** [arch/06-protocols/openai-compat.md](../architecture/06-protocols/openai-compat.md)

**Goal:** the official `openai` Python SDK works against our endpoint.

**Description:** Configure `OpenAI(base_url=...)` against runner.
Run sync + streaming + tool-calling examples.

**Acceptance criteria:**
- [ ] All three modes succeed.
- [ ] Tool-call round-trip is correct.
- [ ] Error envelopes match OpenAI's format.

---

### P3-022 — Integration test: same agent, three protocols, identical behavior

**Epic:** P3 — Runner & Protocols
**Size:** L
**Labels:** e2e, test, protocol
**Depends on:** P3-019, P3-020, P3-021
**Touches:** `tests/e2e/test_tri_protocol_parity.py`
**References:** [arch/13-roadmap.md Phase 3 acceptance](../architecture/13-roadmap.md)

**Goal:** the same input, on the same agent, returns equivalent output across A2A, MCP, and OpenAI-compat.

**Description:** Parametrised: input → 3 protocols → outputs are
semantically equivalent (modulo envelope). Uses a deterministic-LLM
agent so outputs are byte-stable.

**Acceptance criteria:**
- [ ] All three protocols produce equivalent core output.
- [ ] Latency comparable (within 30 % across protocols).
- [ ] Audit log shows three runs of the same logical agent.

---

### P3-023 — Load test: runner handles 100 RPS on small fixture

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** test, runner, observability
**Depends on:** P3-005
**Touches:** `tests/load/runner_locust.py`
**References:** [arch/11-testing-strategy.md §load](../architecture/11-testing-strategy.md)

**Goal:** the runner sustains a target load with documented headroom.

**Description:** Locust scenario: 100 RPS for 10 minutes against a
mocked-LLM agent. Capture p50/p95/p99/RPS, error rate, memory growth.

**Acceptance criteria:**
- [ ] p95 < 500ms; error rate < 0.1 %.
- [ ] Memory growth < 50MB over 10 min (no leak).
- [ ] Results checked in to `tools/baselines/runner-load.json` for
  regression tracking.

---

### P3-024 — E2E test: deploy → test in Studio → call externally

**Epic:** P3 — Runner & Protocols
**Size:** M
**Labels:** e2e, test, studio
**Depends on:** P3-017, P3-018
**Touches:** `tests/e2e/test_deploy_test_external.py`
**References:** [arch/13-roadmap.md Phase 3 acceptance](../architecture/13-roadmap.md)

**Goal:** the Studio "build → deploy → test" loop is exercised end-to-end with an external client also able to call.

**Description:** Studio: open agent → deploy → wait ready → run test
chat. External: hit OpenAI endpoint with same input. Both succeed.

**Acceptance criteria:**
- [ ] Studio test chat shows streamed output.
- [ ] External OpenAI client sees equivalent output.
- [ ] Audit log shows both runs distinctly.

---

## Phase 3 acceptance gate

Phase 3 is `Done` when:

- [ ] All 24 stories above show `Done`.
- [ ] Three protocol conformance suites green.
- [ ] Tri-protocol parity test green.
- [ ] Load test baseline checked in.
- [ ] Studio test panel works for streaming + step modes.

When green, mark this file `STATUS: ✅ DONE` and refine
[`phase-5-credentials-mcp.md`](./phase-5-credentials-mcp.md).
