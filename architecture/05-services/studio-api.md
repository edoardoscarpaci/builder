# 05 — Studio API

> The control-plane API that the React studio talks to. Owns workspaces,
> agents, definitions, MCP catalogue, and the test-run pipeline. Hosts the
> Compiler + Codegen as in-process libraries (not a separate service in v1).

---

## 1. Process layout

```
studio-api process (Python 3.12, uvicorn, providify container)
├── FastAPI app on :8080
├── /ws/studio  WebSocket hub for live events to the Studio UI
├── compiler library (in-process)
├── codegen library (in-process)
├── persistence (Postgres async)
├── messaging (NATS publisher)
└── credentials (vault client) — but only for MUTATING refs;
    secret values flow through credential-store, not here.
```

[ASSUMPTION] In v1 compiler+codegen run in-process. If codegen latency > 5s p95
(NF2) we extract them into a separate `compiler` service behind a `task` queue.

---

## 2. providify wiring

```python
# services/studio-api/src/studio_api/di.py
from __future__ import annotations
from providify import Configuration, Inject

from observability.di import ObservabilityConfig
from persistence.di import PersistenceConfig
from messaging.di import MessagingConfig
from credentials.di import CredentialsConfig
from compiler.di import CompilerConfig
from codegen.di import CodegenConfig
from mcp_client.transport.di import McpTransportConfig

@Configuration
class StudioApiConfig:
    def __init__(
        self,
        observability: Inject[ObservabilityConfig],
        persistence: Inject[PersistenceConfig],
        messaging: Inject[MessagingConfig],
        credentials: Inject[CredentialsConfig],
        compiler: Inject[CompilerConfig],
        codegen: Inject[CodegenConfig],
        mcp: Inject[McpTransportConfig],
    ) -> None:
        ...
```

Top-level singletons it provides via `@Configuration` providers:

| Singleton | Interface | Notes |
|---|---|---|
| `WorkspaceService` | concrete | tenant CRUD |
| `AgentService` | concrete | agent CRUD |
| `DefinitionService` | concrete | YAML save / publish |
| `CredentialRefService` | concrete | refs only, never values |
| `McpServerService` | concrete | server registry + tool catalog |
| `RunService` | concrete | test-run dispatch |
| `AuditPublisher` | `AbstractEventPublisher` qualified `@StudioEventsBus` | NATS |
| `WsStudioHub` | concrete | WebSocket dispatcher |

Interceptors wired:
- `TelemetryInterceptor` on every public service method (via `@Telemetered` stereotype)
- `AuditInterceptor` on mutating service methods
- `TransactionInterceptor` on repo write methods

---

## 3. REST endpoints

All endpoints require the `Authorization: Bearer <jwt>` header (WorkOS-issued
JWT). Tenant context is derived from the `workspace_id` JWT claim and pinned
to `RequestScoped TenantContext`.

### Workspaces

| Method | Path | Body | Returns | Status | Roles |
|---|---|---|---|---|---|
| POST | `/v1/workspaces` | `{ name, region }` | `Workspace` | 201 | system |
| GET | `/v1/workspaces` | — | `Workspace[]` | 200 | any |
| GET | `/v1/workspaces/{id}` | — | `Workspace` | 200 | any |
| PATCH | `/v1/workspaces/{id}` | `{ name?, plan? }` | `Workspace` | 200 | owner |
| DELETE | `/v1/workspaces/{id}` | — | — | 204 | owner |

### Agents

| Method | Path | Body | Returns | Status | Roles |
|---|---|---|---|---|---|
| POST | `/v1/agents` | `CreateAgentRequest` | `Agent` | 201 | editor+ |
| GET | `/v1/agents` | `?cursor=&limit=&label=` | `Page<Agent>` | 200 | viewer+ |
| GET | `/v1/agents/{id}` | — | `Agent` | 200 | viewer+ |
| DELETE | `/v1/agents/{id}` | — | — | 204 | admin+ |

### Definitions (YAML CRUD + compile + publish)

| Method | Path | Body | Returns | Status |
|---|---|---|---|---|
| GET | `/v1/agents/{id}/definition` | — | `{ yaml, updated_at }` | 200 |
| PUT | `/v1/agents/{id}/definition` | `{ yaml, base_updated_at }` | `{ updated_at }` or `409 stale` | 200/409 |
| POST | `/v1/agents/{id}/compile` | — | `CompileResult` | 200 |
| POST | `/v1/agents/{id}/codegen` | `{ backend: "langgraph" }` | `{ download_url, sha256 }` | 200 |
| POST | `/v1/agents/{id}/publish` | `{ comment? }` | `AgentVersion` | 201 |
| POST | `/v1/agents/{id}/rollback` | `{ version_id }` | `AgentDeployment` | 200 |
| GET | `/v1/agents/{id}/versions` | — | `AgentVersion[]` | 200 |

#### `CompileResult` shape (matches `compiler.errors.CompileResult`)
```json
{
  "success": false,
  "ir": null,
  "issues": [
    {
      "code": "E_DANGLING_EDGE",
      "message": "Edge e3 references unknown node 'router2'",
      "severity": "error",
      "node_id": null,
      "edge_id": "e3",
      "port_id": null,
      "yaml_pointer": "/spec/edges/3"
    }
  ]
}
```

### Credentials (refs only)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/v1/credential-refs` | `{ key, description }` | `CredentialRef` |
| GET | `/v1/credential-refs` | — | `CredentialRef[]` |
| PUT | `/v1/credential-refs/{key}/value` | `{ value }` (TLS, never logged) | 204 — proxied to credential-store |
| DELETE | `/v1/credential-refs/{key}` | — | 204 |

The PUT-value endpoint **never** writes to the studio DB. It proxies the value
to credential-store over mTLS, which writes to Vault. The studio-api is the
only origin allowed to call credential-store's write endpoints (verified by
SPIFFE identity).

### MCP servers

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/v1/mcp-servers` | `{ name, transport, command?, url?, auth }` | `McpServer` |
| GET | `/v1/mcp-servers` | — | `McpServer[]` |
| POST | `/v1/mcp-servers/{id}/refresh-catalog` | — | `Catalog` |

`Catalog` shape:

```json
{
  "tools": [
    { "name": "search", "description": "…",
      "inputSchema": { /* JSON Schema */ } }
  ],
  "resources": [...],
  "prompts": [...]
}
```

### Runs (in-platform test)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/v1/agents/{id}/runs` | `{ input, draft: true }` | `{ runId, sseUrl }` |
| GET | `/v1/runs/{runId}/events` | — | `text/event-stream` |
| GET | `/v1/runs/{runId}` | — | `Run` |

A "draft run" compiles + executes the current draft definition without
publishing. The run dispatches to a runner via NATS (subject
`runner.invoke.v1`) and proxies the SSE.

### Audit log

| Method | Path | Returns |
|---|---|---|
| GET | `/v1/audit?from=&to=&actor=&entity=&cursor=` | `Page<AuditLogEntry>` |

---

## 4. WebSocket — `/ws/studio`

Authentication: `Sec-WebSocket-Protocol: bearer.<jwt>` (workos JWT in subprotocol).

Server → Client message envelope:
```json
{ "type": "<event_type>", "ts": "<iso8601>", "data": { … } }
```

Event types:

| `type` | Trigger | `data` shape |
|---|---|---|
| `compile.started` | server compile job started | `{ agent_id, run_id }` |
| `compile.finished` | compile complete | `CompileResult` |
| `codegen.finished` | codegen complete | `{ download_url, sha256 }` |
| `publish.completed` | new agent_version published | `{ agent_id, version_id }` |
| `mcp.catalog.refreshed` | tool catalog refresh | `{ server_id, tools_count }` |
| `budget.threshold` | workspace crossed 80% | `{ workspace_id, used_usd, daily_usd }` |
| `hitl.assigned` | reviewer was assigned | `{ checkpoint_id, agent_id, expires_at }` |
| `run.event` | streaming chunk from a draft run | `{ run_id, kind, payload }` |

Client → Server messages: subscription filters only (no command messages).

```json
{ "type": "subscribe", "filter": { "agent_ids": ["..."], "run_ids": ["..."] } }
```

---

## 5. Persistence model (DDL in `07-data/postgres-schema.sql`)

Studio API owns these tables (full DDL there):

- `workspaces`
- `users`, `workspace_members`
- `agents`
- `agent_definitions` (mutable draft)
- `agent_versions` (immutable published snapshots; `version_id` = sha-prefix)
- `agent_deployments` (per-environment pointer to a `version_id`)
- `credential_refs` (no values)
- `mcp_servers`
- `mcp_tool_catalog`
- `runs` (test-run records)
- `audit_log`

Repositories live in `packages/persistence/src/persistence/repositories/`.
Each repo is `@Singleton` and uses `AsyncSession` from a per-request session
factory bound `RequestScoped`.

---

## 6. Service signatures

```python
# services/studio-api/src/studio_api/services/agent_service.py
from __future__ import annotations
from providify import Singleton, Inject, Live

from core_types.tenant import TenantContext
from core_types.identifiers import AgentId, WorkspaceId
from persistence.repositories.agent_repository import AgentRepository
from persistence.models.agent import Agent
from messaging.publisher import AbstractEventPublisher
from providify_extensions.qualifiers import StudioEventsBus

@Singleton
class AgentService:
    """Workspace-scoped CRUD for agents."""

    def __init__(
        self,
        repo: Inject[AgentRepository],
        events: Annotated[AbstractEventPublisher, InjectMeta(qualifier=StudioEventsBus)],
        tenant: Live[TenantContext],
    ) -> None:
        self._repo = repo
        self._events = events
        self._tenant = tenant

    async def create(self, name: str, description: str) -> Agent:
        ctx = await self._tenant.aget()
        agent = await self._repo.create(workspace_id=ctx.workspace_id,
                                        name=name, description=description)
        await self._events.publish("studio.events.agent.created",
                                   AgentCreated(agent_id=agent.id))
        return agent

    async def get(self, agent_id: AgentId) -> Agent:
        ctx = await self._tenant.aget()
        agent = await self._repo.get(workspace_id=ctx.workspace_id, id=agent_id)
        if agent is None:
            raise AgentNotFoundError(agent_id)
        return agent

    async def list(self, *, cursor: str | None, limit: int) -> Page[Agent]: ...
    async def delete(self, agent_id: AgentId) -> None: ...
```

```python
# services/studio-api/src/studio_api/services/definition_service.py
@Singleton
class DefinitionService:
    def __init__(
        self,
        repo: Inject[DefinitionRepository],
        compiler: Inject[Compiler],
        codegen: Inject[CodegenBackendRegistry],
        events: Annotated[AbstractEventPublisher, InjectMeta(qualifier=StudioEventsBus)],
        tenant: Live[TenantContext],
    ) -> None: ...

    async def upsert_draft(self, agent_id: AgentId, yaml: str,
                           base_updated_at: datetime) -> AgentDefinition:
        # Optimistic locking on base_updated_at
        ...

    async def compile_draft(self, agent_id: AgentId) -> CompileResult:
        ...

    async def codegen_draft(self, agent_id: AgentId, backend: str) -> CodegenArtifact:
        ...

    async def publish(self, agent_id: AgentId, comment: str | None) -> AgentVersion:
        # Compile, store immutable version, emit studio.events.agent.published
        ...
```

---

## 7. Authentication and RBAC

Auth flow:
1. Frontend redirects to WorkOS for SSO.
2. WorkOS returns OIDC ID token; frontend POSTs `/v1/auth/exchange` with the
   `code` parameter. Studio API exchanges with WorkOS, mints a 30-min JWT
   signed by our HSM-backed key (KMS `alias/studio-jwt-signer`).
3. JWT carries claims: `sub` (user_id), `wsid` (workspace_id), `roles`, `region`.

RBAC matrix lives in `services/studio-api/src/studio_api/auth/rbac.py`. See
`09-security.md` for the full table.

The auth middleware does:

```python
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    token = extract_bearer(request)
    claims = await jwt_verifier.verify(token)             # raises 401 if invalid
    container: DIContainer = request.app.state.container
    async with container.arequest():
        ctx = TenantContext(
            workspace_id=claims["wsid"],
            user_id=claims["sub"],
            region=Region(claims["region"]),
            plan=Plan(claims["plan"]),
            rbac_roles=tuple(Role(r) for r in claims["roles"]),
        )
        container.set_scoped(TenantContext, ctx)
        return await call_next(request)
```

---

## 8. Error responses

All errors follow this shape:

```json
{
  "error": {
    "code": "E_AGENT_NOT_FOUND",
    "message": "Agent 7b9d...c1c1 not found in workspace 1234",
    "trace_id": "00-...",
    "details": {}
  }
}
```

| HTTP | Code prefix |
|---|---|
| 400 | `E_BAD_REQUEST`, `E_SCHEMA_INVALID`, `E_DATASET_NEEDS_PII` |
| 401 | `E_UNAUTHORIZED` |
| 403 | `E_FORBIDDEN` |
| 404 | `E_AGENT_NOT_FOUND`, `E_WORKSPACE_NOT_FOUND` |
| 409 | `E_DEFINITION_STALE` |
| 422 | `E_COMPILE_FAILED` |
| 500 | `E_INTERNAL` |

---

## 9. OpenAPI

Generated via `fastapi.openapi.utils.get_openapi`, dumped to
`tools/schema-dump/openapi.json`. The frontend `api/studio.ts` is generated
from this file via `openapi-typescript`.

---

## 10. Tests

- Unit: `tests/unit/test_agent_service.py` with in-memory repository fakes.
- Integration: `tests/integration/test_definitions_workflow.py` using
  testcontainers Postgres + a stub `credential-store` HTTP server (httpx mock).
- Contract: `tests/contract/test_openapi_compat.py` against frozen schema.
