# 00 — System Overview

## The product in one paragraph

A multi-tenant platform where non-developers visually compose multi-agent
LLM systems (swarm, hierarchical, fan-in/out, supervisor topologies) on a
canvas, persist them as a YAML definition, **compile** that YAML to a typed
intermediate representation, **codegen** a fully-runnable LangGraph (or CrewAI,
AutoGen, DSPy) Python project, and **run** the same definition on a stateless
runner that exposes A2A, MCP, and OpenAI-compatible endpoints simultaneously.
First-class HITL, budget enforcement, MCP-tool catalogue, vector memory, full
OTel observability, and an in-platform "test the change you just made" flow.

The platform ships in **three deployment profiles in v1** — `local-dev`,
`self-hosted` (the **v1 GA target**), and `saas` (Phase 8+) — sharing a
single codebase. Cloud services (S3, AWS KMS, WorkOS) are *optional
providers*, never required. Air-gapped is deferred (Q47); future
versions will ship connectors only (no bundled models — BYO LLM
endpoint).

Authorization is a **layered RBAC + ABAC + ACL model** backed by Casbin,
with deny-overrides composition and dedicated UIs for managing roles, ACL
grants, and ABAC policies.

Tenant isolation in Postgres uses **schema-per-tenant**
(workspace = own `ws_<id>` schema) with RLS as defense-in-depth (Q21-bis).

---

## Mandates (override conflicting `[ASSUMPTION]` tags below)

- **M1 — All-deployable, no cloud lock-in.** Every external system (object
  storage, secret store, KMS, auth, message bus, LLM) sits behind a
  `Protocol` with an in-house default implementation. See
  [16-deployment-flexibility-and-providers.md](./16-deployment-flexibility-and-providers.md).
- **M2 — Authorization is layered (ACL + RBAC + ABAC).** All three compose
  with deny-overrides; explicit ACL deny beats RBAC allow; ACL allow
  skips ABAC. See [09-security.md](./09-security.md).
- **M3 — OIDC-only authentication.** User management is delegated to
  an external OIDC IdP (Authelia in local-dev/self-hosted; Keycloak/Dex
  as Helm variants; WorkOS/Clerk in Phase 8 SaaS). The `users` table is
  a JIT identity cache; passwords/TOTP secrets are NOT stored. See
  [09-security.md](./09-security.md) §2.

---

## Three planes — control / data / runtime

```
                    ┌──────────────────────────────────────────────┐
                    │         CONTROL PLANE (SaaS)                 │
                    │                                              │
                    │  ┌──────────┐  ┌──────────┐  ┌────────────┐  │
                    │  │ Frontend │──│ Studio   │──│ Compiler   │  │
                    │  │ (React + │  │ API      │  │ + Codegen  │  │
                    │  │  xyflow) │  │          │  │            │  │
                    │  └──────────┘  └──┬───────┘  └─────┬──────┘  │
                    │                   │                │         │
                    │      ┌────────────┴────────┐  ┌────┴─────┐   │
                    │      │ Postgres            │  │ Object   │   │
                    │      │ (workspaces,        │  │ Store    │   │
                    │      │  agents, audit)     │  │ S3       │   │
                    │      └─────────────────────┘  └──────────┘   │
                    │                                              │
                    │  ┌──────────┐  ┌──────────┐  ┌────────────┐  │
                    │  │ Registry │  │ HITL     │  │ Telemetry  │  │
                    │  │          │  │ Gateway  │  │ Collector  │  │
                    │  └──────────┘  └──────────┘  └────────────┘  │
                    └──────────────────────────────────────────────┘
                                      │      ▲
                          NATS JetStream / HTTPS
                                      ▼      │
              ┌───────────────────────────────────────────────────┐
              │        DATA + RUNTIME PLANES                      │
              │  (per-tenant or shared, hosted by us or by user)  │
              │                                                   │
              │  ┌─────────┐  ┌──────────┐  ┌─────────────────┐   │
              │  │ Runner  │──│ Vault    │  │ pgvector / Redis│   │
              │  │ (multi- │  │ (creds)  │  │ (memory layer)  │   │
              │  │ tenant) │  └──────────┘  └─────────────────┘   │
              │  │         │                                      │
              │  │ A2A     │   ┌─────────────┐                    │
              │  │ MCP     │──▶│ External    │                    │
              │  │ OpenAI  │   │ MCP servers │                    │
              │  └─────────┘   └─────────────┘                    │
              └───────────────────────────────────────────────────┘
```

The control plane is multi-tenant SaaS that we host. The runtime plane can be
self-hosted by sensitive customers (our Helm chart) — this is why credentials
**must** flow through Vault and never live in the studio Postgres.

---

## Key decisions summary

| Area | Decision | Rationale (1 line) | Cross-ref |
|---|---|---|---|
| DI | **providify** in every Python service | Mandated; matches user's stack & enables `@Interceptor`-driven cross-cutting | 03 |
| Architectural style | Modular monolith **per service**, microservices **between services** | Studio API + Compiler are one process; Runner / HITL / Registry are separate to scale independently | 02 |
| Language | Python 3.12+ everywhere except UI; UI is React 18 / TypeScript 5 | Async-first, providify, type-rich | 01 |
| Repo | Monorepo via **uv workspaces** | One `uv.lock`, fast local dev, shared `core_types` | 02 |
| API style | REST + JSON-RPC + SSE (Studio API REST, A2A JSON-RPC, OpenAI SSE) | Spec-mandated for protocols | 06 |
| Provider pattern | Every external system behind a `Protocol` + `@Qualifier`-keyed implementations | All-deployable (M1); cloud is opt-in | 16 |
| Persistence | Postgres (relational + pgvector + JSONB) + Redis (cache, HITL pubsub, budget counters) + `AbstractObjectStore` (LocalFs / MinIO / S3 / GCS) | Single-database-per-service-bounded-context | 07, 16 |
| Messaging | **NATS JetStream** | Light, async, JetStream gives durable subjects | Q6 |
| Secrets | `AbstractSecretStore`: encrypted file (default for local-dev/air-gapped) → Vault (self-hosted/saas) | Per-profile selection | 09, 16 |
| KMS | `AbstractKmsSigner/Encryptor`: age (local) → Vault Transit → AWS/GCP KMS | Per-profile; never lock to one vendor | 09, 16 |
| Observability | OTel SDK + GenAI semconv; collector → Tempo/Loki/Prometheus stack | Vendor-neutral, future-proof | 10 |
| Authentication | `AbstractAuthProvider`: Local (default) / OIDC / WorkOS / Clerk | M1: cloud auth is optional | 09, 16 |
| Authorization | **Casbin engine implementing RBAC + ABAC + ACL** with deny-overrides composition | M2: layered, with Studio UIs for management | 09 |
| Multi-tenancy | Workspace = tenant; **schema-per-tenant in Postgres** + RLS defense-in-depth + per-workspace Casbin enforcer + per-workspace bucket prefix | Strong isolation at data, network, and compute layers (Q21-bis) | 09 |
| Authentication (v1) | **OIDC-only** (`AbstractAuthProvider`) — Authelia default; Keycloak/Dex variants; users table is JIT cache | M3: outsource user mgmt to IdP; no local credentials | 09, 16 |
| v1 GA target | **Self-hosted** (Helm chart) | Q1: local-dev fully polished as dev experience; SaaS Phase 8+ | 12, 13 |
| Budget | providify `@Interceptor` on `LLMProvider.acomplete()` + Redis counters | Hybrid pre-call estimate + post-call accounting | 10, Q15 |
| HITL | Postgres-persisted checkpoint + WebSocket fan-out + LangGraph `interrupt()` | Survives runner restart; uses native LangGraph hook | 05 |
| Codegen | Plugin via Python entry-points group `builder.codegen_backends` | LangGraph first; CrewAI / AutoGen / DSPy stubs | 05 |
| Frontend | React 18 + xyflow + Vite + zustand + Monaco | Largest ecosystem | Q9 |

---

## High-level data flow — a single agent run

```mermaid
sequenceDiagram
  actor Client
  participant Runner
  participant Vault
  participant Memory as pgvector/Redis
  participant LLM
  participant HITL as HITL Gateway
  participant Telemetry

  Client->>Runner: POST /v1/chat/completions (workspace=W, agent=A)
  Runner->>Runner: load IR for agent A version V (LRU cache)
  Runner->>Vault: bootstrap creds for agent A
  Vault-->>Runner: { openai_key, mcp_token, ... }
  Runner->>Memory: aget(...) episodic + vector recall
  Memory-->>Runner: relevant context
  Runner->>LLM: acomplete(messages, tools)  [BudgetInterceptor wraps]
  LLM-->>Runner: response with tool_call
  Runner->>Runner: dispatch tool — MCP / http / transform
  alt HITL node reached
    Runner->>HITL: pause(checkpoint_id)
    HITL-->>Runner: 202 Accepted
    Runner-->>Client: SSE delta {state: 'awaiting_human'}
    HITL-->>Client: WS push (assignment)
    Note over HITL: human approves
    HITL->>Runner: POST /resume/{checkpoint_id}
  end
  Runner->>Telemetry: OTel span gen_ai.invoke_agent (NATS)
  Runner-->>Client: SSE deltas → final
```

---

## Service map (read 02-monorepo-layout.md for detail)

| Service | Process | Owns | Talks to |
|---|---|---|---|
| `studio-api` | FastAPI | workspaces, agents, definitions, MCP catalog | postgres, vault, NATS, registry |
| `compiler` | (library, runs inside studio-api) | YAML → IR, validation | n/a |
| `codegen` | (library, runs inside studio-api) | IR → Python project on disk | template files |
| `runner` | FastAPI | A2A + MCP + OpenAI endpoints; loads IR; executes | vault, memory, LLMs, MCP servers, NATS |
| `credential-store` | sidecar to studio-api | wraps Vault; bootstrap endpoint | vault |
| `registry` | FastAPI | agent-card aggregation, runner heartbeat | postgres, NATS |
| `telemetry-collector` | OTel collector + custom proc | OTel ingest, dataset capture to S3 | NATS, S3 |
| `hitl-gateway` | FastAPI + WS | HITL state machine, WS hub, assignment | postgres, redis, NATS |

---

## What's NOT in the architecture (deferred)

- AI copilot for agent generation (Q24)
- Multi-user real-time canvas editing (Q20)
- Full RAG node + dedicated vector-DB UI (planned for v1.1)
- Code-execute sandbox (Q4) — IR has the type but runner stubs it
- OpenAI Responses-API compatibility (Q23)
- Mobile HITL app (Q25)
- Plugin marketplace (Q26)
- (Q27 promoted to a first-class profile, not deferred — see M1)
- OAuth2-server capability for generated agents (Q38)
- Studio multiplayer editing (Q20)

See `13-roadmap.md` for phasing.
