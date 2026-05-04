# 01 — Requirements

## Functional

### F1. Visual block-based agent builder
- Canvas with draggable, connectable nodes (xyflow); nodes are typed.
- Multi-agent topologies first-class:
  - **Swarm** (peer-to-peer hand-off)
  - **Hierarchical** (supervisor + workers)
  - **Fan-out / fan-in** (parallel sub-agents joined by a reducer)
  - **Supervisor** (a "manager" routes input to a sub-agent)
- Node palette includes: `LLM`, `Transform`, `Computation`, `Router`, `Hitl`,
  `Memory`, `ToolCall`, `FanOut`, `FanIn`, `Subgraph`, `CodeExecute`, `HttpCall`.
- Generated-code panel displays current `langgraph` source for the agent.
- Validation panel shows compile errors with click-to-highlight on canvas.
- One-click **Test** runs the current draft against a sample message in a
  scratch workspace.

### F2. YAML definition format with `apiVersion` versioning
- The visual canvas serialises to a canonical YAML document — that is the
  source of truth, not the rendered graph.
- Document carries `apiVersion: builder.dev/v1alpha1` (k8s-style).
- Bidirectional: import a YAML produces an identical canvas.

### F3. Compile pipeline YAML → IR → validated → codegen
- Phases: parse → schema-validate → resolve-refs → type-check → scope-check
  → resolve-credentials → emit IR.
- Errors are structured (`Error` dataclasses with `node_id`, `port_id`,
  `code`, `message`, `severity`).

### F4. Pluggable codegen
- LangGraph backend in v1; CrewAI / AutoGen / DSPy registered but stubbed.
- Plugin via Python entry-point group `builder.codegen_backends`.
- Output is a runnable `uv` project: `pyproject.toml`, `src/`, `tests/`,
  `README.md`, `.env.example`, `Dockerfile`.
- Optional telemetry hook injection (off by default; Q13).

### F5. Runner microservice
- Stateless. On startup it loads agent IRs from Studio API.
- Multi-tenant: serves N agents per pod (Q8) with per-agent bulkheads.
- Exposes simultaneously:
  - **A2A** — `/.well-known/agent-card.json`, JSON-RPC `/a2a` endpoint, SSE.
  - **MCP** — `/mcp` Streamable-HTTP endpoint per agent skills as MCP tools.
  - **OpenAI compat** — `/v1/chat/completions` with SSE streaming, tool_calls.
- Bootstrap-credentials pattern: on first request for agent A, calls
  `credential-store.bootstrap(agent_id=A)` and caches.
- Two execution modes: **chatbot** (SSE streaming) and **task** (async job).

### F6. Credential store
- Vault-backed (KV v2 for storage, Transit for envelope encryption).
- App DB **never** stores secret values, only references (`vault://path/key`).
- `bootstrap(agent_id)` — returns a struct of all secrets the agent needs.
- `export_bundle(agent_id, recipient_pubkey)` — signed encrypted bundle for
  air-gapped runs.

### F7. MCP server management
- UI to register MCP servers (stdio command line **or** Streamable-HTTP URL).
- Tool catalogue auto-discovery: `tools/list`, `resources/list`, `prompts/list`.
- Agents pick tools from catalogue; binding stored in IR.

### F8. Multi-tenancy
- Workspaces = tenants. Row-level isolation by `workspace_id` everywhere.
- Per-workspace Vault namespace, RBAC roles, quotas, regions.
- Plan-based feature flags (`plans` table → feature matrix).

### F9. Standards compliance
- A2A v1.0.0 — agent card, skills, tasks, streaming.
- MCP 2025-11-25 — Streamable-HTTP transport.
- OpenAI Chat Completions — including streaming `tool_calls` deltas.

### F10. Memory layer
- Long-term: vector via `pgvector` (default) or Qdrant (v1.1).
- Short-term key-value: Redis with TTL (per agent / per session).
- Episodic: Postgres JSONB rows partitioned by month.

### F11. RAG (deferred to v1.1, but IR ready)
- IR has `RagNode` type; v1 emits a stub.

### F12. Guardrails
- Pre / post execution interceptors:
  - `ContentFilterGuardrail` (regex / classifier)
  - `PIIDetectorGuardrail`
  - `InputLengthGuardrail`
  - `CustomGuardrail` (user-supplied Python callable, sandboxed in v1.1)
- Hooked via providify `@Decorator` on the LLMProvider Protocol.

### F13. Budget management
- Per-agent and per-workspace; daily / per-call.
- Policies: `block`, `warn`, `notify`.
- Interceptor on `LLMProvider.acomplete()` increments Redis counter
  `budget:workspace:{w}:day:{ymd}` and `budget:agent:{a}:day:{ymd}`.

### F14. Observability
- OpenTelemetry SDK in every service.
- GenAI semconv: `gen_ai.system`, `gen_ai.request.model`,
  `gen_ai.usage.input_tokens`, etc.
- Dataset capture: chat I/O written to S3 partitioned by workspace + month
  (only when agent opted in; F18 / Q14).

### F15. HITL
- IR has `HitlNode`. Compiler emits LangGraph `interrupt()` calls.
- Pause persists checkpoint to Postgres `hitl_checkpoints` (TTL configurable).
- WebSocket gateway pushes assignment to assigned reviewer(s).
- Resume actions: `approve`, `reject`, `modify` (returns edited payload),
  `timeout-fallback` (configurable target).

### F16. Composition
- Internal: an agent can call another agent in the same workspace via
  in-process `RunnerService.invoke(agent_id=…)` (no HTTP roundtrip).
- External: cross-workspace or cross-tenant via A2A.

### F17. In-platform test ergonomics
- "Test" button runs the current draft against a sample message; result
  shown in a side panel with full trace tree and span timings.

### F18. AI copilot — DEFERRED to v1.1.

### F19. Optional telemetry/audit injection in exported code
- Codegen emits hooks that are no-ops unless `BUILDER_TELEMETRY_ENDPOINT`
  is set; users can fully strip them with a `--no-telemetry` flag.

---

## Non-functional

### NF1. Availability
- Studio API: 99.5 % monthly (P3 outages tolerated).
- Runner: 99.9 % per workspace; multi-zone deployment; HPA on RPS.
- HITL Gateway: 99.95 % — losing it pauses runs but doesn't lose state.

### NF2. Latency
- Studio API: p95 < 300 ms for CRUD.
- Runner first-byte (SSE): p95 < 800 ms.
- Compile + codegen: p95 < 5 s for medium graph (≤ 30 nodes).

### NF3. Throughput
- v1 target: 50 concurrent agent runs per runner pod, 1 k chat msgs/sec
  per workspace (mostly LLM-bound).
- HITL gateway: 10 k connected reviewers across all workspaces.

### NF4. Security
- All HTTP TLS-only (HSTS).
- All secrets in Vault. App-layer encryption at rest for sensitive PII columns
  (Postgres `pgcrypto`).
- RBAC roles: `owner`, `admin`, `editor`, `runner`, `reviewer`, `viewer`.
- SOC2-readiness: full audit log of every state-changing API call.

### NF5. Compliance
- GDPR: DSAR endpoints, per-workspace data export, right-to-deletion.
- EU residency: workspaces with `region=eu` constrained to EU regions.
- HIPAA: post-v1; requires BAA with cloud provider.

### NF6. Scalability
- Stateless services scale horizontally on k8s.
- Postgres scaled vertically + read replicas for the studio API.
- Vector store scaled by sharding on `workspace_id`.

### NF7. Maintainability
- Strict CODING_STANDARD.md adherence.
- 80 % unit-test coverage gate; integration tests for every external boundary.
- Codegen golden-file tests prevent unintended template drift.

### NF8. Cost
- v1 target: < $5 / active workspace / month base infra (excluding LLM
  pass-through which is billed to the workspace owner).

### NF9. Developer ergonomics
- `uv sync && docker compose up && uv run pytest -m 'not integration'` should
  bring up a full local stack and pass tests in < 2 min on a developer laptop.

### NF10. Observability ergonomics
- Every error produces a trace ID surfaced to the user.
- HITL pause shows the running trace tree visually.

---

## Constraints (hard)

- Python 3.12+; `from __future__ import annotations` mandatory.
- providify is the only DI container.
- `ruff` + `black` enforced via pre-commit; no manual formatting.
- testcontainers for integration tests; `@pytest.mark.integration` marker.
- Single base exception class per service.
- Frozen dataclasses for value objects, configs, IR nodes.

---

## Out of scope for v1
See `00-overview.md` "What's NOT in the architecture" for the deferred list.
