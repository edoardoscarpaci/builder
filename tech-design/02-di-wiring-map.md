# 02 — DI Wiring Map

> **Purpose:** A single document where every providify
> `@Configuration` module, every `@Qualifier` type, every `@Interceptor`,
> every `@Stereotype`, and every cross-service NATS topic is enumerated.
> When you need to know "where does X get bound?" — this is the doc.

---

## 1. Configuration module catalogue

Every package that participates in DI ships a `<Subsystem>Config` class
in its `di.py`. The root configuration of each service composes these
by injection (Spring-style — see
`architecture/03-providify-di-conventions.md` §1).

### Per-package configurations

| Package | Config class | What it binds |
|---|---|---|
| `core_types` | (no config — just types) | — |
| `providify_extensions` | (no config — just decorators) | — |
| `settings` | `SettingsConfig` | `load_settings()` factory; profile loader |
| `object_storage` | `ObjectStorageSettingsConfig`, `ObjectStorageConfig` | Settings; `AbstractObjectStore` (qualified per impl, `@Default` to active) |
| `secrets_store` | `SecretsSettingsConfig`, `SecretsConfig` | Settings; `AbstractSecretStore` |
| `kms` | `KmsSettingsConfig`, `KmsConfig` | Settings; `AbstractKmsSigner`, `AbstractKmsEncryptor` |
| `messaging` | `MessagingSettingsConfig`, `MessagingConfig` | Settings; `AbstractEventPublisher`, `AbstractEventSubscriber` |
| `observability` | `ObservabilitySettingsConfig`, `ObservabilityConfig` | Settings; `Tracer`, `Meter`, OTel exporter, all `@Interceptor` instances |
| `persistence` | `PersistenceSettingsConfig`, `PersistenceConfig` | Settings; `AsyncEngine`, `AsyncSessionFactory`, `TenantSchemaRouter`, repository classes |
| `auth` | `AuthSettingsConfig`, `AuthConfig` | Settings; `AbstractAuthProvider` (qualified per impl); JWT signer |
| `authz` | `AuthzConfig` | `AbstractAuthorizer`, `AbstractAclStore`, `AbacEvaluator`, Casbin enforcer factory |
| `audit` | `AuditConfig` | `AbstractAuditSink`, `AuditInterceptor` |
| `budget` | `BudgetConfig` | `AbstractBudgetStore`, `TokenEstimator`, `AbstractBudgetPolicy`, `BudgetInterceptor` |
| `credentials` | `CredentialsConfig` | `AbstractCredentialStore`, `BootstrapClient` |
| `dataset` | `DatasetConfig` | `DatasetCapturePublisher`, `PiiRedactor`, `DatasetCaptureLLMDecorator` (conditional) |
| `guardrails` | `GuardrailsConfig` | `AbstractInputGuard` instances; `AbstractOutputGuard` instances; `GuardrailLLMDecorator` |
| `llm_gateway` | `LlmSettingsConfig`, `LlmProvidersConfig` | Settings; `AbstractLLMProvider` per `@Qualifier`; `LlmRouter` |
| `memory` | `MemoryConfig` | `AbstractVectorStore`, `AbstractEpisodicStore`, `AbstractKvStore` |
| `mcp_client` | `McpClientConfig` | `AbstractMcpTransport`, `McpToolCatalog` |
| `compiler` | `CompilerConfig` | `Compiler`, all `AbstractCompilerPhase` instances |
| `codegen` | `CodegenConfig` | `CodegenBackendRegistry`, `AbstractCodegenBackend` per backend |
| `runner_core` | `RunnerCoreConfig` | `AgentLoader`, `AgentExecutor`, `MediatedCallExecutor`, `Checkpointer` |
| `a2a` | `A2aConfig` | `A2aServer`, `A2aClient`, `AgentCardCache` |
| `openai_compat` | `OpenAiCompatConfig` | `OpenAiCompatRouter`, request/response mappers |

### Per-service root configurations

Every service has a root `<ServiceName>Config` in
`services/<name>/src/<name>/di.py` that imports and composes the
package configurations it needs.

```
services/studio-api/      → StudioApiConfig
services/runner/           → RunnerConfig
services/hitl-gateway/     → HitlGatewayConfig
services/registry/         → RegistryConfig
services/credential-store/ → CredentialStoreConfig
services/telemetry-collector/ → TelemetryCollectorConfig
```

### What each service composes

Read top-to-bottom: each row is a Layer 4 + Layer 3 package the service
depends on directly. The implication: every Configuration module on
the right is `Inject`-ed into the service's root config.

| Service | Composes |
|---|---|
| `studio-api` | settings, persistence, observability, messaging, secrets_store, kms, object_storage, auth, authz, audit, credentials, compiler, codegen, dataset (publisher only) |
| `runner` | settings, persistence (read-only repos), observability, messaging, secrets_store, kms, llm_gateway, memory, mcp_client, credentials (bootstrap), guardrails, budget, audit, authz (in-process), runner_core, a2a, openai_compat, dataset (decorator) |
| `hitl-gateway` | settings, persistence, observability, messaging, auth, audit |
| `registry` | settings, persistence, observability, messaging |
| `credential-store` | settings, persistence (metadata only), observability, secrets_store, kms, audit, auth |
| `telemetry-collector` | settings, observability, messaging, object_storage, dataset |

### The composition pattern

```python
# services/runner/src/runner/di.py
from providify import Configuration, Inject

# Settings + Layer 3 abstractions
from settings.di import SettingsConfig
from observability.di import ObservabilitySettingsConfig, ObservabilityConfig
from persistence.di import PersistenceSettingsConfig, PersistenceConfig
from messaging.di import MessagingSettingsConfig, MessagingConfig
from secrets_store.di import SecretsSettingsConfig, SecretsConfig
from kms.di import KmsSettingsConfig, KmsConfig
# Layer 4 domain packages
from llm_gateway.di import LlmSettingsConfig, LlmProvidersConfig
from memory.di import MemoryConfig
from mcp_client.di import McpClientConfig
from credentials.di import CredentialsConfig
from guardrails.di import GuardrailsConfig
from budget.di import BudgetConfig
from audit.di import AuditConfig
from authz.di import AuthzConfig
from runner_core.di import RunnerCoreConfig
from a2a.di import A2aConfig
from openai_compat.di import OpenAiCompatConfig
from dataset.di import DatasetConfig


@Configuration
class RunnerConfig:
    """Root DI for the runner service."""

    def __init__(
        self,
        # Settings — installed first so impl-selectors can read them
        settings:           Inject[SettingsConfig],
        obs_settings:       Inject[ObservabilitySettingsConfig],
        pers_settings:      Inject[PersistenceSettingsConfig],
        msg_settings:       Inject[MessagingSettingsConfig],
        sec_settings:       Inject[SecretsSettingsConfig],
        kms_settings:       Inject[KmsSettingsConfig],
        llm_settings:       Inject[LlmSettingsConfig],
        # Infrastructure abstractions (Layer 3)
        observability:      Inject[ObservabilityConfig],
        persistence:        Inject[PersistenceConfig],
        messaging:          Inject[MessagingConfig],
        secrets:            Inject[SecretsConfig],
        kms:                Inject[KmsConfig],
        # Domain packages (Layer 4)
        llm_providers:      Inject[LlmProvidersConfig],
        memory:             Inject[MemoryConfig],
        mcp_client:         Inject[McpClientConfig],
        credentials:        Inject[CredentialsConfig],
        guardrails:         Inject[GuardrailsConfig],
        budget:             Inject[BudgetConfig],
        audit:              Inject[AuditConfig],
        authz:              Inject[AuthzConfig],
        runner_core:        Inject[RunnerCoreConfig],
        a2a:                Inject[A2aConfig],
        openai_compat:      Inject[OpenAiCompatConfig],
        dataset:            Inject[DatasetConfig],
    ) -> None:
        # providify installs each subsystem in order. Settings come first
        # because impl-selectors depend on them.
        pass
```

The order of parameters is by intent: settings → infrastructure →
domain. providify resolves them in that order; if a domain package
needs an infrastructure binding, it's already there.

---

## 2. Qualifier taxonomy

All qualifier types live in
`packages/providify_extensions/src/providify_extensions/qualifiers.py`.
Strings are forbidden as qualifiers (refactor-hostile).

```python
# packages/providify_extensions/src/providify_extensions/qualifiers.py
from __future__ import annotations
from providify import Qualifier


# ── LLM providers ──────────────────────────────────────────────────────
@Qualifier
class OpenAI: ...
@Qualifier
class Anthropic: ...
@Qualifier
class Bedrock: ...
@Qualifier
class Vertex: ...
@Qualifier
class Ollama: ...
@Qualifier
class VLlm: ...
@Qualifier
class LiteLlm: ...
@Qualifier
class LangChainAdapter: ...


# ── Object storage backends ────────────────────────────────────────────
@Qualifier
class LocalFsStore: ...
@Qualifier
class MinioStore: ...
@Qualifier
class S3Store: ...
@Qualifier
class GcsStore: ...
@Qualifier
class AzureBlobStore: ...


# ── Secret store backends ──────────────────────────────────────────────
@Qualifier
class FileSecretStore: ...
@Qualifier
class VaultSecretStore: ...
@Qualifier
class AwsSecretsManager: ...
@Qualifier
class GcpSecretManager: ...


# ── KMS backends ───────────────────────────────────────────────────────
@Qualifier
class LocalKms: ...
@Qualifier
class VaultTransitKms: ...
@Qualifier
class AwsKmsBackend: ...
@Qualifier
class GcpKmsBackend: ...


# ── Authentication providers ───────────────────────────────────────────
# Per M3 [DECIDED]: v1 ships ONE auth provider (`OidcAuthProvider`);
# the choice of IdP (Authelia / Keycloak / Dex / Auth0 / Okta / ...) is
# a deployment-time configuration, not a code-level qualifier.
# `LocalAuth` is intentionally REMOVED from the catalog.
@Qualifier
class OidcAuth: ...
# v1.1+ — Phase 8 SaaS adds these as ADDITIONAL OIDC issuers,
# preserved as separate qualifiers because their token shapes /
# claim mappings have vendor specifics worth distinguishing.
@Qualifier
class WorkOsAuth: ...
@Qualifier
class ClerkAuth: ...


# ── Vector store backends ──────────────────────────────────────────────
@Qualifier
class PgVector: ...
@Qualifier
class Qdrant: ...


# ── Embedders ──────────────────────────────────────────────────────────
@Qualifier
class OpenAIEmbeddings: ...
@Qualifier
class CohereEmbeddings: ...
@Qualifier
class LocalEmbeddings: ...


# ── Message bus subjects ───────────────────────────────────────────────
@Qualifier
class StudioEventsBus: ...
@Qualifier
class TelemetryBus: ...
@Qualifier
class HitlEventsBus: ...
@Qualifier
class RegistryHeartbeatBus: ...
@Qualifier
class DatasetCaptureBus: ...
@Qualifier
class BudgetEventsBus: ...
@Qualifier
class AuditEventsBus: ...
@Qualifier
class AuthzPolicyChangedBus: ...


# ── Codegen backends ───────────────────────────────────────────────────
@Qualifier
class LangGraphBackend: ...
@Qualifier
class CrewAIBackend: ...
@Qualifier
class AutoGenBackend: ...
@Qualifier
class DSPyBackend: ...


# ── Compiler phase labels (used to resolve InjectInstances ordering) ───
@Qualifier
class ParsePhase: ...
@Qualifier
class ValidatePhase: ...
@Qualifier
class TypeCheckPhase: ...
@Qualifier
class ScopeCheckPhase: ...
@Qualifier
class ResolveCredentialsPhase: ...
@Qualifier
class EmitIrPhase: ...


# ── Persistence regions ────────────────────────────────────────────────
@Qualifier
class UsRegion: ...
@Qualifier
class EuRegion: ...


# ── HITL sink kinds ────────────────────────────────────────────────────
@Qualifier
class HitlEmailSink: ...
@Qualifier
class HitlSlackSink: ...
@Qualifier
class HitlWebhookSink: ...
```

### How to use a qualifier

```python
from typing import Annotated
from providify import Inject, InjectInstances, InjectMeta, Singleton
from llm_gateway.abc import AbstractLLMProvider
from providify_extensions.qualifiers import OpenAI, Anthropic


@Singleton
class LlmRouter:
    def __init__(
        self,
        all_providers: InjectInstances[AbstractLLMProvider],
        openai:    Annotated[AbstractLLMProvider, InjectMeta(qualifier=OpenAI)],
        anthropic: Annotated[AbstractLLMProvider, InjectMeta(qualifier=Anthropic)],
    ) -> None:
        self._all = all_providers
        self._openai = openai
        self._anthropic = anthropic
```

### Adding a new qualifier — checklist

```
1. Edit `packages/providify_extensions/src/providify_extensions/qualifiers.py`.
2. Group it under the right comment header.
3. Update this doc (§ Qualifier taxonomy) so the catalog stays current.
4. The new qualifier is now available everywhere that imports
   providify_extensions.
```

---

## 3. Interceptor catalogue

`@Interceptor` + `@AroundInvoke` is the only mechanism we use for
cross-cutting concerns.

| Interceptor | Defined in | Target | Order | Marker |
|---|---|---|---|---|
| `TelemetryInterceptor` | `observability/interceptors/telemetry.py` | `AbstractLLMProvider.acomplete/astream`, `AbstractMcpTransport.call`, `AgentExecutor.run` | 100 | `@Telemetered` |
| `BudgetInterceptor` | `budget/interceptors/budget.py` | `AbstractLLMProvider.acomplete/astream` | 90 | `@BudgetTracked` |
| `AuditInterceptor` | `audit/interceptors/audit.py` | service methods on `AgentService.*`, `CredentialService.*`, `DefinitionService.publish`, `AuthorizerImpl.check` (state-changing only) | 80 | `@Audited` |
| `TransactionInterceptor` | `persistence/interceptors/transaction.py` | repository write methods | 70 | `@Transactional` |
| `CircuitBreakerInterceptor` | `observability/interceptors/circuit_breaker.py` | external HTTP (`HttpCallExecutor`, `McpHttpTransport`) | 60 | `@CircuitProtected` |
| `RetryInterceptor` | `observability/interceptors/retry.py` | external HTTP | 50 | `@Retryable` |

**Order semantics:** higher number wraps **outer** — so the request
flows through 100 → 90 → 80 → 70 → 60 → 50 → real method, and
exceptions bubble in reverse.

The marker decorators (`@Telemetered`, `@BudgetTracked`, etc.) live in
`providify_extensions.markers` and are applied to the target methods:

```python
# packages/llm_gateway/src/llm_gateway/abc.py
from providify_extensions.markers import BudgetTracked, Telemetered


class AbstractLLMProvider(ABC):
    @BudgetTracked
    @Telemetered
    @abstractmethod
    async def acomplete(
        self, messages: list[Message], **kwargs: Any
    ) -> CompletionResult: ...

    @BudgetTracked
    @Telemetered
    @abstractmethod
    def astream(
        self, messages: list[Message], **kwargs: Any
    ) -> AsyncIterator[StreamChunk]: ...
```

### Interceptor registration — happens in each `@Configuration`

```python
# packages/budget/src/budget/di.py
from providify import Configuration, Inject, Singleton
from budget.interceptors.budget import BudgetInterceptor


@Configuration
class BudgetConfig:
    def __init__(
        self,
        store: Inject[AbstractBudgetStore],
        estimator: Inject[TokenEstimator],
        policy: Inject[AbstractBudgetPolicy],
    ) -> None:
        self._deps = (store, estimator, policy)

    @Provider(singleton=True)
    def budget_interceptor(self) -> BudgetInterceptor:
        return BudgetInterceptor(...)

    @PostConstruct
    def register(self, container: DIContainer) -> None:
        container.add_interceptor(self.budget_interceptor())
```

> Note: providify's `add_interceptor` API takes an instance; the
> Configuration module is responsible for creating + registering it.

### Adding a new interceptor — checklist

```
1. Define the marker decorator in providify_extensions.markers if new.
2. Implement the interceptor class with @AroundInvoke.
3. Add it to a @Configuration; register via container.add_interceptor.
4. Apply the marker to the target methods in their abc.py.
5. Update this doc (§ Interceptor catalogue).
6. Order: pick a number; document why if it must come before/after others.
```

---

## 4. Decorator catalogue (interface delegation, not @Interceptor)

`@Decorator` + `Delegate[T]` wraps an interface implementation with
behavior that **changes type semantics** (can short-circuit / transform
input/output).

| Decorator | Wraps | Purpose |
|---|---|---|
| `GuardrailLLMDecorator` | `AbstractLLMProvider` | Run input/output guardrails before/after every LLM call |
| `DatasetCaptureLLMDecorator` | `AbstractLLMProvider` | Publish `ChatTurnCaptured` events per LLM call (conditional on agent.observability.dataset_collection) |
| `RegionEnforcementSecretStoreDecorator` | `AbstractSecretStore` | Reject reads if subject region ≠ secret region |
| `EncryptedAtRestObjectStoreDecorator` | `AbstractObjectStore` | Wrap put/get with KMS envelope encryption (LocalFsObjectStore + sensitive prefixes) |

These are activated **conditionally** via providify `@Alternative` +
`enable_alternative()`. Activation lives in the relevant Configuration
module's `@PostConstruct`.

---

## 5. Stereotype catalogue

```python
# packages/providify_extensions/src/providify_extensions/stereotypes.py
from providify import Stereotype, Singleton, Component, Priority
from providify.metadata import Scope


# Singletons that participate in tenant resolution; priority above defaults.
TenantSingleton = Stereotype(scope=Scope.SINGLETON, priority=10, inherited=True)


# Plumbing singletons (publishers, clients) — highest priority.
InfraSingleton = Stereotype(scope=Scope.SINGLETON, priority=5, inherited=True)


# Pure-logic stateless helpers.
StatelessHelper = Stereotype(scope=Scope.DEPENDENT, priority=0)


# Repository pattern — singleton with transaction interceptor by default.
DomainRepository = Stereotype(scope=Scope.SINGLETON, priority=1, inherited=True)


# Application service — singleton with audit interceptor.
ApplicationService = Stereotype(scope=Scope.SINGLETON, priority=1, inherited=True)
```

Usage:

```python
from providify_extensions.stereotypes import TenantSingleton, ApplicationService

@TenantSingleton
class AgentService: ...

@ApplicationService
class CredentialService: ...
```

The stereotype itself doesn't apply the interceptor — it just shapes
scope and priority. Interceptors are applied via marker decorators on
the target methods (§3).

---

## 6. Event bus topology

### In-process events (providify `Event[T]` + `@Observes`)

Used inside a single service for fan-out of events that don't cross
process boundaries.

| Event class | Fired by | Observed by |
|---|---|---|
| `WorkspaceCreated` | studio-api on workspace POST | persistence (provision schema), authz (seed roles), audit |
| `AgentPublished` | studio-api on Publish | runner (cache invalidate), registry (refresh card) |
| `AgentDeployed` | studio-api on Deploy | runner (preload), telemetry-collector (emit metric) |
| `LlmCallStarted` | `llm_gateway` impls before vendor call | observability (start span) |
| `LlmCallCompleted` | `llm_gateway` impls after vendor call | dataset (publish capture), budget (true-up) |
| `HitlPauseRequested` | runner_core when HITL node hit | hitl-gateway (notify users), audit |
| `HitlDecisionReceived` | hitl-gateway when human approves | runner_core (resume), audit |
| `BudgetThresholdCrossed` | budget when limit hit | studio-api (notify UI), audit |
| `GuardrailViolation` | guardrails when blocked | audit, dataset (skip capture) |
| `AuthzCheckPerformed` | authz on every check | audit (sampled) |
| `AuthzPolicyChanged` | authz when CRUD on policy | authz (invalidate enforcer cache, all replicas via NATS) |

All event classes are frozen dataclasses extending `BuilderEvent`
(defined in `providify_extensions.events`).

### Cross-service events (NATS JetStream)

When events must reach another service, they go via NATS subjects.

| Subject | Direction | Payload |
|---|---|---|
| `studio.events.workspace.created` | studio-api → audit, billing | `WorkspaceCreatedEnvelope` |
| `studio.events.agent.published` | studio-api → runner | `AgentPublishedEnvelope` |
| `studio.events.agent.deployed` | studio-api → runner, registry | `AgentDeployedEnvelope` |
| `runner.telemetry.spans` | runner → telemetry-collector | OTLP `ExportTraceServiceRequest` (proto) |
| `runner.telemetry.metrics` | runner → telemetry-collector | OTLP `ExportMetricsServiceRequest` (proto) |
| `runner.dataset.chat` | runner → telemetry-collector | `ChatTurnCapturedEnvelope` |
| `hitl.events.pause_requested` | runner → hitl-gateway | `HitlPauseRequestedEnvelope` |
| `hitl.events.decision_received` | hitl-gateway → runner | `HitlDecisionReceivedEnvelope` |
| `registry.heartbeat` | runner → registry | `RunnerHeartbeatEnvelope` |
| `budget.events.threshold_crossed` | runner → studio-api | `BudgetThresholdEnvelope` |
| `audit.events` | every service → audit collector | `AuditEventEnvelope` |
| `authz.policy.changed` | studio-api → all (Casbin watcher) | empty body, just a reload trigger |

Subjects are typed via the `messaging.topics.Topic` StrEnum.

```python
# packages/messaging/src/messaging/topics.py
from enum import StrEnum


class Topic(StrEnum):
    STUDIO_WORKSPACE_CREATED   = "studio.events.workspace.created"
    STUDIO_AGENT_PUBLISHED     = "studio.events.agent.published"
    STUDIO_AGENT_DEPLOYED      = "studio.events.agent.deployed"
    RUNNER_TELEMETRY_SPANS     = "runner.telemetry.spans"
    RUNNER_TELEMETRY_METRICS   = "runner.telemetry.metrics"
    RUNNER_DATASET_CHAT        = "runner.dataset.chat"
    HITL_PAUSE_REQUESTED       = "hitl.events.pause_requested"
    HITL_DECISION_RECEIVED     = "hitl.events.decision_received"
    REGISTRY_HEARTBEAT         = "registry.heartbeat"
    BUDGET_THRESHOLD_CROSSED   = "budget.events.threshold_crossed"
    AUDIT_EVENTS               = "audit.events"
    AUTHZ_POLICY_CHANGED       = "authz.policy.changed"
```

Envelopes are Pydantic models in `messaging.contracts`:

```python
# packages/messaging/src/messaging/contracts/agent.py
from pydantic import BaseModel
from datetime import datetime


class AgentPublishedEnvelope(BaseModel):
    correlation_id: str
    workspace_id: str
    agent_id: str
    agent_version_id: str
    yaml_sha256: str
    published_at: datetime
    published_by: str
```

Each envelope class has a corresponding JSON Schema in
`messaging/contracts/schemas/<topic>.json` for cross-language clients.

### Adding a new topic — checklist

```
1. Add the StrEnum member in messaging.topics.Topic.
2. Define the envelope Pydantic model in messaging/contracts/<topic>.py.
3. Generate the JSON Schema (committed to messaging/contracts/schemas/).
4. Update this doc (§ NATS subjects).
5. Producer + consumer must reference the topic via the StrEnum.
```

---

## 7. Lifecycle hook conventions

`@PostConstruct` and `@PreDestroy` are used universally for resource
management. Patterns:

| Use case | Hook | Example |
|---|---|---|
| Open external connection | `@PostConstruct` async | `NatsPublisher.connect()` |
| Pre-create singletons | container.awarm_up() at lifespan start | (no decorator — the API call) |
| Drain & close on shutdown | `@PreDestroy` async | `NatsPublisher.close()` |
| Per-request resource | `@RequestScoped` + `@PreDestroy` (sync) | `DbSession.close()` |

### Standard service lifespan

```python
# services/<svc>/src/<svc>/lifespan.py
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    container = DIContainer()
    await container.ainstall(<ServiceName>Config)
    container.scan("<svc>", recursive=True)
    await container.awarm_up()                       # fail fast on bad wiring
    app.state.container = container
    try:
        yield
    finally:
        await container.ashutdown()                  # @PreDestroy on every singleton
```

---

## 8. The wiring boot sequence (across container.awarm_up)

When the container warms up, providify resolves singletons in topological
order based on their dependencies. The sequence below shows the order
for the runner's `RunnerConfig`:

```
1. Settings layer
   - SettingsConfig         (loads profile + base settings)
   - ObservabilitySettings, PersistenceSettings, MessagingSettings,
     SecretsSettings, KmsSettings, LlmSettings, ...
       — each is a frozen pydantic-settings instance.

2. Infrastructure layer
   - KmsConfig              → AbstractKmsSigner / AbstractKmsEncryptor
   - SecretsConfig          → AbstractSecretStore   (depends on KMS for envelope)
   - ObjectStorageConfig    → AbstractObjectStore   (depends on KMS for presigned)
   - PersistenceConfig      → AsyncEngine, TenantSchemaRouter
   - MessagingConfig        → AbstractEventPublisher (PostConstruct: connect)
   - ObservabilityConfig    → Tracer, Meter, registers all interceptors

3. Domain layer
   - AuthConfig             → AbstractAuthProvider, JWT signer
   - AuthzConfig            → AbstractAuthorizer (Casbin enforcer LRU)
   - AuditConfig            → AbstractAuditSink, AuditInterceptor
   - BudgetConfig           → AbstractBudgetStore, BudgetInterceptor
   - CredentialsConfig      → AbstractCredentialStore, BootstrapClient
   - LlmProvidersConfig     → All AbstractLLMProvider impls (qualified)
   - GuardrailsConfig       → guards + GuardrailLLMDecorator (activated)
   - DatasetConfig          → DatasetCapturePublisher; conditionally activates
                              DatasetCaptureLLMDecorator
   - MemoryConfig           → AbstractVectorStore, AbstractEpisodicStore, AbstractKvStore
   - McpClientConfig        → AbstractMcpTransport, McpToolCatalog
   - RunnerCoreConfig       → AgentLoader, AgentExecutor, MediatedCallExecutor
   - A2aConfig              → A2aServer
   - OpenAiCompatConfig     → OpenAiCompatRouter

4. Heartbeat task
   - lifespan starts asyncio.create_task(_heartbeat_loop) after warm_up.
```

If any step fails, the lifespan raises before yielding — the FastAPI
process never reports ready. This is intentional (fail fast).

---

## 9. The injection cheat sheet (per CODING_STANDARD §3 of provify-di-conventions)

| Need | Annotation |
|---|---|
| Single binding, eager | `Inject[T]` |
| Single binding, lazy (break cycles) | `Lazy[T]` |
| Single binding, narrow scope into wide | `Live[T]` |
| Many bindings | `InjectInstances[T]` |
| Programmatic (qualifier at runtime) | `Instance[T]` |
| Distinguish vendors | `Annotated[T, InjectMeta(qualifier=OpenAI)]` |
| Optional binding | `Annotated[T, InjectMeta(optional=True)]` |
| All bindings of a qualifier | `Annotated[list[T], InjectMeta(all=True, qualifier=X)]` |
| Cross-cutting concern | `@Interceptor` + `@AroundInvoke` |
| Wrap an interface | `@Decorator` + `Delegate[T]` |
| In-process pub/sub | `Event[T]` + `@Observes` |
| Resource teardown | `@PreDestroy` (or `@Disposes` for `@Provider` outputs) |
