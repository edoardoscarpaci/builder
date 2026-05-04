# 01 — Package Graph & Layering

> **Purpose:** Define which package may import which. The dependency
> graph is a DAG; the **layered architecture** rules below enforce it.
> Violations fail CI (`importlinter` config in
> `pyproject.toml`).

---

## 1. The five layers

```
Layer 5  ── Services (FastAPI processes)
            services/{studio-api, runner, hitl-gateway, ...}
                ▲
                │ may import any layer below
                │
Layer 4  ── Domain packages (compose abstractions into capabilities)
            packages/{compiler, codegen, runner_core, credentials,
                      authz, auth, audit, dataset, guardrails, budget,
                      memory, mcp_client, llm_gateway, a2a, openai_compat}
                ▲
                │ may import layer 1, 2, 3
                │
Layer 3  ── Infrastructure abstractions (the provider-pattern Protocols)
            packages/{object_storage, secrets_store, kms, messaging,
                      observability, persistence, settings}
                ▲
                │ may import layer 1, 2 only
                │
Layer 2  ── DI extensions
            packages/{providify_extensions}
                ▲
                │ may import layer 1 only (and providify itself)
                │
Layer 1  ── Foundation
            packages/{core_types, testing}
                            (testing depends on layer 1+2 only,
                             provides fakes consumed by tests in any layer)
```

**Rule of import direction:** **down only**. A package may import any
package in a strictly lower layer; never sideways within the same layer
(except where explicitly noted), never upward.

The **importlinter** config encodes this:

```toml
# pyproject.toml (root)
[tool.importlinter]
root_packages = [
  "core_types", "providify_extensions", "object_storage", "secrets_store",
  "kms", "messaging", "observability", "persistence", "settings",
  "compiler", "codegen", "runner_core", "credentials", "authz", "auth",
  "audit", "dataset", "guardrails", "budget", "memory", "mcp_client",
  "llm_gateway", "a2a", "openai_compat", "studio_api", "runner",
  "hitl_gateway", "registry", "telemetry_collector", "credential_store",
]

[[tool.importlinter.contracts]]
name = "Layered architecture"
type = "layers"
layers = [
  "studio_api | runner | hitl_gateway | registry | telemetry_collector | credential_store",
  "compiler | codegen | runner_core | credentials | authz | auth | audit | dataset | guardrails | budget | memory | mcp_client | llm_gateway | a2a | openai_compat",
  "object_storage | secrets_store | kms | messaging | observability | persistence | settings",
  "providify_extensions",
  "core_types",
]
```

---

## 2. Layer 1 — Foundation

### `core_types`

The single most-imported package. Contains:
- `BuilderError` (root of every exception in the codebase).
- IR types: `IRAgentDefinition`, `IRNode`, `IREdge`, `IRTool`, etc.
- Tenant types: `WorkspaceId`, `UserId`, `AgentId`, `Region`, `Plan`.
- API-version constants: `IR_API_VERSION = "builder.io/v1alpha1"`.
- Generic value objects: `ResourceLocator`, `Pagination`, `Cursor`.

**May import from:** stdlib only. **No third-party deps allowed**. This
keeps `core_types` portable and import-cycle-safe.

### `testing`

In-memory fakes of every Protocol and shared pytest fixtures.

**May import from:** `core_types`, `providify_extensions`, third-party
libs. May also import any abstract type via `from <package>.abc import ...`
to implement fakes — but **never** the concrete `impl/` modules.

### Rule

`testing` is the **only** Layer 1 package allowed to import from higher
layers (layer 2's `providify_extensions`). This exception exists because
its fakes need to register as `@Alternative` providify components.

---

## 3. Layer 2 — DI extensions

### `providify_extensions`

Provides:
- **Qualifier types** (`@Qualifier class OpenAI`, etc.) — see
  `02-di-wiring-map.md`.
- **Interceptors** (`BudgetInterceptor`, `TelemetryInterceptor`,
  `AuditInterceptor`, `TransactionInterceptor`, `CircuitBreakerInterceptor`,
  `RetryInterceptor`).
- **Stereotypes** (composed annotations like `@TenantSingleton`).
- **Event base classes** (`BuilderEvent` and all typed events).
- **Markers** for interceptor binding (`@BudgetTracked`, `@Telemetered`,
  `@Audited`, `@Transactional`).
- A small helper layer: `_unwrap_classvar`, `_maybe_default` for the
  provider-pattern selection.

**May import from:** `core_types`, providify itself, stdlib.

This package is allowed to be a "junction box" — many things depend on it,
and that's fine because it sits at the bottom and contains no business
logic.

---

## 4. Layer 3 — Infrastructure abstractions

These packages each define a single Protocol or family of Protocols
plus their implementations. **They are the canonical place for the
provider pattern from `architecture/16-deployment-flexibility-and-providers.md`.**

| Package | Defines | Has `impl/` for |
|---|---|---|
| `object_storage` | `AbstractObjectStore` | `LocalFsObjectStore`, `MinioObjectStore`, `S3ObjectStore`, `GcsObjectStore`, `AzureBlobObjectStore` |
| `secrets_store` | `AbstractSecretStore` | `FileSecretStore`, `VaultSecretStore`, `AwsSecretsManagerStore`, `GcpSecretManagerStore` |
| `kms` | `AbstractKmsSigner`, `AbstractKmsEncryptor` | `LocalKms` (age), `VaultTransitKms`, `AwsKms`, `GcpKms` |
| `messaging` | `AbstractEventPublisher`, `AbstractEventSubscriber` | `NatsPublisher`, `RedisStreamsPublisher` (deferred), `KafkaPublisher` (deferred) |
| `observability` | `Tracer`, `Meter`, `LogExporter` factories | OTel pipelines per profile |
| `persistence` | `AsyncEngineFactory`, `TenantSchemaRouter`, `AbstractRepository[T]` | Postgres-only in v1; per-profile pool sizes |
| `settings` | `load_settings()` helper | (no implementations — generic over `BaseSettings`) |

**May import from:** Layer 1 + Layer 2.

**May NOT import from:** another Layer 3 package, except:
- `messaging`, `persistence`, `observability` may import `kms` for
  signing tokens / encrypting at rest.
- `secrets_store` may import `kms` (envelope encryption).
- `object_storage` may import `kms` (LocalFsObjectStore signs presigned URLs).
- `persistence` may import `observability` (instrumentation).

These narrow exceptions are **whitelisted** in `pyproject.toml`:

```toml
[[tool.importlinter.contracts]]
name = "Infra cross-imports whitelist"
type = "forbidden"
source_modules = ["object_storage", "secrets_store", "messaging", "observability"]
forbidden_modules = ["compiler", "codegen", "runner_core", "credentials",
                     "authz", "auth", "audit", "dataset", "guardrails",
                     "budget", "memory", "mcp_client", "llm_gateway",
                     "a2a", "openai_compat"]
# (Note: layered contract above already enforces no upward; this is belt-and-suspenders.)
```

---

## 5. Layer 4 — Domain packages

These packages are the meat of the platform. Each is a coherent unit
of capability composed from Layer 3 abstractions.

| Package | Owns | Notable abstractions |
|---|---|---|
| `compiler` | YAML → IR pipeline | `AbstractCompilerPhase`, `CompileResult` |
| `codegen` | IR → Python project | `AbstractCodegenBackend`, `GeneratedFile` |
| `runner_core` | Agent execution loop | `AgentLoader`, `AgentExecutor`, `MediatedCallExecutor` |
| `credentials` | Credential metadata + bootstrap | `AbstractCredentialStore`, `BootstrapClient` |
| `authz` | RBAC + ABAC + ACL | `AbstractAuthorizer`, `AbstractAclStore`, `AbacEvaluator` |
| `auth` | AuthN providers | `AbstractAuthProvider`, JWT signing/verification |
| `audit` | Append-only audit log | `AbstractAuditSink`, `AuditEvent` |
| `dataset` | Chat I/O capture | `DatasetCapturePublisher`, `PiiRedactor` |
| `guardrails` | Pre/post LLM guards | `AbstractInputGuard`, `AbstractOutputGuard` |
| `budget` | Token + cost accounting | `AbstractBudgetStore`, `TokenEstimator`, `AbstractBudgetPolicy` |
| `memory` | Long-term memory | `AbstractVectorStore`, `AbstractEpisodicStore`, `AbstractKvStore` |
| `mcp_client` | MCP transport client | `AbstractMcpTransport`, `McpToolCatalog` |
| `llm_gateway` | LLM provider abstraction | `AbstractLLMProvider`, `LlmRouter` |
| `a2a` | Agent-to-Agent server + client | `A2aServer`, `A2aClient`, `AgentCard` |
| `openai_compat` | OpenAI Chat Completions surface | `ChatCompletionRequest`, `ChatCompletionResponse`, `OpenAiCompatRouter` |

**May import from:** Layer 1, 2, 3.

**May import sideways within Layer 4** — but only via the abstract
types of the target package, never via `impl/`. Common sideways imports:
- `runner_core` imports from `llm_gateway`, `mcp_client`, `memory`,
  `guardrails`, `budget`, `credentials` (it orchestrates them).
- `codegen` imports from `compiler` (consumes `IRAgentDefinition`).
- `dataset` imports from `llm_gateway` (subscribes to LLM call events).

The directional rule for sideways imports is documented in each
package's tech-design doc under "Connection points."

---

## 6. Layer 5 — Services

The deployable processes. Each service has its own
`services/<name>/src/<name>/` tree.

**May import from:** any layer below. Services are the **only** place
where multiple Layer 4 packages compose into a deliverable.

**May NOT be imported from:** anywhere. A package importing a service
is a circular dependency by definition.

---

## 7. Special cases

### `core_types` is allowed to grow only by RFC

Because every package depends on it, `core_types` changes are
high-blast-radius. PRs that touch `core_types` require sign-off from
two maintainers and an RFC describing the IR or value-object change.

### `providify_extensions` is read-mostly

Adding a new qualifier or interceptor here is fine and frequent. But
**reorganizing** the qualifier hierarchy or changing interceptor
binding semantics is a breaking change for everyone — same RFC
discipline as `core_types`.

### `testing` may grow freely

New fakes are pure additions; no version concerns.

### Avoid Layer 4 ↔ Layer 4 cycles by using Events

If `dataset` needs to react to an LLM call, the right pattern is:
- `llm_gateway` fires an in-process `LlmCallCompleted` event (defined
  in `providify_extensions`).
- `dataset` observes via `@Observes(LlmCallCompleted)`.

This avoids `dataset` importing from `llm_gateway` (or the reverse).
The events catalog lives in `02-di-wiring-map.md` §Events.

---

## 8. The full graph (mermaid)

```mermaid
flowchart BT
    %% Layer 1
    CT[core_types]
    TS[testing]

    %% Layer 2
    PE[providify_extensions]

    %% Layer 3
    OS[object_storage]
    SS[secrets_store]
    KMS[kms]
    MSG[messaging]
    OBS[observability]
    PRS[persistence]
    SET[settings]

    %% Layer 4
    AUTH[auth]
    AUTHZ[authz]
    AUD[audit]
    BUD[budget]
    CRD[credentials]
    DST[dataset]
    GRD[guardrails]
    LLM[llm_gateway]
    MEM[memory]
    MCP[mcp_client]
    A2A[a2a]
    OAI[openai_compat]
    CMP[compiler]
    CGN[codegen]
    RNC[runner_core]

    %% Layer 5
    SAPI[studio-api]
    RNR[runner]
    HITL[hitl-gateway]
    REG[registry]
    TEL[telemetry-collector]
    CST[credential-store]

    %% Edges (direction = imports)
    PE --> CT
    TS --> CT
    TS --> PE

    OS --> PE; OS --> KMS
    SS --> PE; SS --> KMS
    KMS --> PE
    MSG --> PE; MSG --> KMS
    OBS --> PE
    PRS --> PE; PRS --> OBS
    SET --> PE

    AUTH --> KMS; AUTH --> PRS; AUTH --> SS
    AUTHZ --> PRS; AUTHZ --> AUD; AUTHZ --> MSG
    AUD --> PRS; AUD --> MSG; AUD --> OS
    BUD --> PRS; BUD --> MSG; BUD --> OBS
    CRD --> SS; CRD --> KMS; CRD --> AUD
    DST --> OS; DST --> MSG; DST --> AUD
    GRD --> OBS; GRD --> AUD
    LLM --> OBS; LLM --> KMS
    MEM --> PRS; MEM --> KMS
    MCP --> KMS; MCP --> OBS
    A2A --> KMS; A2A --> AUTH; A2A --> OBS
    OAI --> AUTH; OAI --> OBS
    CMP --> OBS; CMP --> AUD
    CGN --> CMP
    RNC --> LLM; RNC --> MCP; RNC --> MEM; RNC --> CRD
    RNC --> GRD; RNC --> BUD; RNC --> AUTHZ; RNC --> A2A
    RNC --> DST; RNC --> AUD

    SAPI --> AUTH; SAPI --> AUTHZ; SAPI --> AUD; SAPI --> CMP; SAPI --> CGN
    SAPI --> CRD; SAPI --> PRS; SAPI --> MSG; SAPI --> OBS; SAPI --> OS
    RNR --> RNC; RNR --> A2A; RNR --> OAI; RNR --> OBS; RNR --> AUD
    HITL --> MSG; HITL --> PRS; HITL --> AUD; HITL --> AUTH
    REG --> PRS; REG --> MSG; REG --> OBS
    TEL --> MSG; TEL --> OS; TEL --> OBS; TEL --> DST
    CST --> SS; CST --> KMS; CST --> AUD; CST --> AUTH
```

Compile this with mermaid in any markdown viewer to see the layered
DAG. Notice:
- All edges point downward (toward earlier layers).
- No layer-1 or layer-2 node has incoming edges from layer 3+ that
  go through forbidden paths.
- The runner sits at the apex and depends on the most packages — by
  design, it's the orchestrator.

---

## 9. Adding a new package — checklist

When introducing a new package:

```
1. Pick its layer. If unsure, go one layer higher than instinct says.
2. Decide its package name (lower_snake_case, noun, < 16 chars).
3. Create `packages/<name>/` with the standard skeleton (00-conventions §1).
4. Add to `pyproject.toml` workspace members.
5. Add to importlinter `root_packages`.
6. Add to the layer line in importlinter's "Layered architecture" contract.
7. Write `tech-design/packages/<name>.md` with classes + integration points.
8. Update this doc (§ table for the relevant layer + mermaid graph).
9. Submit PR.
```

Reviewers will reject any PR that introduces a package without updating
this doc.
