# `providify_extensions` — Tech Design

> **Layer 2.** The single project-specific extension layer on top of
> providify. Every cross-cutting pattern (qualifiers, interceptors,
> events, stereotypes, ID factories) lives here — exactly once.

---

## 1. Purpose

- The **canonical qualifier taxonomy** (one place to add a new vendor).
- The **interceptor markers** (`@BudgetTracked`, `@Telemetered`, …)
  that target methods on Layer 3 abstractions.
- **In-process event base classes** and a typed event registry.
- **Stereotypes** (composed scope+priority annotations).
- The **ID factory** (`new_id()` for ULIDs).
- Tiny utility helpers used during DI bootstrap (`_maybe_default`,
  `_unwrap_classvar`).

This package is **pure** — no I/O, no async work in `__init__`. It
imports only `core_types`, `providify`, and stdlib.

---

## 2. File layout

```
packages/providify_extensions/
├── pyproject.toml
├── README.md
└── src/providify_extensions/
    ├── __init__.py
    ├── errors.py                    ← ProvidifyExtensionsError + subclasses
    ├── qualifiers.py                ← All @Qualifier types (one source of truth)
    ├── stereotypes.py               ← TenantSingleton, InfraSingleton, etc.
    ├── markers.py                   ← @BudgetTracked, @Telemetered, @Audited, …
    ├── id_factory.py                ← new_id() (ULIDs)
    ├── runtime_default.py           ← _maybe_default helper
    ├── classvar_unwrap.py           ← _unwrap_classvar helper
    ├── events/
    │   ├── __init__.py
    │   ├── base.py                  ← BuilderEvent base dataclass
    │   ├── studio.py                ← Workspace/Agent lifecycle events
    │   ├── llm.py                   ← LlmCallStarted/Completed
    │   ├── hitl.py                  ← Hitl events
    │   ├── budget.py                ← BudgetThresholdCrossed
    │   ├── guardrail.py             ← GuardrailViolation event
    │   └── authz.py                 ← AuthzCheckPerformed, AuthzPolicyChanged
    ├── di_helpers.py                ← Helpers for service-root @Configuration
    └── py.typed
```

---

## 3. Public API

```python
# packages/providify_extensions/src/providify_extensions/__init__.py
"""providify_extensions — Project-wide DI extensions."""

# Qualifiers — see qualifiers.py for full list
from providify_extensions.qualifiers import (
    OpenAI, Anthropic, Bedrock, Vertex, Ollama, VLlm, LiteLlm, LangChainAdapter,
    LocalFsStore, MinioStore, S3Store, GcsStore, AzureBlobStore,
    FileSecretStore, VaultSecretStore, AwsSecretsManager, GcpSecretManager,
    LocalKms, VaultTransitKms, AwsKmsBackend, GcpKmsBackend,
    OidcAuth, WorkOsAuth, ClerkAuth,            # M3: LocalAuth removed; OIDC-only
    PgVector, Qdrant,
    OpenAIEmbeddings, CohereEmbeddings, LocalEmbeddings,
    StudioEventsBus, TelemetryBus, HitlEventsBus, RegistryHeartbeatBus,
    DatasetCaptureBus, BudgetEventsBus, AuditEventsBus, AuthzPolicyChangedBus,
    LangGraphBackend, CrewAIBackend, AutoGenBackend, DSPyBackend,
    ParsePhase, ValidatePhase, TypeCheckPhase, ScopeCheckPhase,
    ResolveCredentialsPhase, EmitIrPhase,
    UsRegion, EuRegion,
    HitlEmailSink, HitlSlackSink, HitlWebhookSink,
)

# Stereotypes
from providify_extensions.stereotypes import (
    TenantSingleton, InfraSingleton, StatelessHelper,
    DomainRepository, ApplicationService,
)

# Interceptor markers (decorate target methods on Abstract* classes)
from providify_extensions.markers import (
    BudgetTracked, Telemetered, Audited, Transactional,
    CircuitProtected, Retryable,
)

# ID factory
from providify_extensions.id_factory import new_id, new_id_typed

# Errors
from providify_extensions.errors import (
    ProvidifyExtensionsError,
    InterceptorRegistrationError,
    EventDispatchError,
)

# Events — base + concrete catalog (see events/ submodules)
from providify_extensions.events.base import BuilderEvent
from providify_extensions.events.studio import (
    WorkspaceCreated, AgentPublished, AgentDeployed,
)
from providify_extensions.events.llm import LlmCallStarted, LlmCallCompleted
from providify_extensions.events.hitl import HitlPauseRequested, HitlDecisionReceived
from providify_extensions.events.budget import BudgetThresholdCrossed
from providify_extensions.events.guardrail import GuardrailViolationEvent
from providify_extensions.events.authz import (
    AuthzCheckPerformed, AuthzPolicyChanged,
)

# DI helpers (used in service-root @Configuration)
from providify_extensions.di_helpers import _maybe_default, _unwrap_classvar

__all__ = [
    # Qualifiers (alphabetized in the actual file)
    "OpenAI", "Anthropic", "Bedrock", "Vertex", "Ollama", "VLlm", "LiteLlm",
    "LangChainAdapter",
    "LocalFsStore", "MinioStore", "S3Store", "GcsStore", "AzureBlobStore",
    "FileSecretStore", "VaultSecretStore", "AwsSecretsManager", "GcpSecretManager",
    "LocalKms", "VaultTransitKms", "AwsKmsBackend", "GcpKmsBackend",
    "OidcAuth", "WorkOsAuth", "ClerkAuth",
    "PgVector", "Qdrant",
    "OpenAIEmbeddings", "CohereEmbeddings", "LocalEmbeddings",
    "StudioEventsBus", "TelemetryBus", "HitlEventsBus", "RegistryHeartbeatBus",
    "DatasetCaptureBus", "BudgetEventsBus", "AuditEventsBus", "AuthzPolicyChangedBus",
    "LangGraphBackend", "CrewAIBackend", "AutoGenBackend", "DSPyBackend",
    "ParsePhase", "ValidatePhase", "TypeCheckPhase", "ScopeCheckPhase",
    "ResolveCredentialsPhase", "EmitIrPhase",
    "UsRegion", "EuRegion",
    "HitlEmailSink", "HitlSlackSink", "HitlWebhookSink",
    # Stereotypes
    "TenantSingleton", "InfraSingleton", "StatelessHelper",
    "DomainRepository", "ApplicationService",
    # Markers
    "BudgetTracked", "Telemetered", "Audited", "Transactional",
    "CircuitProtected", "Retryable",
    # ID factory
    "new_id", "new_id_typed",
    # Errors
    "EventDispatchError", "InterceptorRegistrationError",
    "ProvidifyExtensionsError",
    # Events
    "AgentDeployed", "AgentPublished", "AuthzCheckPerformed", "AuthzPolicyChanged",
    "BudgetThresholdCrossed", "BuilderEvent", "GuardrailViolationEvent",
    "HitlDecisionReceived", "HitlPauseRequested", "LlmCallCompleted",
    "LlmCallStarted", "WorkspaceCreated",
]
```

---

## 4. Qualifiers — see `02-di-wiring-map.md` §2

Already enumerated in the DI wiring doc. The module is the single source
of truth; this tech-design doc points at it.

---

## 5. Stereotypes

```python
# packages/providify_extensions/src/providify_extensions/stereotypes.py
from __future__ import annotations
from providify import Stereotype
from providify.metadata import Scope


# Singletons that participate in tenant resolution; priority above defaults.
TenantSingleton = Stereotype(scope=Scope.SINGLETON, priority=10, inherited=True)


# Plumbing singletons (publishers, clients) — highest priority.
InfraSingleton = Stereotype(scope=Scope.SINGLETON, priority=5, inherited=True)


# Pure-logic stateless helpers.
StatelessHelper = Stereotype(scope=Scope.DEPENDENT, priority=0)


# Domain repository — singleton with @Transactional applied via marker.
DomainRepository = Stereotype(scope=Scope.SINGLETON, priority=1, inherited=True)


# Application service — singleton with @Audited applied via marker.
ApplicationService = Stereotype(scope=Scope.SINGLETON, priority=1, inherited=True)
```

`Stereotype` is a providify primitive that returns a class decorator.
Application sites:

```python
@TenantSingleton
class AgentService:
    ...
```

---

## 6. Markers

Markers are **method decorators** that flag a method as a target for
a corresponding interceptor. The interceptor consults the marker
metadata at registration time.

```python
# packages/providify_extensions/src/providify_extensions/markers.py
from __future__ import annotations
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar


_F = TypeVar("_F", bound=Callable[..., Any])

_MARKER_ATTR = "__builder_markers__"


def _make_marker(name: str) -> Callable[[_F], _F]:
    """Factory: returns a decorator that flags a method with `name`."""
    def decorator(fn: _F) -> _F:
        markers: set[str] = getattr(fn, _MARKER_ATTR, set()) | {name}
        setattr(fn, _MARKER_ATTR, markers)
        return fn
    decorator.__name__ = name
    decorator.__doc__ = f"Marker: this method is intercepted by {name}."
    return decorator


# Public marker decorators
BudgetTracked    = _make_marker("budget_tracked")
Telemetered      = _make_marker("telemetered")
Audited          = _make_marker("audited")
Transactional    = _make_marker("transactional")
CircuitProtected = _make_marker("circuit_protected")
Retryable        = _make_marker("retryable")


def has_marker(fn: Callable[..., Any], name: str) -> bool:
    """Used by interceptor registries to discover targets."""
    return name in getattr(fn, _MARKER_ATTR, set())
```

Application example:

```python
class AbstractLLMProvider(ABC):
    @BudgetTracked
    @Telemetered
    @abstractmethod
    async def acomplete(self, messages: list[Message], **kwargs: Any) -> CompletionResult: ...
```

The interceptors (in their own packages) at `@PostConstruct` time scan
the class hierarchy for methods carrying their marker and register
themselves as wrappers.

---

## 7. ID factory

```python
# packages/providify_extensions/src/providify_extensions/id_factory.py
from __future__ import annotations
from typing import TypeVar

import ulid


_NewType = TypeVar("_NewType", bound=str)


def new_id() -> str:
    """Return a new ULID (Crockford base32, 26 chars, monotonically sortable)."""
    return str(ulid.new())


def new_id_typed(t: type[_NewType]) -> _NewType:
    """Return a new ULID typed as the given NewType.

    Example::
        agent_id = new_id_typed(AgentId)
    """
    return t(new_id())
```

The `python-ulid` package is the only third-party dep of this package.
It's intentionally tiny.

---

## 8. Runtime default helper

```python
# packages/providify_extensions/src/providify_extensions/runtime_default.py
from __future__ import annotations
from typing import TypeVar

from providify.metadata import set_default_marker


_T = TypeVar("_T")


def _maybe_default(impl: _T, active: bool) -> _T:
    """
    Mark `impl`'s class as the @Default-resolved binding if `active` is True.

    Used inside a @Configuration's @Provider to pick one impl as the
    one resolved by unqualified `container.get(<Abstract>)`.

    Example (from object_storage.di)::

        @Provider(singleton=True, qualifier=LocalFsStore)
        def local_fs(self) -> AbstractObjectStore:
            impl = LocalFsObjectStore(...)
            return _maybe_default(impl, self._s.backend == BackendKind.LOCAL_FS)
    """
    if active:
        set_default_marker(type(impl))
    return impl
```

---

## 9. Events catalogue

The full list is in `02-di-wiring-map.md` §6. Each event class is a
frozen dataclass. The base:

```python
# packages/providify_extensions/src/providify_extensions/events/base.py
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True, slots=True, kw_only=True)
class BuilderEvent:
    """Base for all in-process events.

    Subclasses are typed payloads. providify's typed event bus
    (Event[T] + @Observes) dispatches to subscribers via class identity.

    Attributes:
        correlation_id: request id (set by middleware) or workflow id.
        ts: event time (UTC).
    """
    correlation_id: str
    ts: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
```

Example concrete event:

```python
# packages/providify_extensions/src/providify_extensions/events/llm.py
from __future__ import annotations
from dataclasses import dataclass

from core_types.ids import AgentVersionId, WorkspaceId
from providify_extensions.events.base import BuilderEvent


@dataclass(frozen=True, slots=True, kw_only=True)
class LlmCallStarted(BuilderEvent):
    workspace_id: WorkspaceId
    agent_version_id: AgentVersionId | None
    vendor: str
    model: str
    estimated_input_tokens: int


@dataclass(frozen=True, slots=True, kw_only=True)
class LlmCallCompleted(BuilderEvent):
    workspace_id: WorkspaceId
    agent_version_id: AgentVersionId | None
    vendor: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float
    finish_reason: str
```

### Firing and observing

Defined inside any class via providify's `Event[T]` and `@Observes`:

```python
@Singleton
class LlmObserver:
    @Observes(LlmCallCompleted)
    async def on_llm_completed(self, evt: LlmCallCompleted) -> None:
        ...
```

```python
@Singleton
class OpenAIProvider(AbstractLLMProvider):
    def __init__(self, completed: Annotated[LlmCallCompleted, EventMeta()]) -> None:
        self._completed = completed   # EventProxy[LlmCallCompleted]

    async def acomplete(self, messages, **kwargs):
        ...
        await self._completed.afire(LlmCallCompleted(...))
        return result
```

---

## 10. DI helpers for service roots

```python
# packages/providify_extensions/src/providify_extensions/di_helpers.py
from __future__ import annotations
from collections.abc import Iterable
from typing import TypeVar

from providify import Configuration


_T = TypeVar("_T", bound=Configuration)


def compose_configs(*configs: type[Configuration]) -> Iterable[type[Configuration]]:
    """
    Yield configurations in install order. Used by service root configs to
    document the install sequence in one place.

    Example::

        for cfg in compose_configs(SettingsConfig, ObservabilityConfig, ...):
            await container.ainstall(cfg)
    """
    yield from configs
```

---

## 11. Connection points

| Imported by | Uses |
|---|---|
| Every Layer 3+ package | `qualifiers`, `stereotypes`, `markers`, `events`, `id_factory` |
| Every `di.py` | `qualifiers`, `runtime_default._maybe_default` |
| Every `Abstract*` ABC | `markers` (decorate methods to flag interceptor targets) |
| `audit` | `events.*` (subscribes to all event classes) |
| `dataset` | `events.LlmCallCompleted` (subscribes for capture) |

This package imports from `core_types` only.

---

## 12. Tests

| Test file | Asserts |
|---|---|
| `test_qualifiers.py` | every `@Qualifier` type is a class; instances are non-equal across names |
| `test_markers.py` | `has_marker(fn, "budget_tracked")` returns True after `@BudgetTracked` |
| `test_id_factory.py` | `new_id()` returns 26-char Crockford base32; sortable monotonic |
| `test_events.py` | `BuilderEvent` is frozen + hashable; subclass identity preserved through providify dispatch |
| `test_runtime_default.py` | `_maybe_default(impl, True)` sets the @Default marker; False is no-op |

No integration tests (no I/O).

---

## 13. Adding new patterns to this package

| Want to add | Where |
|---|---|
| New vendor qualifier | `qualifiers.py` (group under right comment) |
| New interceptor marker | `markers.py` + define interceptor in its package |
| New cross-cutting event | `events/<topic>.py` + add to `02-di-wiring-map.md` §6 |
| New stereotype | `stereotypes.py` (rare; case-by-case) |

Every addition gets a one-line entry in this doc's §3 export list.
