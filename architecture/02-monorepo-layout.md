# 02 — Monorepo Layout

> Goal: a reader of this doc can `mkdir -p` the entire repo and start filling
> in real code. Tooling: `uv` workspaces, `ruff`, `pytest`, `pre-commit`.

---

## Top-level

```
builder/
├── pyproject.toml                     ← workspace root (defines members)
├── uv.lock
├── .pre-commit-config.yaml
├── ruff.toml
├── CODING_STANDARD.md                 ← already exists
├── README.md
├── Makefile
├── .env.example
├── docker-compose.yml                 ← dev stack: pg, redis, vault, nats, otel
├── .github/
│   └── workflows/
│       ├── ci.yml                     ← lint + unit + integration matrix
│       ├── codegen-golden.yml         ← regenerates and diffs golden bundles
│       └── docker-publish.yml
├── architecture/                      ← this folder
├── packages/                          ← shared libraries (pure logic)
├── services/                          ← deployable processes
├── frontend/                          ← React app
├── infra/                             ← Helm, Terraform, k8s manifests
└── tools/                             ← dev utilities (regen-golden, schema-dump)
```

### Root `pyproject.toml`

```toml
[project]
name = "builder-monorepo"
version = "0.0.0"
requires-python = ">=3.12"

[tool.uv.workspace]
members = [
    "packages/*",
    "services/*",
    "tools/*",
]

[tool.uv]
dev-dependencies = [
    "ruff>=0.6",
    "pytest>=8",
    "pytest-asyncio>=0.24",
    "testcontainers>=4",
    "mypy>=1.11",
    "pre-commit>=3.7",
]

[tool.ruff]
target-version = "py312"
line-length = 100

[tool.ruff.lint]
select = ["E","F","W","I","N","UP","B","ASYNC","S","C4","PIE","RET","SIM","TID","TCH"]
ignore = ["E501"]   # black handles line length

[tool.pytest.ini_options]
asyncio_mode = "auto"
markers = [
    "integration: integration tests using testcontainers (run with -m integration)",
    "golden: codegen golden-file tests",
    "slow: tests that may take >5s",
]
```

---

## `packages/` — shared libraries (no I/O at top level)

Pure-logic libraries. Imported by services. No FastAPI or DB driver here.

```
packages/
├── core_types/                        ← single source of truth for ALL shared types
│   ├── pyproject.toml
│   ├── src/core_types/
│   │   ├── __init__.py
│   │   ├── ir/
│   │   │   ├── __init__.py
│   │   │   ├── nodes.py               ← LlmNode, RouterNode, HitlNode, … (frozen)
│   │   │   ├── edges.py               ← Edge, ConditionalEdge
│   │   │   ├── graph.py               ← AgentGraph (frozen) — the IR root
│   │   │   ├── ports.py               ← InputPort / OutputPort, type tags
│   │   │   ├── refs.py                ← CredentialRef, McpToolRef, MemoryRef
│   │   │   └── version.py             ← API_VERSION constants
│   │   ├── yaml_schema/
│   │   │   ├── __init__.py
│   │   │   ├── v1alpha1.json          ← THE JSON Schema
│   │   │   └── loader.py              ← parses + validates
│   │   ├── tenant.py                  ← TenantContext (workspace_id, region, plan)
│   │   ├── identifiers.py             ← AgentId, WorkspaceId, McpServerId (NewType)
│   │   ├── enums.py                   ← Scope, Region, Plan, ExecutionMode
│   │   ├── errors.py                  ← BuilderCoreError + subclasses
│   │   └── py.typed
│   └── tests/
│       ├── conftest.py
│       ├── test_ir_nodes.py
│       ├── test_yaml_loader.py
│       └── golden/
│           └── valid_swarm_v1alpha1.yaml
│
├── providify_extensions/              ← reusable @Configuration, qualifiers, interceptors
│   ├── src/providify_extensions/
│   │   ├── qualifiers.py              ← @Qualifier classes (OpenAI, Anthropic, …)
│   │   ├── stereotypes.py             ← @Stereotype combinations (e.g. @TenantSingleton)
│   │   ├── interceptors/
│   │   │   ├── budget.py              ← BudgetInterceptor
│   │   │   ├── telemetry.py           ← TelemetryInterceptor (OTel spans)
│   │   │   ├── audit.py               ← AuditInterceptor
│   │   │   └── tx.py                  ← TransactionInterceptor (sqlalchemy)
│   │   ├── decorators/
│   │   │   └── guardrail.py           ← @Decorator wrapping LLMProvider
│   │   ├── events/
│   │   │   └── base.py                ← BuilderEvent base + helpers
│   │   └── lifecycle/
│   │       └── kubernetes_probes.py   ← @PostConstruct hook for /readyz wiring
│   └── tests/
│
├── llm_gateway/                       ← LLMProvider Protocol + impls
│   ├── src/llm_gateway/
│   │   ├── protocol.py                ← AbstractLLMProvider (ABC) + Protocol
│   │   ├── messages.py                ← Message, ToolCall, frozen
│   │   ├── streaming.py               ← StreamChunk, ChunkAggregator
│   │   ├── providers/
│   │   │   ├── openai.py
│   │   │   ├── anthropic.py
│   │   │   ├── bedrock.py
│   │   │   ├── ollama.py
│   │   │   ├── langchain_adapter.py   ← wraps any langchain BaseChatModel
│   │   │   └── di.py                  ← @Configuration LlmProvidersConfig
│   │   ├── tokenizers.py              ← tiktoken-based input estimator
│   │   └── errors.py
│   └── tests/
│
├── memory/                            ← vector + KV + episodic
│   ├── src/memory/
│   │   ├── vector/
│   │   │   ├── store.py               ← AbstractVectorStore (ABC)
│   │   │   ├── pgvector_store.py
│   │   │   ├── qdrant_store.py        ← stub
│   │   │   └── di.py
│   │   ├── kv/
│   │   │   ├── store.py
│   │   │   └── redis_store.py
│   │   ├── episodic/
│   │   │   └── postgres_store.py
│   │   └── embeddings.py              ← AbstractEmbedder + OpenAI / Cohere
│   └── tests/
│
├── mcp_client/                        ← outbound MCP client (we are the MCP user)
│   ├── src/mcp_client/
│   │   ├── transport/
│   │   │   ├── base.py                ← AbstractMcpTransport
│   │   │   ├── stdio.py
│   │   │   ├── streamable_http.py
│   │   │   └── di.py
│   │   ├── session.py                 ← McpSession (stateful, MCP-Session-Id mgmt)
│   │   ├── catalog.py                 ← ToolCatalog: cached tools/resources/prompts
│   │   ├── auth.py                    ← oauth, api-key auth methods
│   │   └── errors.py
│   └── tests/
│
├── mcp_server/                        ← inbound MCP server (runner exposes MCP)
│   ├── src/mcp_server/
│   │   ├── app.py                     ← StreamableHttpServer (FastAPI mounted)
│   │   ├── handlers/
│   │   │   ├── tools.py               ← maps agent skills → MCP tools/list, tools/call
│   │   │   ├── resources.py           ← agent memory exposed as resources
│   │   │   └── prompts.py
│   │   ├── session.py                 ← server-side MCP-Session-Id tracking
│   │   └── jsonrpc.py
│   └── tests/
│
├── a2a/                               ← shared A2A types + skills helpers
│   ├── src/a2a/
│   │   ├── types/
│   │   │   ├── agent_card.py
│   │   │   ├── task.py
│   │   │   ├── message.py
│   │   │   └── errors.py
│   │   ├── jsonrpc.py
│   │   ├── server.py                  ← FastAPI router for /a2a + agent-card route
│   │   ├── client.py                  ← outbound A2A client
│   │   └── streaming.py               ← SSE encode/decode
│   └── tests/
│
├── openai_compat/                     ← /v1/chat/completions emitter + parser
│   ├── src/openai_compat/
│   │   ├── server.py
│   │   ├── streaming.py               ← SSE deltas, tool_calls
│   │   ├── types.py                   ← ChatCompletionRequest, ChatCompletionChunk, …
│   │   └── tool_call_mapper.py        ← maps IR tool calls ↔ OpenAI tool_calls
│   └── tests/
│
├── persistence/                       ← shared SQLAlchemy + alembic + Repos
│   ├── src/persistence/
│   │   ├── engine.py                  ← AsyncEngine factory
│   │   ├── schema_router.py           ← TenantSchemaRouter — sets `SET LOCAL search_path = ws_<id>, public` per request (Q21-bis)
│   │   ├── tenant_provisioner.py      ← `CREATE SCHEMA ws_<id>` + run tenant migrations on workspace create
│   │   ├── models/
│   │   │   ├── shared/                ← @SharedSchema marker — tables in `public`
│   │   │   │   ├── workspace.py
│   │   │   │   ├── user.py
│   │   │   │   ├── workspace_member.py
│   │   │   │   ├── workspace_api_key.py
│   │   │   │   ├── role.py
│   │   │   │   ├── role_permission.py
│   │   │   │   ├── group.py
│   │   │   │   ├── casbin_rule.py
│   │   │   │   └── runner_registration.py
│   │   │   └── tenant/                ← @TenantSchema marker — tables in `ws_<id>`
│   │   │       ├── agent.py
│   │   │       ├── agent_definition.py
│   │   │       ├── agent_version.py
│   │   │       ├── agent_deployment.py
│   │   │       ├── credential_ref.py
│   │   │       ├── mcp_server.py
│   │   │       ├── run.py
│   │   │       ├── hitl_checkpoint.py
│   │   │       ├── budget_policy.py
│   │   │       ├── audit_log.py
│   │   │       └── memory.py
│   │   ├── repositories/
│   │   │   ├── base.py                ← AbstractRepository[T] — schema-aware via session
│   │   │   ├── agent_repository.py
│   │   │   └── …
│   │   ├── alembic/
│   │   │   ├── env.py
│   │   │   └── versions/
│   │   │       ├── shared/             ← run once on `public`
│   │   │       │   └── 0001_init_shared.py
│   │   │       └── tenant/             ← run for every ws_* schema
│   │   │           └── 0001_init_tenant.py
│   │   └── di.py
│   └── tests/
│
├── messaging/                         ← NATS JetStream wrapper
│   ├── src/messaging/
│   │   ├── publisher.py               ← AbstractEventPublisher
│   │   ├── subscriber.py
│   │   ├── nats_publisher.py
│   │   ├── topics.py                  ← Topic(StrEnum): STUDIO_EVENTS, …
│   │   └── di.py
│   └── tests/
│
├── observability/                     ← OTel SDK wrapper, GenAI conventions
│   ├── src/observability/
│   │   ├── tracer.py                  ← global tracer (named per service)
│   │   ├── metrics.py                 ← gen_ai.* metric instruments
│   │   ├── attributes.py              ← attribute name constants (see 10)
│   │   ├── exporters/
│   │   │   ├── otlp.py
│   │   │   └── nats.py                ← exports to telemetry-collector
│   │   ├── interceptors.py            ← ⚠ NOTE: providify @Interceptor lives here
│   │   └── di.py
│   └── tests/
│
├── budget/                            ← budget counters + policies
│   ├── src/builder_budget/
│   │   ├── store.py                   ← AbstractBudgetStore
│   │   ├── redis_store.py
│   │   ├── policies.py                ← BlockPolicy, WarnPolicy, NotifyPolicy
│   │   ├── estimator.py               ← tiktoken-backed pre-call estimator
│   │   └── di.py
│   └── tests/
│
├── credentials/                       ← credential-ref types, Vault client
│   ├── src/credentials/
│   │   ├── ref.py                     ← CredentialRef, frozen
│   │   ├── vault_client.py
│   │   ├── bootstrap.py               ← bootstrap protocol type
│   │   ├── bundle.py                  ← export-bundle crypto (age / nacl)
│   │   └── di.py
│   └── tests/
│
├── compiler/                          ← YAML → IR (used by studio-api)
│   ├── src/compiler/
│   │   ├── pipeline.py                ← orchestrator
│   │   ├── phases/
│   │   │   ├── parse.py
│   │   │   ├── schema_validate.py
│   │   │   ├── resolve_refs.py
│   │   │   ├── type_check.py
│   │   │   ├── scope_check.py
│   │   │   ├── resolve_credentials.py
│   │   │   └── emit_ir.py
│   │   ├── errors.py                  ← CompileError + subclasses
│   │   └── di.py
│   └── tests/
│
├── codegen/                           ← IR → Python project
│   ├── src/codegen/
│   │   ├── backend.py                 ← AbstractCodegenBackend (ABC)
│   │   ├── registry.py                ← entry-points lookup
│   │   ├── plan.py                    ← CodegenPlan, GeneratedFile
│   │   ├── templates/                 ← jinja2; one per node kind
│   │   │   ├── langgraph/
│   │   │   │   ├── pyproject.toml.j2
│   │   │   │   ├── main.py.j2
│   │   │   │   ├── nodes/
│   │   │   │   │   ├── llm.py.j2
│   │   │   │   │   ├── router.py.j2
│   │   │   │   │   ├── hitl.py.j2
│   │   │   │   │   ├── tool_call.py.j2
│   │   │   │   │   └── …
│   │   │   │   ├── memory.py.j2
│   │   │   │   ├── tests/
│   │   │   │   │   └── test_smoke.py.j2
│   │   │   │   └── README.md.j2
│   │   │   └── crewai/                ← stub backend
│   │   ├── backends/
│   │   │   ├── langgraph_backend.py
│   │   │   ├── crewai_backend.py      ← stub
│   │   │   ├── autogen_backend.py     ← stub
│   │   │   └── dspy_backend.py        ← stub
│   │   └── di.py
│   ├── tests/
│   │   ├── golden/                    ← input.yaml + expected/*.py
│   │   │   ├── 01_simple_chatbot/
│   │   │   ├── 02_supervisor/
│   │   │   ├── 03_swarm/
│   │   │   └── 04_hitl/
│   │   └── test_golden.py             ← @pytest.mark.golden
│
└── runner_core/                       ← shared by runner + telemetry-collector
    ├── src/runner_core/
    │   ├── loader.py                  ← LRU-cached IR loader
    │   ├── executor.py                ← AsyncExecutor (StateGraph compile + run)
    │   ├── state.py                   ← shared State TypedDict + reducers
    │   ├── checkpointer.py            ← Postgres-backed LangGraph checkpointer
    │   ├── streaming.py               ← chunk emitter (SSE / WS dispatch)
    │   ├── di.py
    │   └── errors.py
    └── tests/
```

---

## `services/` — deployable processes

Each service has the same layout: `src/<service_name>/`, `tests/`, `Dockerfile`,
`pyproject.toml`. Each service has a `di.py` that scans the package and warms up.

```
services/
├── studio-api/
│   ├── src/studio_api/
│   │   ├── main.py                    ← FastAPI app factory
│   │   ├── lifespan.py                ← container.scan + awarm_up
│   │   ├── di.py                      ← @Configuration root
│   │   ├── api/
│   │   │   ├── workspaces.py
│   │   │   ├── agents.py
│   │   │   ├── definitions.py
│   │   │   ├── credentials.py
│   │   │   ├── mcp_servers.py
│   │   │   ├── runs.py                ← test-run from studio
│   │   │   ├── audit.py
│   │   │   └── ws.py                  ← /ws/studio (live events)
│   │   ├── auth/
│   │   │   ├── workos_oidc.py
│   │   │   ├── rbac.py                ← RoleEnum + permission matrix
│   │   │   └── deps.py                ← FastAPI DI helpers
│   │   ├── services/
│   │   │   ├── agent_service.py
│   │   │   ├── definition_service.py
│   │   │   ├── credential_service.py
│   │   │   └── …
│   │   └── ws/
│   │       └── hub.py                 ← studio live-event dispatcher
│   ├── tests/
│   ├── Dockerfile
│   └── pyproject.toml
│
├── runner/
│   ├── src/runner/
│   │   ├── main.py
│   │   ├── di.py
│   │   ├── api/
│   │   │   ├── openai_compat.py       ← /v1/chat/completions
│   │   │   ├── a2a.py                 ← /a2a (JSON-RPC) + agent-card
│   │   │   ├── mcp.py                 ← /mcp (Streamable HTTP)
│   │   │   └── tasks.py               ← /tasks (background task mode)
│   │   ├── lifecycle/
│   │   │   ├── bootstrap.py           ← cred bootstrap on first request
│   │   │   └── eviction.py            ← LRU agent unload
│   │   ├── services/
│   │   │   ├── runner_service.py      ← invoke(agent_id, …) -> StreamChunk
│   │   │   └── agent_loader.py
│   │   └── ws/
│   │       └── hitl_bridge.py         ← outbound to hitl-gateway
│   ├── tests/
│   └── Dockerfile
│
├── credential-store/
│   ├── src/credential_store/
│   │   ├── main.py
│   │   ├── di.py
│   │   ├── api/
│   │   │   ├── credentials.py         ← CRUD (refs only)
│   │   │   ├── bootstrap.py           ← runner-facing endpoint
│   │   │   └── bundle.py              ← export bundle endpoint
│   │   └── services/
│   │       ├── vault_service.py
│   │       └── policy_service.py
│   ├── tests/
│   └── Dockerfile
│
├── registry/
│   ├── src/registry/
│   │   ├── main.py
│   │   ├── di.py
│   │   ├── api/
│   │   │   ├── runners.py             ← heartbeat, list runners
│   │   │   ├── agent_cards.py         ← aggregated A2A discovery
│   │   │   └── topology.py
│   │   └── services/
│   │       └── heartbeat_service.py
│   └── …
│
├── telemetry-collector/
│   ├── src/telemetry_collector/
│   │   ├── main.py
│   │   ├── di.py
│   │   ├── ingest/
│   │   │   ├── otlp_http.py           ← receives OTLP from services
│   │   │   └── nats_consumer.py
│   │   ├── pipelines/
│   │   │   ├── span_to_loki.py
│   │   │   ├── metrics_to_prom.py
│   │   │   └── dataset_to_s3.py       ← chat I/O capture pipeline
│   │   └── filters/
│   │       └── pii_redactor.py
│   └── …
│
└── hitl-gateway/
    ├── src/hitl_gateway/
    │   ├── main.py
    │   ├── di.py
    │   ├── api/
    │   │   ├── checkpoints.py
    │   │   ├── decisions.py           ← approve / reject / modify
    │   │   └── ws.py                  ← /ws/hitl
    │   ├── services/
    │   │   ├── state_machine.py       ← Pending → Assigned → Decided → Resumed
    │   │   ├── ttl_reaper.py
    │   │   └── assignment.py
    │   └── persistence/
    │       └── checkpoint_repo.py
    └── …
```

---

## `frontend/`

```
frontend/
├── package.json                       ← pnpm
├── vite.config.ts
├── tailwind.config.ts
├── src/
│   ├── main.tsx
│   ├── App.tsx
│   ├── api/                           ← typed clients (OpenAPI-codegen)
│   │   ├── studio.ts
│   │   └── ws.ts
│   ├── canvas/
│   │   ├── Canvas.tsx                 ← xyflow root
│   │   ├── nodes/                     ← LlmNode.tsx, RouterNode.tsx, …
│   │   ├── edges/
│   │   ├── inspector/                 ← node properties editor (per type)
│   │   ├── validation/                ← compile error overlay
│   │   └── persistence.ts             ← canvas ↔ YAML
│   ├── pages/
│   │   ├── Workspaces.tsx
│   │   ├── AgentList.tsx
│   │   ├── AgentEditor.tsx
│   │   ├── McpServers.tsx
│   │   ├── Credentials.tsx
│   │   ├── Runs.tsx
│   │   └── Hitl.tsx
│   ├── store/                         ← zustand
│   ├── codegen-panel/
│   │   ├── Panel.tsx                  ← Monaco editor read-only
│   │   └── Toolbar.tsx
│   └── styles/
└── tests/
    └── playwright/
        ├── editor.spec.ts
        └── publish-and-run.spec.ts
```

---

## `infra/`

```
infra/
├── helm/
│   ├── builder/
│   │   ├── Chart.yaml
│   │   ├── values.yaml
│   │   └── templates/
│   │       ├── studio-api.yaml
│   │       ├── runner.yaml            ← supports HPA + per-tenant pools
│   │       ├── credential-store.yaml
│   │       ├── registry.yaml
│   │       ├── hitl-gateway.yaml
│   │       ├── telemetry-collector.yaml
│   │       ├── postgres-cluster.yaml  ← CloudNativePG operator
│   │       ├── redis.yaml
│   │       ├── nats.yaml
│   │       ├── vault.yaml
│   │       └── otel-collector.yaml
│   └── builder-runner-edge/           ← customer-hosted runner-only chart
│       └── …
├── terraform/                         ← AWS first
│   ├── modules/
│   │   ├── eks/
│   │   ├── rds-postgres/
│   │   ├── elasticache-redis/
│   │   ├── s3-buckets/
│   │   ├── kms/
│   │   └── vpc/
│   └── envs/
│       ├── staging/
│       └── prod/
├── otel/
│   └── collector-config.yaml
└── grafana/
    └── dashboards/
        ├── runner.json
        ├── llm-cost.json
        └── hitl.json
```

---

## `tools/`

```
tools/
├── regen-golden/                      ← regenerates codegen golden bundles
├── schema-dump/                       ← dumps JSON Schemas for the API client
└── seed-data/                         ← creates demo workspace + sample agents
```

---

## Cross-package import rules

| Layer | Can import from | Cannot import from |
|---|---|---|
| `core_types` | stdlib only | anything |
| `providify_extensions` | `core_types`, providify | services/ |
| `llm_gateway`, `memory`, `mcp_*`, `a2a`, `openai_compat`, `persistence`, `messaging`, `observability`, `budget`, `credentials` | `core_types`, `providify_extensions`, providify, third-party | services/, each other (mostly) |
| `compiler`, `codegen`, `runner_core` | all packages above | services/ |
| `services/*` | all packages | other services/ |

Enforced via `import-linter` config in CI.

---

## Local-dev one-liner

```bash
make dev   # → uv sync && docker compose up -d && uv run alembic upgrade head
```

`docker-compose.yml` brings up: postgres, redis, vault (dev mode auto-unsealed),
nats jetstream, otel-collector, minio. The studio-api is run with
`uv run uvicorn studio_api.main:app --reload`.
