# Builder — Architecture Docs

This folder contains the implementation-ready architecture for the no-code
agentic-builder platform. The intent is that an engineer can pick up a doc
and start coding from day one — every doc carries real signatures, real DDL,
real JSON schemas, real REST shapes.

---

## How to navigate

| If you want to … | Read |
|---|---|
| Understand the high-level system | [00-overview.md](./00-overview.md) |
| See full functional / non-functional requirements | [01-requirements.md](./01-requirements.md) |
| `mkdir -p` the entire monorepo | [02-monorepo-layout.md](./02-monorepo-layout.md) |
| Wire DI in any new service | [03-providify-di-conventions.md](./03-providify-di-conventions.md) |
| Implement IR types and YAML schema | [04-domain-model.md](./04-domain-model.md) |
| Build a service | [05-services/](./05-services/) |
| Implement A2A / MCP / OpenAI compat | [06-protocols/](./06-protocols/) |
| Set up Postgres / Vault / object store | [07-data/](./07-data/) |
| Build the UI | [08-frontend/](./08-frontend/) |
| Understand auth, RBAC + ABAC + ACL, multi-tenancy | [09-security.md](./09-security.md) |
| Wire OTel + budgets | [10-observability-and-budget.md](./10-observability-and-budget.md) |
| Write tests | [11-testing-strategy.md](./11-testing-strategy.md) |
| Deploy (any profile) | [12-deployment.md](./12-deployment.md) |
| Plan delivery | [13-roadmap.md](./13-roadmap.md) |
| Identify risks | [14-risks.md](./14-risks.md) |
| Answer the gating questions | [15-open-questions.md](./15-open-questions.md) |
| Ship without cloud dependencies (provider pattern, profiles) | [16-deployment-flexibility-and-providers.md](./16-deployment-flexibility-and-providers.md) |

---

## Mandates

Two cross-cutting mandates from the user shape every doc:

- **M1 — All-deployable, no cloud lock-in.** The platform must run end-
  to-end with `BUILDER_PROFILE=local-dev` and **no cloud SaaS**. Cloud
  vendors are *optional providers* selectable per profile. See
  [16-deployment-flexibility-and-providers.md](./16-deployment-flexibility-and-providers.md).
- **M2 — Authorization is layered (ACL + RBAC + ABAC).** The platform
  composes all three with deny-overrides semantics, backed by Casbin and
  surfaced through dedicated Studio UIs. See
  [09-security.md](./09-security.md).

If a doc has an `[ASSUMPTION]` that conflicts with M1 or M2, the mandates
win — we are progressively retrofitting older `[ASSUMPTION]` tags.

---

## Doc map by depth

```
architecture/
├── README.md                                 ← you are here
├── 00-overview.md                            ← system-level summary, mandates, key decisions
├── 01-requirements.md                        ← captured requirements
├── 02-monorepo-layout.md                     ← directory tree
├── 03-providify-di-conventions.md            ← DI patterns
├── 04-domain-model.md                        ← IR + YAML schema
├── 05-services/
│   ├── studio-api.md
│   ├── compiler.md
│   ├── codegen.md
│   ├── runner.md
│   ├── credential-store.md
│   ├── registry.md
│   ├── telemetry-collector.md
│   └── hitl-gateway.md
├── 06-protocols/
│   ├── a2a-implementation.md
│   ├── mcp-implementation.md
│   └── openai-compat.md
├── 07-data/
│   ├── postgres-schema.sql                   ← full DDL
│   ├── vault-layout.md
│   └── s3-layout.md (rename pending; layout is provider-agnostic)
├── 08-frontend/
│   ├── overview.md
│   ├── canvas-model.md
│   ├── credential-mcp-ui.md
│   └── authz-ui.md                           ← roles / ACL / ABAC management UI
├── 09-security.md                            ← AuthN + RBAC + ABAC + ACL + multi-tenancy
├── 10-observability-and-budget.md
├── 11-testing-strategy.md
├── 12-deployment.md                          ← all four profiles, CI/CD
├── 13-roadmap.md
├── 14-risks.md
├── 15-open-questions.md                      ← please answer the top-of-page action list
└── 16-deployment-flexibility-and-providers.md  ← provider pattern, profiles, no-cloud-lock-in
```

---

## Conventions used in these docs

- **`[ASSUMPTION: …]`** — a default I picked without your input. Search the
  repo for this string; everything tagged is up for revision.
- **`[BLOCKED ON Q: <id>]`** — cross-references `15-open-questions.md`. Until
  the question is answered, the surrounding decision is provisional.
- **`DESIGN:`** blocks — non-obvious decisions with ✅ benefits / ❌ tradeoffs.
- **Code blocks** — Python with full providify decorators where wiring is
  shown; SQL DDL where schemas are shown; OpenAPI/JSON-Schema where APIs are
  shown; mermaid for diagrams.

## Spec versions referenced (as of 2026-05-02)

| Spec | Version | URL |
|---|---|---|
| A2A Protocol | 1.0.0 | https://a2a-protocol.org/latest/specification/ |
| Model Context Protocol | 2025-11-25 | https://modelcontextprotocol.io/specification/2025-11-25/basic/transports |
| OpenTelemetry GenAI semconv | latest | https://opentelemetry.io/docs/specs/semconv/gen-ai/ |
| OpenAI Chat Completions | 2025 | https://platform.openai.com/docs/api-reference/chat/create |
| LangGraph | 1.x | https://docs.langchain.com/oss/python/langgraph/interrupts |
