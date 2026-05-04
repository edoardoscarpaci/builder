# 03 — Data Flow & Sequence Diagrams

> **Purpose:** End-to-end sequence diagrams for the critical journeys.
> Each section names every class involved, every method called, every
> NATS subject crossed, every span emitted. An engineer should be able
> to use these as their "what does this call?" reference.

The six critical flows:

1. **User signs up + creates workspace** — bootstraps tenant schema, seeds RBAC.
2. **User publishes & deploys an agent** — compile → codegen → registry → runner cache.
3. **Inbound chat request** — `POST /v1/chat/completions` end-to-end through runner.
4. **HITL pause & resume** — agent pauses, human approves, agent resumes.
5. **Credential bootstrap on runner startup** — runner pulls creds before first request.
6. **Authz check** — every request's authorization decision pipeline.

---

## Flow 1 — User signs up + creates workspace

**Trigger:** new user calls `POST /api/v1/auth/signup` with email + password.

```mermaid
sequenceDiagram
  actor User
  participant FE as Studio Frontend
  participant SAPI as studio-api
  participant LP as LocalAuthProvider
  participant UR as UserRepository
  participant WR as WorkspaceRepository
  participant TP as TenantProvisioner
  participant PG as Postgres
  participant CB as CasbinSeeder
  participant AUD as AuditSink
  participant NATS as NATS

  User->>FE: signup form (email, pw, ws_name)
  FE->>SAPI: POST /api/v1/auth/signup
  SAPI->>LP: register(email, pw)
  LP->>UR: insert(User)
  UR->>PG: INSERT INTO public.users
  LP-->>SAPI: AuthenticatedSubject
  SAPI->>WR: create(ws_name, owner_id)
  WR->>PG: INSERT INTO public.workspaces
  WR->>TP: provision_workspace_schema(ws_id)
  TP->>PG: CREATE SCHEMA ws_<id>
  TP->>PG: <run all tenant migrations>
  TP->>PG: CREATE POLICY workspace_isolation ON ...
  WR-->>SAPI: Workspace
  SAPI->>CB: seed_default_roles(ws_id, owner_id)
  CB->>PG: INSERT INTO public.roles (built-ins)
  CB->>PG: INSERT INTO public.role_permissions
  CB->>PG: INSERT INTO public.workspace_memberships (owner_id, owner)
  Note over PG: Trigger projects role_permissions → casbin_rule
  SAPI->>AUD: emit(WorkspaceCreated)
  AUD->>NATS: publish "audit.events"
  SAPI-->>FE: 201 + access JWT (15m) + refresh cookie
  FE-->>User: redirect to /workspace/{slug}
```

### Classes / methods involved

| Layer | Class | Method | File |
|---|---|---|---|
| 5 | `studio_api.routes.auth` | `signup_endpoint(req)` | `services/studio-api/src/studio_api/routes/auth.py` |
| 4 | `auth.LocalAuthProvider` | `register(email, password)` | `packages/auth/src/auth/impl/local.py` |
| 4 | `auth.JwtSigner` | `issue_access_token(subject)` | `packages/auth/src/auth/jwt_signer.py` |
| 4 | `persistence.repositories.UserRepository` | `insert(user)` | `packages/persistence/src/persistence/repositories/user_repository.py` |
| 4 | `persistence.repositories.WorkspaceRepository` | `create(name, owner_id)` | `packages/persistence/src/persistence/repositories/workspace_repository.py` |
| 4 | `persistence.tenant_provisioner.TenantProvisioner` | `provision_workspace_schema(ws_id)` | `packages/persistence/src/persistence/tenant_provisioner.py` |
| 4 | `authz.seed.CasbinSeeder` | `seed_default_roles(ws_id, owner_id)` | `packages/authz/src/authz/seed.py` |
| 4 | `audit.AbstractAuditSink` | `emit(event)` | `packages/audit/src/audit/abc.py` |

### Failure modes

| Failure | Recovery |
|---|---|
| `UserRepository.insert` IntegrityError (email exists) | Return 409 to user; suggest login |
| `TenantProvisioner.provision_workspace_schema` partial failure | Rollback in same transaction (CREATE SCHEMA + migrations are wrapped) |
| `CasbinSeeder` fails after schema created | Mark workspace `status=provisioning_failed`; background retry job |
| `NATS publish` fails | Audit DLQ; signup itself succeeds |

### Span hierarchy

```
http.server (POST /api/v1/auth/signup)
├── auth.signup
│   ├── db.users.insert
│   └── auth.token.issue
├── workspace.create
│   ├── db.workspaces.insert
│   └── tenant.provision
│       ├── db.schema.create
│       └── db.migrations.tenant.run
├── authz.seed_default_roles
│   ├── db.roles.insert
│   ├── db.role_permissions.insert
│   └── db.workspace_memberships.insert
└── audit.emit
```

---

## Flow 2 — User publishes & deploys an agent

**Trigger:** user clicks **Publish** on the canvas.

```mermaid
sequenceDiagram
  actor User
  participant FE as Studio Frontend
  participant SAPI as studio-api
  participant AUTHZ as AuthzGuard
  participant CMP as Compiler
  participant CGN as Codegen
  participant AR as AgentRepository
  participant AVR as AgentVersionRepository
  participant OS as ObjectStore
  participant NATS as NATS
  participant REG as Registry
  participant RNR as Runner LRU

  User->>FE: click Publish
  FE->>SAPI: POST /api/v1/agents/{id}:publish
  SAPI->>AUTHZ: check(user, agent, agent:publish)
  AUTHZ-->>SAPI: ALLOW
  SAPI->>AR: get(agent_id)
  AR-->>SAPI: AgentDefinition (current draft yaml)
  SAPI->>CMP: compile(yaml)
  CMP->>CMP: parse → validate → typecheck → scope-check → resolve-creds → emit IR
  CMP-->>SAPI: CompileResult(ir, diagnostics)
  alt has errors
    SAPI-->>FE: 400 + diagnostics
    FE-->>User: error overlay on canvas
  else no errors
    SAPI->>CGN: generate(ir, backend=langgraph)
    CGN-->>SAPI: list[GeneratedFile]
    SAPI->>OS: put(zip(files), key="codegen/{ws}/{agent}/{version_id}.zip")
    OS-->>SAPI: ObjectMetadata
    SAPI->>AVR: insert(agent_version with sha256, ir_snapshot, codegen_url)
    AVR-->>SAPI: AgentVersion (immutable)
    SAPI->>NATS: publish "studio.events.agent.published"
    NATS-->>REG: AgentPublishedEnvelope
    REG->>REG: invalidate agent_card_cache
    NATS-->>RNR: AgentPublishedEnvelope (each runner pod)
    RNR->>RNR: invalidate AgentLoader LRU entry
    SAPI-->>FE: 200 + agent_version_id
    FE-->>User: "Published v3 ✓" toast
  end

  Note over User,REG: --- DEPLOY (separate API call) ---

  User->>FE: click Deploy
  FE->>SAPI: POST /api/v1/agents/{id}:deploy {version_id, env}
  SAPI->>AUTHZ: check(user, agent, agent:deploy)
  AUTHZ-->>SAPI: ALLOW
  SAPI->>AR: insert(agent_deployment)
  SAPI->>NATS: publish "studio.events.agent.deployed"
  NATS-->>REG: AgentDeployedEnvelope
  NATS-->>RNR: AgentDeployedEnvelope
  RNR->>RNR: pre-warm AgentLoader (optional eager)
  SAPI-->>FE: 200 + deployment_id
```

### Notable details

- The compile is **synchronous**. Average compile < 200ms for a typical
  agent; HTTP request waits.
- Codegen output is uploaded to the object store as a single `.zip`
  for download UX; the IR snapshot is stored in
  `agent_versions.ir_snapshot` (JSONB) for fast re-deployment.
- The `agent_versions` row is **immutable** — every Publish creates a
  new version with sha256-hashed YAML.
- Runner cache invalidation is "eventual" via NATS — a runner that
  hasn't received the event yet might serve a slightly stale version
  until its next request triggers a re-fetch.

### Files involved

| Layer | Class | File |
|---|---|---|
| 5 | `studio_api.routes.agents` | `services/studio-api/src/studio_api/routes/agents.py` |
| 4 | `compiler.Compiler` | `packages/compiler/src/compiler/compiler.py` |
| 4 | `codegen.CodegenBackendRegistry` | `packages/codegen/src/codegen/registry.py` |
| 4 | `codegen.impl.langgraph.LangGraphBackend` | `packages/codegen/src/codegen/impl/langgraph/__init__.py` |
| 3 | `object_storage.AbstractObjectStore` | `packages/object_storage/src/object_storage/abc.py` |
| 3 | `messaging.AbstractEventPublisher` | `packages/messaging/src/messaging/abc.py` |

---

## Flow 3 — Inbound chat request to a deployed agent

**Trigger:** OpenAI-compatible client calls `POST /v1/chat/completions`.

```mermaid
sequenceDiagram
  participant Client as OpenAI client
  participant Edge as API Gateway
  participant RNR as runner pod
  participant AUTH as AuthMiddleware
  participant AUTHZ as Authorizer
  participant LD as AgentLoader
  participant AE as AgentExecutor (LangGraph)
  participant MED as MediatedCallExecutor
  participant LLM as AbstractLLMProvider
  participant TI as TelemetryInterceptor
  participant BI as BudgetInterceptor
  participant DC as DatasetCaptureDecorator
  participant MEM as VectorStore
  participant MCP as McpTransport
  participant NATS as NATS

  Client->>Edge: POST /v1/chat/completions { model:"agent:{id}", messages:[...] }
  Edge->>RNR: route to runner (workspace api key)
  RNR->>AUTH: verify_token(api_key)
  AUTH-->>RNR: AuthenticatedSubject
  Note over RNR: container.arequest() opens RequestScope; <br>set_scoped(TenantContext)
  RNR->>AUTHZ: check(subject, agent:{id}, agent:invoke)
  AUTHZ-->>RNR: ALLOW
  RNR->>LD: load(agent_version_id)
  alt cache miss
    LD->>LD: fetch IR from registry (HTTP)
    LD->>LD: build LangGraph StateGraph (compiled once, cached)
  end
  LD-->>RNR: compiled graph + agent identity
  RNR->>AE: run(initial_state)

  loop per node
    AE->>AE: execute node N
    alt node = LLM
      AE->>LLM: acomplete(messages, model, ...)
      Note over LLM: TelemetryInterceptor wraps span
      Note over LLM: BudgetInterceptor pre-call estimate
      Note over LLM: GuardrailLLMDecorator runs input guards
      LLM->>LLM: vendor SDK call (httpx)
      Note over LLM: GuardrailLLMDecorator runs output guards
      Note over LLM: BudgetInterceptor post-call account
      Note over LLM: DatasetCaptureDecorator publishes event (if enabled)
      LLM-->>AE: CompletionResult
    else node = MCP tool
      AE->>MED: dispatch_tool_call(tool_name, args)
      MED->>AUTHZ: check(agent_subject, tool, tool:invoke)
      AUTHZ-->>MED: ALLOW
      MED->>MCP: call(tool_name, args)
      MCP->>MCP: send to MCP server (Streamable HTTP)
      MCP-->>MED: ToolCallResult
      MED-->>AE: ToolResult
    else node = memory_read
      AE->>MEM: query(namespace, query, top_k)
      MEM-->>AE: list[Document]
    else node = HITL
      Note right of AE: see Flow 4
    end
  end

  AE-->>RNR: final state
  RNR-->>Edge: SSE stream / final ChatCompletion JSON
  RNR->>NATS: publish "runner.telemetry.spans" (batched, async)
  Edge-->>Client: response
```

### What runs sync vs async

- **Streaming responses** (default for chat completions): SSE deltas
  emitted as `astream()` chunks arrive from the LLM. The HTTP response
  is held open for the duration of the run.
- **Background telemetry**: spans are flushed via `BatchSpanProcessor`
  asynchronously; if the runner crashes mid-stream, the in-flight
  spans are lost (acceptable per OTel BatchSpanProcessor semantics).
- **Background dataset capture**: every chat turn captured via
  `DatasetCaptureLLMDecorator` → NATS publish (fire-and-forget; failure
  to publish does not affect the response).

### Files involved

| Layer | Class | File |
|---|---|---|
| 5 | `runner.routes.openai_compat` | `services/runner/src/runner/routes/openai_compat.py` |
| 4 | `openai_compat.OpenAiCompatRouter` | `packages/openai_compat/src/openai_compat/router.py` |
| 4 | `runner_core.AgentLoader` | `packages/runner_core/src/runner_core/loader.py` |
| 4 | `runner_core.AgentExecutor` | `packages/runner_core/src/runner_core/executor.py` |
| 4 | `runner_core.MediatedCallExecutor` | `packages/runner_core/src/runner_core/mediated.py` |
| 4 | `llm_gateway.impl.openai.OpenAIProvider` | `packages/llm_gateway/src/llm_gateway/impl/openai.py` |
| 4 | `mcp_client.impl.streamable_http.StreamableHttpTransport` | `packages/mcp_client/src/mcp_client/impl/streamable_http.py` |

### Latency budget (typical)

| Step | Budget |
|---|---|
| Auth verify | < 5ms (Redis cache) |
| Authz check | < 5ms (Casbin cache) |
| AgentLoader cache hit | < 1ms |
| AgentLoader cache miss | < 200ms (registry fetch + LangGraph compile) |
| LLM call (excluded — vendor) | varies |
| Memory query | < 50ms (pgvector with HNSW) |
| MCP tool call | < 200ms typical |

---

## Flow 4 — HITL pause and resume

**Trigger:** runner reaches a `HitlNode` mid-execution.

```mermaid
sequenceDiagram
  participant RNR as runner
  participant PG as Postgres
  participant NATS as NATS
  participant HG as hitl-gateway
  participant WS as WebSocket /ws/hitl
  participant FE as Studio Frontend
  actor Approver as Approver

  Note over RNR: AgentExecutor reaches HitlNode
  RNR->>PG: INSERT INTO ws_<id>.hitl_checkpoints<br/>(state=PENDING, expires_at=now+timeout)
  RNR->>NATS: publish "hitl.events.pause_requested"
  RNR->>RNR: AgentExecutor.suspend() — LangGraph interrupt()<br/>Return SSE delta {state:'awaiting_human'} to client

  NATS-->>HG: HitlPauseRequestedEnvelope
  HG->>HG: route to assigned user/role
  HG->>WS: push notification
  WS-->>FE: HitlAssignment event
  FE-->>Approver: bell icon notification

  Approver->>FE: open assignment, click Approve
  FE->>HG: POST /api/v1/hitl/{checkpoint_id}/decide<br/>{decision: approve, payload: {...}}
  HG->>PG: UPDATE ws_<id>.hitl_checkpoints SET state=DECIDED
  HG->>NATS: publish "hitl.events.decision_received"

  NATS-->>RNR: HitlDecisionReceivedEnvelope
  RNR->>RNR: lookup paused execution (in-memory by checkpoint_id)
  RNR->>RNR: AgentExecutor.resume(decision) — LangGraph Command(resume=...)
  RNR->>RNR: continue execution from interrupt point
  RNR-->>FE: SSE delta {state: 'running'}
```

### State machine for `hitl_checkpoints`

```
PENDING → ASSIGNED → DECIDED → RESUMED
        ↘ TIMED_OUT (timer expires)
        ↘ EXPIRED   (workspace deleted, etc.)
```

### Timeout handling

A timer task in hitl-gateway scans `expires_at < now()` every 30s. On
timeout:
- `hitl_checkpoints.state = TIMED_OUT`
- Publish `hitl.events.decision_received` with `decision = timeout`
  carrying the configured fallback action (Q16 [DECIDED]: tagged union
  of `node | agent | fail`).
- Runner picks up the message and routes accordingly.

### Files involved

| Layer | Class | File |
|---|---|---|
| 4 | `runner_core.AgentExecutor` (HITL handling) | `packages/runner_core/src/runner_core/executor.py` |
| 4 | `runner_core.HitlBridge` | `packages/runner_core/src/runner_core/hitl_bridge.py` |
| 5 | `hitl_gateway.routes.checkpoints` | `services/hitl-gateway/src/hitl_gateway/routes/checkpoints.py` |
| 5 | `hitl_gateway.websocket_hub` | `services/hitl-gateway/src/hitl_gateway/websocket_hub.py` |
| 5 | `hitl_gateway.timeout_sweeper` | `services/hitl-gateway/src/hitl_gateway/timeout_sweeper.py` |

### Cross-pod resume

If the runner pod that started the execution dies before resume, the
LangGraph `Checkpointer` (Postgres-backed) holds the snapshot. Any
runner pod can pick up the resume by:
- Receiving the `HitlDecisionReceivedEnvelope`.
- Looking up the agent + checkpoint state in `runner_tasks`.
- Resuming from the persisted graph state.

This requires `Checkpointer` to be configured with **shared** storage
(Postgres in v1).

---

## Flow 5 — Credential bootstrap on runner startup

**Trigger:** runner pod starts; first request for a previously-unseen
`agent_version_id` arrives.

```mermaid
sequenceDiagram
  participant RNR as runner
  participant LD as AgentLoader
  participant REG as Registry
  participant CST as credential-store
  participant SS as SecretStore
  participant KMS as KMS
  participant LLM as LlmRouter
  participant AUD as AuditSink

  Note over RNR: First request for agent_version_id=AV1 arrives
  RNR->>LD: load(AV1)
  LD->>REG: GET /api/v1/agent-versions/AV1
  REG-->>LD: AgentVersion {ir_snapshot, credential_refs:[c1,c2,c3]}
  LD->>CST: POST /internal/bootstrap<br/>{agent_version_id: AV1, credential_refs:[c1,c2,c3]}
  Note over CST: AuthZ: requires service:runner role
  CST->>SS: read(workspace_id, c1.vault_path)
  SS-->>CST: SecretValue (in memory only)
  CST->>SS: read(workspace_id, c2.vault_path)
  SS-->>CST: SecretValue
  CST->>SS: read(workspace_id, c3.vault_path)
  SS-->>CST: SecretValue
  CST->>KMS: wrap(secrets, recipient=runner_pubkey)
  KMS-->>CST: WrappedSecrets (ciphertext)
  CST->>AUD: emit(CredentialBootstrapped)
  CST-->>LD: WrappedSecrets
  LD->>KMS: unwrap(WrappedSecrets, runner_privkey)
  KMS-->>LD: dict[name → SecretValue]
  LD->>LD: set as env vars on this AgentLoader instance
  LD->>LD: build StateGraph (passes secrets via closure to provider factories)
  LD-->>RNR: compiled graph
  Note over RNR: subsequent requests for AV1 hit the LRU cache
```

### Why wrap-unwrap?

The credential-store service has access to plaintext secrets; the
runner pod does not (until decrypt). This means:
- A compromised runner pod cannot exfiltrate secrets it doesn't need.
- Each runner pod registers its own ephemeral keypair on startup; the
  credential-store wraps to that specific recipient.
- If a runner is replaced, the old wrapped secrets are useless —
  no key reuse.

### Where secrets live

| Phase | Secret location |
|---|---|
| At rest | secret store (Vault / encrypted file) |
| In transit (CST → runner) | KMS-wrapped over mTLS |
| In runner process | env vars (set on `AgentLoader` instance, NOT global) |
| In LLM provider | factory closure on `AbstractLLMProvider` instance |
| In LLM API call | HTTP `Authorization` header |

Secrets are **never** logged, **never** stored in `agent_versions`,
**never** echoed in error messages.

### Files involved

| Layer | Class | File |
|---|---|---|
| 4 | `credentials.BootstrapClient` | `packages/credentials/src/credentials/bootstrap_client.py` |
| 5 | `credential_store.routes.bootstrap` | `services/credential-store/src/credential_store/routes/bootstrap.py` |
| 3 | `secrets_store.AbstractSecretStore` | `packages/secrets_store/src/secrets_store/abc.py` |
| 3 | `kms.AbstractKmsEncryptor` | `packages/kms/src/kms/abc.py` |

---

## Flow 6 — Authorization check (one call)

**Trigger:** any API endpoint with `@require(...)` decorator.

```mermaid
sequenceDiagram
  participant Caller as API handler
  participant AUTHZ as CasbinAuthorizer
  participant CACHE as Per-request cache (Q43)
  participant ACL as AclStore
  participant ENF as Casbin Enforcer (per-workspace LRU)
  participant ABAC as AbacEvaluator
  participant AUD as AuditSink

  Caller->>AUTHZ: check(subject, resource, action)
  AUTHZ->>CACHE: lookup(subject_id, resource, action, attribute_hash)
  alt cache hit
    CACHE-->>AUTHZ: cached AuthzDecision
    AUTHZ-->>Caller: decision
  else cache miss
    AUTHZ->>ACL: lookup(workspace_id, subject, resource, action)
    alt ACL match (allow or deny)
      ACL-->>AUTHZ: AclGrant (effect)
      AUTHZ->>AUD: emit(AuthzCheckPerformed, source=acl)
      AUTHZ->>CACHE: store(decision)
      AUTHZ-->>Caller: decision
    else no ACL match
      AUTHZ->>ENF: enforce(user, resource_pattern, action, ctx)
      Note over ENF: Casbin walks RBAC role graph + evaluates ABAC condition
      ENF->>ABAC: evaluate(condition, ctx)
      ABAC-->>ENF: bool
      ENF-->>AUTHZ: bool + matched_rule_ids
      AUTHZ->>AUD: emit(AuthzCheckPerformed, source=rbac+abac, sampled at 5%)
      AUTHZ->>CACHE: store(decision)
      AUTHZ-->>Caller: decision
    end
  end
```

### The `require()` decorator (the binding point)

```python
# packages/authz/src/authz/fastapi/require.py
def require(action: str, *, resource_type: str,
            resource_id_from: str | None = None) -> Callable:
    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            request: Request = kwargs["request"]
            container = request.app.state.container
            subject = kwargs["subject"]
            authorizer = container.get(AbstractAuthorizer)
            resource_id = (kwargs.get(resource_id_from)
                           if resource_id_from else None)
            resource = await _build_resource(resource_type, resource_id)
            decision = await authorizer.check(
                subject, resource, action,
                environment={"ip": request.client.host},
            )
            if not decision.allowed:
                raise HTTPException(
                    status_code=403,
                    detail={"error": "forbidden", "reason": decision.reason,
                            "matched_rules": list(decision.matched_rule_ids)},
                )
            return await fn(*args, **kwargs)
        return wrapper
    return decorator
```

### The "Why?" path

When a 403 is surfaced to the UI, the response body includes
`reason` and `matched_rules`. The UI's "Why?" button calls
`POST /api/v1/authz/explain` with the same inputs; the authorizer
returns the **full** trace (every rule considered, every ABAC
predicate evaluated). This is the same path used by the Simulate
panel.

### Files involved

| Layer | Class | File |
|---|---|---|
| 4 | `authz.impl.casbin_authorizer.CasbinAuthorizer` | `packages/authz/src/authz/impl/casbin_authorizer.py` |
| 4 | `authz.impl.sql_acl_store.SqlAclStore` | `packages/authz/src/authz/impl/sql_acl_store.py` |
| 4 | `authz.abac.evaluator.AbacEvaluator` | `packages/authz/src/authz/abac/evaluator.py` |
| 4 | `authz.fastapi.require.require` | `packages/authz/src/authz/fastapi/require.py` |
| 4 | `audit.AbstractAuditSink` | `packages/audit/src/audit/abc.py` |

---

## 7. The "what calls what" cross-reference

For each domain package, the most-called collaborators (sorted by
import frequency in the codebase):

| Domain package | Most-called dependencies |
|---|---|
| `compiler` | `core_types.ir`, `core_types.errors`, `audit` |
| `codegen` | `compiler`, `core_types.ir`, `object_storage`, `observability` |
| `runner_core` | `llm_gateway`, `mcp_client`, `memory`, `guardrails`, `budget`, `credentials`, `authz`, `audit`, `observability`, `dataset` |
| `credentials` | `secrets_store`, `kms`, `audit`, `persistence` |
| `authz` | `persistence`, `audit`, `messaging`, `core_types` |
| `auth` | `kms`, `persistence`, `secrets_store` |
| `audit` | `persistence`, `messaging`, `object_storage` |
| `dataset` | `object_storage`, `messaging`, `audit`, `kms` |
| `guardrails` | `audit`, `observability` |
| `budget` | `persistence`, `messaging`, `observability` |
| `memory` | `persistence`, `kms` |
| `mcp_client` | `kms`, `observability` |
| `llm_gateway` | `observability`, `kms` |
| `a2a` | `kms`, `auth`, `observability`, `core_types` |
| `openai_compat` | `auth`, `observability` |

If you're adding a feature that touches a class in this table, check
the `tech-design/packages/<x>.md` doc for that package first.

---

## 8. Failure paths to remember

These six flows have well-defined success paths. The failure modes are:

| Failure point | Behavior |
|---|---|
| Auth verify fails | 401, no audit (because no subject yet) |
| Authz check fails | 403, audit deny |
| Compile error | 400 with diagnostics; no version created |
| Codegen error | 500; agent_versions row not created |
| Object store put fails (codegen archive) | 500; transactional rollback of agent_versions row (we use SAVEPOINTs) |
| NATS publish fails | Best-effort; surfaced as warning span; downstream observers may miss the event (compensated by the registry's "scan and refresh" job that runs every 5 minutes) |
| Runner cache stale | Next request triggers re-fetch (ETag check via registry); worst case: one stale request |
| HITL timeout | TIMED_OUT state; configured fallback action runs |
| Bootstrap fails | Runner falls back to per-call credential resolution (slower but functional); audit emitted |
| Authz cache stale | Acceptable for 30s; NATS watcher invalidates faster |

Every failure path has a corresponding test class in
`packages/<x>/tests/integration/`.
