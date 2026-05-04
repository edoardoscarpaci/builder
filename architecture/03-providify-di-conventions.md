# 03 — Providify DI Conventions

> Goal: codify how providify is used **identically across every service** so
> a developer joining the project can predict where wiring lives, what
> qualifiers exist, and how to add a new component.

---

## 1. Where DI lives — `di.py` modules

Every package and every service has at least one `di.py` file. Wiring code is
**only** allowed in `di.py`. Service code uses injection annotations
(`Inject[T]`, `Live[T]`, `Lazy[T]`, `Instance[T]`, `InjectInstances[T]`) and
Protocols/ABCs — never concrete types.

```
packages/llm_gateway/src/llm_gateway/providers/di.py     ← @Configuration LlmProvidersConfig
services/studio-api/src/studio_api/di.py                 ← @Configuration StudioApiConfig (root)
services/runner/src/runner/di.py                         ← @Configuration RunnerConfig (root)
…
```

A service's "root" `di.py` does:

```python
# services/runner/src/runner/di.py
from __future__ import annotations

from providify import Configuration, Inject, Provider, Singleton

from observability.di import ObservabilityConfig
from llm_gateway.providers.di import LlmProvidersConfig
from memory.vector.di import VectorStoreConfig
from mcp_client.transport.di import McpTransportConfig
from messaging.di import MessagingConfig
from credentials.di import CredentialsConfig
from runner_core.di import RunnerCoreConfig

# DESIGN: one root @Configuration that imports the others by composition.
#   ✅ Single starting point for the container; service knows its dependency tree.
#   ✅ Each subsystem stays self-contained and testable in isolation.
#   ❌ Slightly more verbose than container.scan() — but explicit.
#   Alternative considered: scan-everything from a single package — rejected
#   because we want startup to fail loudly when a subsystem is forgotten.

@Configuration
class RunnerConfig:
    """Root DI configuration for the runner service."""

    def __init__(
        self,
        observability: Inject[ObservabilityConfig],
        llm_providers: Inject[LlmProvidersConfig],
        vector_store: Inject[VectorStoreConfig],
        mcp_transport: Inject[McpTransportConfig],
        messaging: Inject[MessagingConfig],
        credentials: Inject[CredentialsConfig],
        runner_core: Inject[RunnerCoreConfig],
    ) -> None:
        # Imports are by reference — providify will install each.
        self._subsystems = (
            observability, llm_providers, vector_store, mcp_transport,
            messaging, credentials, runner_core,
        )
```

The `lifespan.py` of each service runs:

```python
# services/runner/src/runner/lifespan.py
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from providify import DIContainer

from runner.di import RunnerConfig

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Builds the DI container, scans + warms it up, then yields control to FastAPI.

    DESIGN: container lifetime == app lifetime
        ✅ Singletons live for the whole process lifetime
        ✅ awarm_up() pre-creates all singletons → fail fast on bad wiring
        ❌ No multi-tenancy at the singleton boundary — isolation lives at
           @RequestScoped + Live[TenantContext] (see "Multi-tenancy" below)
    """
    container = DIContainer()
    await container.ainstall(RunnerConfig)
    container.scan("runner", recursive=True)              # picks up @Component, @Provider, etc.
    await container.awarm_up()
    app.state.container = container
    try:
        yield
    finally:
        await container.ashutdown()
```

The container is reachable from any FastAPI handler via `request.app.state.container`.

---

## 2. Scope conventions

| providify scope | Used for | Examples |
|---|---|---|
| `@Singleton` | Stateless services, infra clients, registries | `LlmProvidersRegistry`, `VaultClient`, `NatsPublisher`, `OtlpExporter` |
| `@Component` (DEPENDENT) | Pure functions or ephemeral helpers | `TokenEstimator`, `JsonRpcEncoder` |
| `@RequestScoped` | Per-HTTP-request context, per-agent-invocation context | `TenantContext`, `TraceContext`, `BudgetCounter` (per request) |
| `@SessionScoped` | Per-conversation context (chatbot mode) | `ConversationMemoryView`, `ChatStreamState` |

### Multi-tenancy = `@RequestScoped` + `Live[TenantContext]`

The single most-load-bearing pattern in the platform. **A singleton service
cannot inject `TenantContext` directly** — providify's scope checker will
reject it. Use `Live[T]`:

```python
@dataclass(frozen=True)
class TenantContext:
    """Workspace-scoped context populated from the auth token at request time."""
    workspace_id: WorkspaceId
    user_id: UserId
    region: Region
    plan: Plan
    rbac_roles: tuple[Role, ...]


@RequestScoped
class _TenantContextProvider:
    """Reads JWT claims and builds the TenantContext for the current request."""
    # Populated by the auth middleware via container.set_scoped(TenantContext, ...)
    pass


@Singleton
class AgentService:
    def __init__(self, tenant: Live[TenantContext], repo: Inject[AgentRepository]) -> None:
        self._tenant = tenant   # LiveProxy — re-resolves on every .get()
        self._repo = repo

    async def list_agents(self) -> list[Agent]:
        ctx = await self._tenant.aget()             # current request's tenant
        return await self._repo.list(workspace_id=ctx.workspace_id)
```

The auth middleware does:

```python
@app.middleware("http")
async def tenant_middleware(request: Request, call_next: Callable):
    container: DIContainer = request.app.state.container
    async with container.arequest():                # opens RequestScoped scope
        ctx = build_tenant_context_from_jwt(request)
        container.set_scoped(TenantContext, ctx)
        return await call_next(request)
```

---

## 3. Qualifier taxonomy (typed, not strings)

`@Qualifier` types are defined once in `packages/providify_extensions/qualifiers.py`
and imported everywhere. Strings are forbidden as qualifiers (refactor-hostile).

```python
# packages/providify_extensions/src/providify_extensions/qualifiers.py
from __future__ import annotations

from providify import Qualifier

# ── LLM providers ────────────────────────────────────────────────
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
class LangChainAdapter: ...

# ── Vector backends ──────────────────────────────────────────────
@Qualifier
class PgVector: ...

@Qualifier
class Qdrant: ...

# ── Embedders ────────────────────────────────────────────────────
@Qualifier
class OpenAIEmbeddings: ...

@Qualifier
class CohereEmbeddings: ...

@Qualifier
class LocalEmbeddings: ...

# ── Persistence regions ──────────────────────────────────────────
@Qualifier
class UsRegion: ...

@Qualifier
class EuRegion: ...

# ── Codegen backends ─────────────────────────────────────────────
@Qualifier
class LangGraphBackend: ...

@Qualifier
class CrewAIBackend: ...

@Qualifier
class AutoGenBackend: ...

@Qualifier
class DSPyBackend: ...

# ── Message bus selection ────────────────────────────────────────
@Qualifier
class TelemetryBus: ...

@Qualifier
class StudioEventsBus: ...

@Qualifier
class HitlEventsBus: ...
```

Use:

```python
@Singleton
class LlmRouter:
    def __init__(
        self,
        providers: InjectInstances[AbstractLLMProvider],   # all of them
        openai: Annotated[AbstractLLMProvider, InjectMeta(qualifier=OpenAI)],
        anthropic: Annotated[AbstractLLMProvider, InjectMeta(qualifier=Anthropic)],
    ) -> None:
        self._all = providers
        self._openai = openai
        self._anthropic = anthropic
```

---

## 4. Stereotypes (composed annotations)

```python
# packages/providify_extensions/src/providify_extensions/stereotypes.py
from providify import Stereotype, Singleton, Priority

@Stereotype(Singleton, Priority(10))
class TenantSingleton: ...
"""Singleton that participates in tenant resolution; priority above defaults."""

@Stereotype(Singleton, Priority(5))
class InfraSingleton: ...
"""Plumbing singleton (publishers, clients) — highest priority."""

@Stereotype(Component, Priority(0))
class StatelessHelper: ...
```

Then:

```python
@TenantSingleton
class AgentService: ...

@InfraSingleton
class NatsPublisher(AbstractEventPublisher): ...
```

---

## 5. Configuration module catalogue

Each subsystem ships exactly one `@Configuration` class; the qualifier-aware
provider methods live there. Convention: filename `di.py`, class name
`{Subsystem}Config`.

| Package | Config class | Provides |
|---|---|---|
| `llm_gateway/providers` | `LlmProvidersConfig` | `AbstractLLMProvider` (qualified) |
| `memory/vector` | `VectorStoreConfig` | `AbstractVectorStore` (PgVector default) |
| `memory/kv` | `KvStoreConfig` | `AbstractKvStore` |
| `mcp_client/transport` | `McpTransportConfig` | `AbstractMcpTransport` |
| `messaging` | `MessagingConfig` | `AbstractEventPublisher`, `AbstractEventSubscriber` |
| `observability` | `ObservabilityConfig` | `Tracer`, `Meter`, OTel processors |
| `persistence` | `PersistenceConfig` | `AsyncEngine`, `AsyncSession` factory, repos |
| `credentials` | `CredentialsConfig` | `VaultClient`, `BootstrapClient` |
| `budget` | `BudgetConfig` | `BudgetStore`, `Estimator`, `BudgetInterceptor` |
| `compiler` | `CompilerConfig` | `Compiler`, phase classes |
| `codegen` | `CodegenConfig` | `CodegenBackendRegistry`, qualified backends |
| `runner_core` | `RunnerCoreConfig` | `AgentLoader`, `Executor`, `Checkpointer` |

### Worked example — `LlmProvidersConfig`

```python
# packages/llm_gateway/src/llm_gateway/providers/di.py
from __future__ import annotations

from providify import Configuration, Inject, Provider, Singleton

from llm_gateway.protocol import AbstractLLMProvider
from llm_gateway.providers.openai import OpenAIProvider
from llm_gateway.providers.anthropic import AnthropicProvider
from llm_gateway.providers.bedrock import BedrockProvider
from llm_gateway.providers.langchain_adapter import LangChainProvider
from providify_extensions.qualifiers import OpenAI, Anthropic, Bedrock, LangChainAdapter

# Settings come from a frozen config dataclass populated from env / Vault
from llm_gateway.providers.settings import LlmSettings


@Configuration
class LlmProvidersConfig:
    """Provides AbstractLLMProvider instances qualified by vendor."""

    def __init__(self, settings: Inject[LlmSettings]) -> None:
        self._settings = settings

    @Provider(singleton=True, qualifier=OpenAI, priority=10)
    def openai_provider(self) -> AbstractLLMProvider:
        # Returns the abstract type — service code never sees OpenAIProvider.
        return OpenAIProvider(api_key=self._settings.openai_api_key,
                              base_url=self._settings.openai_base_url)

    @Provider(singleton=True, qualifier=Anthropic, priority=10)
    def anthropic_provider(self) -> AbstractLLMProvider:
        return AnthropicProvider(api_key=self._settings.anthropic_api_key)

    @Provider(singleton=True, qualifier=Bedrock, priority=10)
    def bedrock_provider(self) -> AbstractLLMProvider:
        return BedrockProvider(region=self._settings.aws_region)

    @Provider(singleton=True, qualifier=LangChainAdapter, priority=5)
    def langchain_provider(self) -> AbstractLLMProvider:
        return LangChainProvider()  # constructed lazily on first .acomplete()
```

---

## 6. Interceptor catalogue

`@Interceptor` + `@AroundInvoke` is the **only** mechanism we use for cross-cutting
concerns. They wrap public methods of singletons.

| Interceptor | Wraps | Purpose | Order |
|---|---|---|---|
| `TelemetryInterceptor` | `AbstractLLMProvider.acomplete/astream`, `AbstractMcpTransport.call`, `AgentExecutor.run` | OTel span with GenAI semconv attrs | 100 |
| `BudgetInterceptor` | `AbstractLLMProvider.acomplete/astream` | Pre-call estimate + post-call accounting | 90 |
| `AuditInterceptor` | `AgentService.*`, `CredentialService.*`, `DefinitionService.publish` | Append-only audit row | 80 |
| `TransactionInterceptor` | repository write methods | sqlalchemy `AsyncSession.begin()` boundary | 70 |
| `CircuitBreakerInterceptor` | external HTTP (`HttpCallExecutor`, `McpTransport`) | resilience | 60 |
| `RetryInterceptor` | external HTTP | retries with backoff | 50 |

### Example — `BudgetInterceptor`

```python
# packages/providify_extensions/src/providify_extensions/interceptors/budget.py
from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, AsyncIterator

from providify import AroundInvoke, Inject, Interceptor, InvocationContext, Live, Singleton

from builder_budget.estimator import TokenEstimator
from builder_budget.policies import AbstractBudgetPolicy
from builder_budget.store import AbstractBudgetStore
from core_types.tenant import TenantContext
from llm_gateway.errors import BudgetExceededError
from llm_gateway.messages import Message
from llm_gateway.streaming import StreamChunk

# DESIGN: hybrid pre-estimate + post-account
#   ✅ Cheap soft block before the LLM call (saves cost on overspend)
#   ✅ Post-call true-up using actual token usage (no drift)
#   ❌ Race window: N concurrent calls can each pre-pass and over-spend by ~N×est
#   Alternative considered: pre-call atomic decrement reserve — rejected because
#   it requires release-on-failure logic and complicates retry semantics.

@Interceptor
@Singleton
class BudgetInterceptor:
    """Wraps AbstractLLMProvider.acomplete / astream to enforce budgets."""

    def __init__(
        self,
        store: Inject[AbstractBudgetStore],
        estimator: Inject[TokenEstimator],
        policy: Inject[AbstractBudgetPolicy],
        tenant: Live[TenantContext],
    ) -> None:
        self._store = store
        self._estimator = estimator
        self._policy = policy
        self._tenant = tenant

    @AroundInvoke
    async def around(self, ctx: InvocationContext) -> Any:
        """
        Args:
            ctx: providify-supplied invocation context with method, args, and proceed().

        Edge cases:
            - acomplete() returns a single response   → post-account once
            - astream()  returns an async iterator     → wrap chunks, post-account on close
            - exception in proceed()                   → no post-account; pre-reservation N/A
        """
        tenant = await self._tenant.aget()
        method_name: str = ctx.method.__name__
        messages: list[Message] = ctx.kwargs.get("messages") or ctx.args[0]
        agent_id = ctx.kwargs.get("agent_id")          # set by caller
        model = ctx.kwargs.get("model")

        # 1) Pre-call estimate
        est = self._estimator.estimate_input(messages, model)
        decision = await self._policy.evaluate(
            workspace_id=tenant.workspace_id,
            agent_id=agent_id,
            estimated_input_tokens=est,
        )
        if decision.action == "block":
            raise BudgetExceededError(decision)

        # 2) Proceed
        result = await ctx.proceed()

        # 3) Post-account
        if method_name == "astream":
            return self._wrap_stream(result, tenant, agent_id, model)
        else:
            await self._store.add_usage(
                workspace_id=tenant.workspace_id,
                agent_id=agent_id,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                model=model,
            )
            return result

    async def _wrap_stream(
        self,
        stream: AsyncIterator[StreamChunk],
        tenant: TenantContext,
        agent_id: str,
        model: str,
    ) -> AsyncIterator[StreamChunk]:
        in_tokens = 0
        out_tokens = 0
        try:
            async for chunk in stream:
                if chunk.usage is not None:
                    in_tokens = chunk.usage.input_tokens
                    out_tokens = chunk.usage.output_tokens
                yield chunk
        finally:
            await self._store.add_usage(
                workspace_id=tenant.workspace_id,
                agent_id=agent_id,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                model=model,
            )
```

The interceptor binds to its target via providify's interceptor metadata
(`@Interceptor` + a binding marker on the target method or via a stereotype).
We use the **stereotype-based** binding for clarity:

```python
# packages/llm_gateway/src/llm_gateway/protocol.py
class AbstractLLMProvider(ABC):
    @BudgetTracked              # ← stereotype that the BudgetInterceptor matches
    @Telemetered
    @abstractmethod
    async def acomplete(self, messages: list[Message], **kwargs: Any) -> CompletionResult: ...

    @BudgetTracked
    @Telemetered
    @abstractmethod
    def astream(self, messages: list[Message], **kwargs: Any) -> AsyncIterator[StreamChunk]: ...
```

`BudgetTracked` and `Telemetered` are markers defined in `providify_extensions`
that let the interceptors discover their targets.

---

## 7. Decorators (interface delegation) — guardrails

`@Decorator` + `Delegate[T]` is used to wrap an interface implementation with
behaviour. Unlike `@Interceptor`, decorators **change the type semantics** —
e.g., they can reject calls, transform input/output, or short-circuit. We use
this for guardrails:

```python
# packages/providify_extensions/src/providify_extensions/decorators/guardrail.py
from __future__ import annotations

from providify import Decorator, Delegate, Inject

from llm_gateway.protocol import AbstractLLMProvider
from llm_gateway.messages import Message
from llm_gateway.errors import GuardrailViolation

@Decorator
class GuardrailLLMDecorator(AbstractLLMProvider):
    """
    DESIGN: pre/post guardrails as @Decorator
        ✅ Composable — multiple decorators stack via priority
        ✅ Type-safe — wraps an AbstractLLMProvider, callers see the same type
        ❌ Adds one stack frame per guardrail (negligible)
    """

    def __init__(
        self,
        delegate: Delegate[AbstractLLMProvider],
        pre_guards: InjectInstances[AbstractInputGuard],
        post_guards: InjectInstances[AbstractOutputGuard],
    ) -> None:
        self._delegate = delegate
        self._pre = pre_guards
        self._post = post_guards

    async def acomplete(self, messages: list[Message], **kwargs):
        for g in self._pre:
            await g.check(messages)         # raises GuardrailViolation
        result = await self._delegate.acomplete(messages, **kwargs)
        for g in self._post:
            result = await g.check_and_redact(result)
        return result
```

Guardrails are themselves bindings (`AbstractInputGuard`, `AbstractOutputGuard`)
so users can add custom ones via `@Component` + qualifier.

---

## 8. Event bus — providify `Event[T]` (in-process) vs NATS (cross-service)

Use providify's typed event bus **inside a single service** for fan-out of
in-process events (canvas-changed, definition-published, runner-loaded-agent).
Cross-service events go through NATS via `messaging.AbstractEventPublisher`.

### In-process events

```python
# packages/providify_extensions/src/providify_extensions/events/base.py
from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True)
class BuilderEvent:
    """Base for all in-process events. Subclass for typed payloads."""
    correlation_id: str
    timestamp: datetime


@dataclass(frozen=True)
class HitlPauseRequested(BuilderEvent):
    workspace_id: str
    agent_id: str
    checkpoint_id: str
    timeout_at: datetime


@dataclass(frozen=True)
class HitlDecisionReceived(BuilderEvent):
    checkpoint_id: str
    decision: str
    payload: dict


@dataclass(frozen=True)
class TelemetrySpanFinished(BuilderEvent):
    span_id: str
    name: str
    attributes: dict
```

Publish + observe:

```python
@Singleton
class HitlBridge:
    def __init__(self, hitl_paused: Event[HitlPauseRequested]) -> None:
        self._hitl_paused = hitl_paused

    async def pause(self, ctx: HitlPauseRequested) -> None:
        await self._hitl_paused.afire(ctx)


@Singleton
class HitlGatewayClient:
    @Observes(HitlPauseRequested)
    async def on_pause(self, evt: HitlPauseRequested) -> None:
        await self._http.post(f"/checkpoints/{evt.checkpoint_id}", json=evt)
```

### NATS topics (cross-service)

| Topic | Direction | Payload (proto/json) |
|---|---|---|
| `studio.events.workspace.created` | studio-api → all | `WorkspaceCreated` |
| `studio.events.agent.published` | studio-api → runner | `AgentPublished{ agent_version_id }` |
| `runner.telemetry.spans` | runner → telemetry | `OtlpExportTraceServiceRequest` (proto) |
| `runner.dataset.chat` | runner → telemetry | `ChatTurnCaptured` |
| `hitl.events.pause_requested` | runner → hitl-gateway | `HitlPauseRequested` |
| `hitl.events.decision_received` | hitl-gateway → runner | `HitlDecisionReceived` |
| `registry.heartbeat` | runner → registry | `RunnerHeartbeat` |
| `budget.events.threshold_crossed` | runner → studio-api | `BudgetThresholdEvent` |

Subjects are typed via:

```python
# packages/messaging/src/messaging/topics.py
from enum import StrEnum

class Topic(StrEnum):
    STUDIO_AGENT_PUBLISHED = "studio.events.agent.published"
    RUNNER_TELEMETRY_SPANS = "runner.telemetry.spans"
    HITL_PAUSE_REQUESTED   = "hitl.events.pause_requested"
    HITL_DECISION_RECEIVED = "hitl.events.decision_received"
    REGISTRY_HEARTBEAT     = "registry.heartbeat"
    BUDGET_THRESHOLD       = "budget.events.threshold_crossed"
```

---

## 9. `@Alternative` for tests

Tests register an `@Alternative` binding to swap a real implementation for a fake.

```python
# tests/conftest.py
from providify import Alternative, Singleton

from llm_gateway.protocol import AbstractLLMProvider
from providify_extensions.qualifiers import OpenAI

@Alternative
@Singleton(qualifier=OpenAI, priority=100)   # priority overrides production
class MockOpenAIProvider(AbstractLLMProvider):
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def acomplete(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        return CompletionResult(content="mocked", usage=Usage(input_tokens=1, output_tokens=1))
```

Activated only when `MockOpenAIProvider` is in scope (e.g., `container.scan("tests")`),
which is what the test fixture does.

---

## 10. Lifecycle hooks

| Hook | Used by | Purpose |
|---|---|---|
| `@PostConstruct` | `VaultClient`, `NatsPublisher`, `OtlpExporter` | open connections, register handlers |
| `@PreDestroy` | same | flush, drain, close |
| `@Disposes` | per-request resources | close DB sessions on request scope exit |

```python
@Singleton
class NatsPublisher(AbstractEventPublisher):
    def __init__(self, settings: Inject[NatsSettings]) -> None:
        self._settings = settings
        self._nc: NATS | None = None

    @PostConstruct
    async def connect(self) -> None:
        self._nc = await nats.connect(self._settings.url)

    @PreDestroy
    async def close(self) -> None:
        if self._nc is not None:
            await self._nc.drain()
```

---

## 11. Container scanning

Each service's `lifespan.py` calls:

```python
container.scan("studio_api", recursive=True)        # the service package
container.scan("packages.persistence.repositories", recursive=True)
```

This discovers `@Component`, `@Singleton`, `@Provider` decorated members.
Combined with explicit `container.install(*Config)`, all wiring is reachable.

---

## 12. Cheat sheet: which annotation when?

| Need | Use |
|---|---|
| Single binding, eager | `Inject[T]` |
| Single binding, lazy (break cycles) | `Lazy[T]` |
| Single binding, narrow scope into wider scope | `Live[T]` |
| Many bindings | `InjectInstances[T]` |
| Programmatic (qualifier chosen at runtime) | `Instance[T]` |
| Distinguish vendors of one interface | `Annotated[T, InjectMeta(qualifier=OpenAI)]` |
| Optional binding | `Annotated[T, InjectMeta(optional=True)]` |
| Override a binding in tests | `@Alternative` + higher priority |
| Cross-cutting concern | `@Interceptor` + `@AroundInvoke` |
| Wrap an interface (transform / reject) | `@Decorator` + `Delegate[T]` |
| Composed annotations | `@Stereotype(...)` |
| In-process pub/sub | `Event[T]` + `@Observes` |
| Resource teardown on scope exit | `@Disposes` |

---

## 13. Mistakes to avoid

- **Importing concrete types in service code.** Only `di.py` does that.
- **Strings as qualifiers.** Use `@Qualifier` types from `providify_extensions.qualifiers`.
- **`asyncio.Lock()` in `__init__`.** Use lazy creation (CODING_STANDARD §11).
- **Singletons with `Inject[TenantContext]`.** Always `Live[TenantContext]`.
- **Decorating with `@Interceptor` then never registering the binding.** Tests
  for cross-cutting interceptors must verify the wrapped method actually goes
  through the interceptor (assert via a counter or recorded `InvocationContext`).
- **Forgetting `await container.awarm_up()`** — startup will appear to succeed
  but a missing binding will only surface on the first request.
