# 00 — Conventions

> **Purpose:** Make every package look the same. An engineer who knows
> these rules can open any file in the repo and orient themselves in
> seconds.

This doc supersedes any conflicting guidance in lower-numbered files
(`architecture/CODING_STANDARD.md` is upstream — anything stricter here
*adds* to it but never contradicts).

---

## 1. Package skeleton

Every package under `packages/<name>/` follows this exact layout:

```
packages/<name>/
├── pyproject.toml
├── README.md
├── src/<name>/
│   ├── __init__.py             ← re-exports the package's public API
│   ├── abc.py                  ← Abstract base classes / Protocols (only abstractions)
│   ├── errors.py               ← Exception hierarchy rooted at <name> error class
│   ├── types.py                ← Frozen dataclasses, value objects, type aliases
│   ├── di.py                   ← @Configuration modules — only place wiring lives
│   ├── settings.py             ← BaseSettings subclass (frozen) for config
│   ├── impl/                   ← Concrete implementations (one file per impl)
│   │   ├── __init__.py
│   │   └── <impl_name>.py
│   ├── <feature_a>.py          ← Feature modules (pure logic; depend only on abc + types)
│   ├── <feature_b>.py
│   └── py.typed
└── tests/
    ├── conftest.py
    ├── unit/
    │   └── test_<feature>.py
    ├── integration/            ← @pytest.mark.integration; testcontainers
    │   └── test_<feature>.py
    └── contract/               ← Provider conformance suites (Q48)
        └── test_<protocol>_contract.py
```

### Why this exact shape

- `abc.py` is read **before** any concrete code. Reviewers can audit the
  contract surface in one file.
- `errors.py` is the only allowed exception source. A grep for
  `class .*Error` confirms zero stray exceptions.
- `types.py` is import-cycle-safe (frozen dataclasses with stdlib types).
  Anything that needs `errors` or `abc` lives elsewhere.
- `di.py` is the **only** place that imports from `impl/`. Service code
  imports from `abc.py` and `types.py`; everywhere else is forbidden.
- `impl/` is a directory because adding a new vendor implementation =
  one new file, never editing an existing one.
- `contract/` is for the conformance suite that every implementation
  must pass (Q48 [DECIDED]).

### Counter-example — what NOT to do

```
packages/<name>/src/<name>/
├── helpers.py     ← ❌ catch-all dump
├── utils.py       ← ❌ same
└── lib.py         ← ❌ even worse
```

Files named `helpers.py`, `utils.py`, `lib.py`, `common.py` are banned.
Every file gets a noun-named purpose.

---

## 2. Naming

| Element | Convention | Example | Notes |
|---|---|---|---|
| Module | `lower_snake_case` | `circuit_breaker.py` | Always |
| Package | `lower_snake_case` | `llm_gateway/` | Always |
| Class | `UpperCamelCase` | `CircuitBreaker` | |
| Abstract base class | `Abstract` prefix | `AbstractLLMProvider` | We use `Abstract` not `I` (CODING_STANDARD §2) |
| Protocol | Descriptive noun, no prefix | `JsonSerializable` | If runtime-checkable, mark `@runtime_checkable` |
| Exception | `UpperCamelCase` ending in `Error` | `BudgetExceededError` | Subclass of package's root error |
| Function / method | `lower_snake_case` | `compute_delay()` | |
| Async function | same; **never** `async_*` prefix | `async def fetch()` | Linter enforces no `async_*` names |
| Private | `_leading_underscore` | `_failure_count` | |
| Module-level constant | `UPPER_SNAKE_CASE` | `DEFAULT_TIMEOUT_SECONDS` | `Final[T]` if must not rebind |
| TypeVar | Short `_UpperCamelCase` or single letter | `_T`, `_R` | Module-level; prefixed `_` |
| Enum class | `UpperCamelCase` | `CircuitState` | StrEnum if values are strings |
| Enum member | `UPPER_SNAKE_CASE` | `CircuitState.HALF_OPEN` | |
| Qualifier class | `UpperCamelCase`, no prefix | `OpenAI`, `LocalFsStore` | Bare nouns, defined in `providify_extensions.qualifiers` |
| `@Configuration` class | `<Subsystem>Config` | `LlmProvidersConfig` | One per subsystem |

### File naming for implementations

Concrete impls in `impl/` follow `<vendor>.py` or `<technology>.py`:
- `impl/openai.py`, `impl/anthropic.py`, `impl/ollama.py`
- `impl/local_fs.py`, `impl/minio.py`, `impl/s3.py`
- `impl/postgres.py`, `impl/redis.py`

Never `impl/openai_provider.py` (the `_provider` suffix is implied by
the package name `llm_gateway`).

---

## 3. Public API contract

Every package's `__init__.py` defines `__all__` with **only** the
exports a downstream package may use:

```python
# packages/llm_gateway/src/llm_gateway/__init__.py
"""
llm_gateway — Abstraction layer for LLM providers.

Public API:
    Abstract types : AbstractLLMProvider
    Value objects  : Message, CompletionResult, StreamChunk, Usage
    Errors         : LlmGatewayError, BudgetExceededError, GuardrailViolation
    Settings       : LlmSettings

Concrete implementations are NOT exported. Use DI to obtain instances.
"""

from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.errors import (
    LlmGatewayError,
    BudgetExceededError,
    GuardrailViolation,
)
from llm_gateway.types import (
    CompletionResult,
    Message,
    StreamChunk,
    Usage,
)
from llm_gateway.settings import LlmSettings

__all__ = [
    "AbstractLLMProvider",
    "BudgetExceededError",
    "CompletionResult",
    "GuardrailViolation",
    "LlmGatewayError",
    "LlmSettings",
    "Message",
    "StreamChunk",
    "Usage",
]
```

Things that are **never** exported from `__init__.py`:
- Concrete implementations from `impl/` (downstream code never imports
  them; they're DI-bound).
- `@Configuration` classes (downstream code installs them via the
  service's root `RunnerConfig` — by reference, not by name).
- Internal helper functions or classes (those start with `_`).

---

## 4. Imports

Order (enforced by `ruff`/`isort`):

```python
"""<one-line module docstring>"""
from __future__ import annotations            # ALWAYS first import

# 1. stdlib
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Final

# 2. third-party
import httpx
from pydantic import BaseModel
from providify import Inject, PostConstruct, Singleton

# 3. local — top-level packages first, sub-modules after
from core_types.ir import IRAgentDefinition
from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.errors import LlmGatewayError

# 4. relative imports — only inside the same package, only for siblings
from .types import CompletionResult

if TYPE_CHECKING:
    # Only for forward-declared types that would cycle at runtime
    from credentials.abc import AbstractSecretStore
```

### Forbidden import patterns

| Pattern | Why |
|---|---|
| `from x import *` | Defeats static analysis |
| Importing `impl/<vendor>.py` from outside the package | Couples to a vendor; use the abstract class via DI |
| Importing service code from a package | Wrong direction; services consume packages, not the reverse |
| Cross-feature imports inside `impl/` | One impl never imports another; coordination goes through `abc.py` |

---

## 5. Type annotations

Universal rules from `CODING_STANDARD.md` §3 still apply. Additions
specific to this codebase:

### `from __future__ import annotations` is mandatory

Every `.py` file. No exceptions. PEP 604 unions (`X | Y`), forward
references, and the `TYPE_CHECKING` block all depend on this.

### Use `collections.abc`, never `typing` for collection types

```python
# ✅
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence

# ❌
from typing import Callable, List, Dict
```

### Pipe-union syntax is the default

```python
# ✅
def get(key: str) -> str | None: ...

# ❌
from typing import Optional, Union
def get(key: str) -> Optional[str]: ...
```

### Generic subclassing is preferred over `TypeVar`-in-signature

```python
# ✅ — Generic subclass
class AsyncRepository(Generic[_T]):
    async def get(self, id: str) -> _T | None: ...

# Acceptable — TypeVar in signature for free functions
def first(items: Sequence[_T]) -> _T | None: ...
```

### `Final` for module-level constants

```python
DEFAULT_TIMEOUT_SECONDS: Final[float] = 30.0
SERVICE_NAME: Final[str] = "studio-api"
```

### `TYPE_CHECKING` only for breaking import cycles

Don't put non-cycling imports under `TYPE_CHECKING` "to be safe." It
hides real dependencies and produces deceptive grep results.

---

## 6. Frozen dataclasses for value objects

Every value object, configuration object, IR node, and span attribute
struct is a frozen dataclass:

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Message:
    role: str
    content: str
    name: str | None = None
    tool_call_id: str | None = None
```

`slots=True` for size and attribute-typo safety. `kw_only=True` for
forward compatibility (adding a field never breaks call sites).

Mutable dataclasses require an explicit `# noqa` block with a
`DESIGN:` justification. Default answer: don't.

---

## 7. ABC vs Protocol

Use **ABC** when:
- The contract requires explicit inheritance (so `isinstance()` works
  reliably).
- There's shared base behavior we want subclasses to inherit.
- We want to forbid accidental "duck-typed" implementations.

Use **Protocol** when:
- The contract is structural and we want to type-check duck-typed
  implementations from third-party code.
- The interface is small and intent is "anything that quacks."

The platform leans heavily on ABC — `AbstractLLMProvider`,
`AbstractObjectStore`, `AbstractAuthorizer`, `AbstractSecretStore`,
`AbstractKmsSigner`, `AbstractEventPublisher` are all ABCs because we
want explicit registration via providify and reliable `isinstance()`
checks in `@Decorator`-wrapped code.

`runtime_checkable` Protocols are used for very small, focused
interfaces (`AsyncCache`, `JsonSerializable`).

---

## 8. Docstrings

Google-style throughout. Every public class, method, and function gets
one. Every module gets a module docstring.

### Module docstring template

```python
"""
<package>.<feature>
===================
One-line summary.

Longer description: design rationale, usage constraints, references to
upstream specs (with URL + spec date if applicable).

Usage::

    from <package> import <PublicClass>
    instance = container.get(<PublicClass>)
    result = await instance.method(...)

DESIGN: <short title>
    ✅ Benefit 1
    ✅ Benefit 2
    ❌ Drawback / trade-off
    Alternative considered: <X> — rejected because <reason>

Thread safety:  ✅ / ⚠️ / ❌ — one-line statement
Async safety:   ✅ / ⚠️ / ❌ — one-line statement
"""
```

### Class docstring template

```python
class CircuitBreaker:
    """
    One-line summary.

    Longer explanation of invariants and lifecycle.

    Attributes:
        state: ``CircuitState`` — managed internally.
        config: Immutable ``CircuitBreakerConfig`` from construction.

    Example::

        breaker = CircuitBreaker(CircuitBreakerConfig(failure_threshold=3))
        result = await breaker.call_async(fetch_user, user_id)

    Thread safety:  ⚠️  Single event loop only.
    Async safety:   ✅  asyncio.Lock guards transitions.
    """
```

### When `Example::` is required

- Class is in the public API and used by code outside the package.
- API has multiple calling conventions.
- Construction has non-obvious lifecycle constraints (must be a shared
  instance, must call `start()` first, etc.).

---

## 9. Errors

See `04-error-model.md` for the full hierarchy. The rule:

```
BuilderError (root)
└── <PackageName>Error (one per package)
    └── Specific concrete errors
```

Every package's `errors.py` defines exactly one `<PackageName>Error`
class extending `BuilderError`, plus the specific subclasses. Code
inside the package raises only its own subclasses. Code outside the
package catches either a specific subclass or the package's root
error — never `BuilderError` directly (that's reserved for top-level
boundary handlers).

Example:

```python
# packages/llm_gateway/src/llm_gateway/errors.py
from __future__ import annotations
from core_types.errors import BuilderError


class LlmGatewayError(BuilderError):
    """Base class for all llm_gateway errors."""


class ProviderNotConfiguredError(LlmGatewayError):
    """Raised when a vendor is referenced but no Provider is registered."""

    def __init__(self, vendor: str) -> None:
        super().__init__(f"LLM provider '{vendor}' is not configured.")
        self.vendor = vendor


class BudgetExceededError(LlmGatewayError):
    """Raised by BudgetInterceptor when the workspace/agent budget is hit."""

    def __init__(self, workspace_id: str, limit_usd: float, spent_usd: float) -> None:
        super().__init__(
            f"Workspace {workspace_id} exceeded budget: "
            f"${spent_usd:.4f} / ${limit_usd:.4f}"
        )
        self.workspace_id = workspace_id
        self.limit_usd = limit_usd
        self.spent_usd = spent_usd
```

Never raise bare `Exception`, `RuntimeError`, or `ValueError` for domain
errors. `ValueError` only inside `__post_init__` for invariant
violations on frozen dataclasses (CODING_STANDARD §5).

---

## 10. Testing

`CODING_STANDARD.md` §12-13 still apply. Specific to this codebase:

### Test class one per unit

```python
class TestCircuitBreaker:
    async def test_opens_after_threshold_failures(self) -> None: ...
    async def test_rejects_calls_when_open(self) -> None: ...
```

### `asyncio_mode = "auto"`

Every `pyproject.toml` has it. **Never** `@pytest.mark.asyncio`.

### Fixtures live in `tests/conftest.py` (per package)

Cross-package fixtures live in `packages/testing/src/testing/fixtures/`
and are imported via `pytest_plugins`.

### In-memory fakes

Every external-system Protocol gets an in-memory fake in
`packages/testing/src/testing/fakes/<feature>.py`. Tests bind these via
providify `@Alternative` (CODING_STANDARD §12).

### Integration tests

- Marker `@pytest.mark.integration` mandatory.
- Use `testcontainers` (Postgres, Redis, NATS, MinIO, Vault, Mailpit).
- Module-scoped container fixtures to amortize startup.
- Conformance suites in `contract/` parametrize over every implementation.

---

## 11. Logging

```python
import logging

_logger = logging.getLogger(__name__)
```

Every module that logs gets exactly one module-level logger. Never
`print()` (linter forbids). Use structured logging:

```python
_logger.info(
    "agent loaded",
    extra={"agent_version_id": v_id, "elapsed_ms": elapsed_ms},
)
```

The `extra=` dict goes into the OTel log record as attributes.
**Never** `f-string` interpolate values into the log message — use
`extra=` so we get structured queryability:

```python
# ✅
_logger.info("agent loaded", extra={"agent_id": agent.id})

# ❌
_logger.info(f"agent {agent.id} loaded")
```

---

## 12. Settings

Every package that reads configuration has a frozen
`pydantic_settings.BaseSettings` subclass in `settings.py`:

```python
# packages/llm_gateway/src/llm_gateway/settings.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class LlmSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUILDER_LLM__",
        env_nested_delimiter="__",
        frozen=True,
    )
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    default_model: str = "gpt-4o"
    request_timeout_s: float = 60.0
```

The `@Configuration` module declares the settings as `@Singleton` and
injects them into providers:

```python
# packages/llm_gateway/src/llm_gateway/di.py
@Configuration
class LlmSettingsConfig:
    @Provider(singleton=True)
    def settings(self) -> LlmSettings:
        return load_settings(LlmSettings, profile=PROFILE.name)
```

---

## 13. Async patterns

See `05-async-and-lifecycle.md` for the full guide. The rules in brief:

- `async def` for every method that touches I/O.
- Lock creation inside methods, not `__init__` (no event loop yet).
- `asyncio.create_task()` results stored in `set[asyncio.Task]` to
  prevent GC.
- Always `await` a coroutine; unawaited coroutines are silent bugs.

---

## 14. Forbidden patterns (linter rules)

The `ruff.toml` enforces these as hard errors:

- `print(...)` calls
- `import *`
- `from typing import List | Dict | Optional | Union` (use stdlib equivalents)
- `# type: ignore` without an accompanying `# noqa: <code>` justifying
- Functions over 60 lines
- Modules over 800 lines (unless justified by a comment)
- File names `helpers.py`, `utils.py`, `lib.py`, `common.py`
- `class Mixin*` without docstring explaining MRO order
- `eval`, `exec` (except in tests with explicit `# noqa: S307`)
- Mutable default arguments
- `assert` for runtime checks (assertion is for tests / debug builds
  only; runtime checks raise typed errors)

---

## 15. The "Where does this go?" decision tree

```
Is it an abstract type / Protocol / interface?     → packages/<x>/abc.py
Is it a custom exception?                          → packages/<x>/errors.py
Is it a frozen dataclass / value object?           → packages/<x>/types.py
Is it a settings struct?                           → packages/<x>/settings.py
Is it a concrete implementation of an Abstract?    → packages/<x>/impl/<vendor>.py
Is it DI wiring (@Configuration, @Provider)?       → packages/<x>/di.py
Is it pure logic (a service, a calculator, etc.)?  → packages/<x>/<noun>.py
Is it shared across multiple packages?             → packages/core_types/ or packages/providify_extensions/
Is it a test fixture used in multiple packages?    → packages/testing/src/testing/fixtures/
Is it a fake of an Abstract?                       → packages/testing/src/testing/fakes/
```

If your file doesn't match any row above, your file is in the wrong
package.

---

## 16. The PR checklist (encoded as `.github/pull_request_template.md`)

```
- [ ] All public symbols have docstrings (Google style).
- [ ] Every new file has `from __future__ import annotations` first.
- [ ] No `print()`, no `import *`, no mutable defaults.
- [ ] Errors raised are package-rooted; nothing bare.
- [ ] Type-check clean (`mypy --strict packages/<changed>`).
- [ ] Unit tests added/updated for changed logic.
- [ ] Integration tests added if behavior crosses a service boundary.
- [ ] Conformance suite passes if a new impl was added.
- [ ] Docstring `DESIGN:` block added for any non-obvious choice.
- [ ] If a public Protocol changed: `tech-design/packages/<x>.md` updated in the same commit.
- [ ] If DI wiring changed: `tech-design/02-di-wiring-map.md` updated.
- [ ] If a new error type added: `tech-design/04-error-model.md` updated.
- [ ] No `[BLOCKED ON Q: ...]` tags introduced (all blockers resolved in 15-open-questions.md).
```
