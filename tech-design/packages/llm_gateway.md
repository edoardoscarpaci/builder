# `llm_gateway` — Tech Design

> **Layer 4.** Single Protocol for all LLM providers. Every LLM call
> in the platform goes through `AbstractLLMProvider.acomplete()` /
> `astream()`. This is the binding point for the budget interceptor,
> the telemetry interceptor, the dataset capture decorator, and the
> guardrail decorator.

---

## 1. Purpose

- One Protocol that every vendor implements (`OpenAI`, `Anthropic`,
  `Bedrock`, `Vertex`, `Ollama`, `vLLM`, `LiteLLM`, plus a
  `LangChainProvider` adapter that wraps any `BaseChatModel`).
- A `LlmRouter` that picks a provider at call time based on
  `model:vendor:variant` strings.
- The marker decorators (`@BudgetTracked`, `@Telemetered`) on the
  Protocol methods to bind interceptors automatically.
- Stream chunks normalized across vendors so guardrails / dataset
  capture / token estimators don't need vendor-specific code.

Per Q3 [DECIDED]: own Protocol + LangChain adapter (option c).

---

## 2. File layout

```
packages/llm_gateway/
├── pyproject.toml
├── README.md
└── src/llm_gateway/
    ├── __init__.py
    ├── abc.py                          ← AbstractLLMProvider
    ├── errors.py                       ← LlmGatewayError + subclasses
    ├── types.py                        ← Message, CompletionResult, StreamChunk, Usage, ToolCall, …
    ├── settings.py                     ← LlmSettings
    ├── di.py                           ← LlmSettingsConfig + LlmProvidersConfig
    ├── router.py                       ← LlmRouter
    ├── tokens.py                       ← TokenEstimator (tiktoken-based)
    ├── pricing.py                      ← static price table loader
    ├── impl/
    │   ├── __init__.py
    │   ├── openai.py                   ← OpenAIProvider (uses openai SDK async)
    │   ├── anthropic.py                ← AnthropicProvider (anthropic SDK)
    │   ├── bedrock.py                  ← BedrockProvider (aioboto3)
    │   ├── vertex.py                   ← VertexProvider (google-cloud-aiplatform)
    │   ├── ollama.py                   ← OllamaProvider (httpx, /api/chat)
    │   ├── vllm.py                     ← VLlmProvider (httpx, OpenAI-compat /v1)
    │   ├── litellm.py                  ← LiteLLMProvider (httpx, OpenAI-compat /v1)
    │   └── langchain_adapter.py        ← LangChainProvider (BaseChatModel)
    └── py.typed
└── tests/
    ├── unit/
    │   ├── test_token_estimator.py
    │   ├── test_pricing.py
    │   └── test_router.py
    ├── integration/
    │   ├── test_openai_smoke.py
    │   ├── test_anthropic_smoke.py
    │   └── test_ollama_local.py
    └── contract/
        └── test_llm_provider_contract.py
```

---

## 3. Public API

```python
# packages/llm_gateway/src/llm_gateway/__init__.py
"""llm_gateway — Vendor-agnostic LLM Protocol."""

from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.errors import (
    BudgetExceededError,           # re-exported from budget for convenience
    GuardrailViolation,            # re-exported from guardrails
    LlmGatewayError,
    ModelNotSupportedError,
    ProviderNotConfiguredError,
    StreamInterruptedError,
    VendorApiError,
)
from llm_gateway.pricing import PriceTable, ModelPrice
from llm_gateway.router import LlmRouter
from llm_gateway.settings import LlmSettings
from llm_gateway.tokens import TokenEstimator
from llm_gateway.types import (
    CompletionResult, FinishReason, Message, MessageRole, StreamChunk,
    ToolCall, ToolCallFunction, Usage,
)

__all__ = [
    "AbstractLLMProvider",
    "BudgetExceededError",
    "CompletionResult",
    "FinishReason",
    "GuardrailViolation",
    "LlmGatewayError",
    "LlmRouter",
    "LlmSettings",
    "Message",
    "MessageRole",
    "ModelNotSupportedError",
    "ModelPrice",
    "PriceTable",
    "ProviderNotConfiguredError",
    "StreamChunk",
    "StreamInterruptedError",
    "TokenEstimator",
    "ToolCall",
    "ToolCallFunction",
    "Usage",
    "VendorApiError",
]
```

---

## 4. Value objects

```python
# packages/llm_gateway/src/llm_gateway/types.py
from __future__ import annotations
from dataclasses import dataclass, field
from enum import StrEnum


class MessageRole(StrEnum):
    SYSTEM    = "system"
    USER      = "user"
    ASSISTANT = "assistant"
    TOOL      = "tool"


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolCallFunction:
    name: str
    arguments: str          # JSON-encoded


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolCall:
    id: str
    type: str                # "function" — open enum to track future kinds
    function: ToolCallFunction


@dataclass(frozen=True, slots=True, kw_only=True)
class Message:
    role: MessageRole
    content: str | None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int = 0       # OpenAI prompt caching


class FinishReason(StrEnum):
    STOP           = "stop"
    LENGTH         = "length"
    TOOL_CALLS     = "tool_calls"
    CONTENT_FILTER = "content_filter"
    ERROR          = "error"
    CANCELLED      = "cancelled"


@dataclass(frozen=True, slots=True, kw_only=True)
class CompletionResult:
    content: str | None
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)
    usage: Usage
    response_id: str
    finish_reasons: tuple[FinishReason, ...]
    model: str                          # what the vendor actually used


@dataclass(frozen=True, slots=True, kw_only=True)
class StreamChunk:
    """One delta in a streaming response.

    The final chunk carries a non-None `usage` and `finish_reason`.
    """
    delta: str | None                   # text delta (incremental)
    tool_call_delta: ToolCall | None = None  # one chunk per complete tool call (Q29)
    usage: Usage | None = None
    finish_reason: FinishReason | None = None
```

---

## 5. The Protocol (the binding point for interceptors)

```python
# packages/llm_gateway/src/llm_gateway/abc.py
from __future__ import annotations
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from typing import Any

from llm_gateway.types import CompletionResult, Message, StreamChunk, ToolCall
from providify_extensions.markers import BudgetTracked, Telemetered


class AbstractLLMProvider(ABC):
    """Abstract LLM provider.

    Every vendor implements this. The two methods (`acomplete` and
    `astream`) carry the @BudgetTracked and @Telemetered markers — the
    BudgetInterceptor and TelemetryInterceptor discover their targets
    via these markers at @PostConstruct time.

    Thread safety:  ✅
    Async safety:   ✅
    """

    # Vendor identity for logging / pricing lookups
    @property
    @abstractmethod
    def vendor(self) -> str:
        """e.g. 'openai', 'anthropic', 'bedrock', 'ollama'."""

    @BudgetTracked
    @Telemetered
    @abstractmethod
    async def acomplete(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: str | None = None,
        # context for interceptors:
        agent_version_id: str | None = None,
        node_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> CompletionResult:
        """Single-shot completion."""

    @BudgetTracked
    @Telemetered
    @abstractmethod
    def astream(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: str | None = None,
        agent_version_id: str | None = None,
        node_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """Streaming completion. Caller must close the iterator (use aclosing)."""

    @abstractmethod
    async def supported_models(self) -> tuple[str, ...]:
        """Models this provider supports (used by ModelNotSupportedError check)."""
```

`@BudgetTracked` and `@Telemetered` are method-level markers from
`providify_extensions.markers`. Note: because `AbstractLLMProvider` is an
ABC with `@abstractmethod`, subclasses inherit the marker via the
`__builder_markers__` attribute that the marker decorator sets on the
function object.

---

## 6. The router

```python
# packages/llm_gateway/src/llm_gateway/router.py
from __future__ import annotations
import re
from collections.abc import Sequence

from providify import Instance, Singleton

from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.errors import ModelNotSupportedError, ProviderNotConfiguredError
from llm_gateway.types import CompletionResult, Message
from providify_extensions.qualifiers import (
    Anthropic, Bedrock, LangChainAdapter, LiteLlm, Ollama, OpenAI, VLlm, Vertex,
)


# vendor:model — allow forms:
#   "openai:gpt-4o"
#   "anthropic:claude-opus-4-7"
#   "ollama:qwen2.5:0.5b"
#   "gpt-4o"  (defaults to openai)
_MODEL_RE = re.compile(r"^(?P<vendor>[a-z][a-z_]*):(?P<model>[^\s]+)$")
_DEFAULT_VENDOR_BY_PREFIX = {
    "gpt-": "openai",
    "claude-": "anthropic",
    "qwen": "ollama",
    "llama": "ollama",
    "gemini-": "vertex",
}
_VENDOR_QUALIFIERS = {
    "openai": OpenAI,
    "anthropic": Anthropic,
    "bedrock": Bedrock,
    "vertex": Vertex,
    "ollama": Ollama,
    "vllm": VLlm,
    "litellm": LiteLlm,
    "langchain": LangChainAdapter,
}


@Singleton
class LlmRouter:
    """Resolve a vendor at call time and forward the call.

    Uses providify's Instance[T] so the qualifier is chosen at call
    time, not at injection time (Q3 — own Protocol + multiple impls).
    """

    def __init__(self, providers: Instance[AbstractLLMProvider]) -> None:
        self._providers = providers

    async def acomplete(
        self, messages: Sequence[Message], *, model: str, **kwargs,
    ) -> CompletionResult:
        provider = await self._resolve(model)
        return await provider.acomplete(messages, model=self._strip_vendor(model), **kwargs)

    async def astream(
        self, messages: Sequence[Message], *, model: str, **kwargs,
    ):
        provider = await self._resolve(model)
        async for chunk in provider.astream(messages, model=self._strip_vendor(model), **kwargs):
            yield chunk

    async def _resolve(self, model: str) -> AbstractLLMProvider:
        vendor = self._vendor_for(model)
        qualifier = _VENDOR_QUALIFIERS.get(vendor)
        if qualifier is None:
            raise ProviderNotConfiguredError(vendor)
        if not self._providers.resolvable(qualifier=qualifier):
            raise ProviderNotConfiguredError(vendor)
        return await self._providers.aget(qualifier=qualifier)

    @staticmethod
    def _vendor_for(model: str) -> str:
        m = _MODEL_RE.match(model)
        if m:
            return m.group("vendor")
        for prefix, vendor in _DEFAULT_VENDOR_BY_PREFIX.items():
            if model.startswith(prefix):
                return vendor
        # Fall back to openai (most common); ProviderNotConfigured if it isn't
        return "openai"

    @staticmethod
    def _strip_vendor(model: str) -> str:
        m = _MODEL_RE.match(model)
        return m.group("model") if m else model
```

---

## 7. Implementation skeleton — `OpenAIProvider`

```python
# packages/llm_gateway/src/llm_gateway/impl/openai.py
from __future__ import annotations
import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any

import openai

from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.errors import StreamInterruptedError, VendorApiError
from llm_gateway.types import (
    CompletionResult, FinishReason, Message, MessageRole, StreamChunk,
    ToolCall, ToolCallFunction, Usage,
)


_logger = logging.getLogger(__name__)


class OpenAIProvider(AbstractLLMProvider):
    """OpenAI-compatible provider.

    Reused by VLlm, LiteLLM via the `base_url` knob. Differentiated
    from those impls only by which qualifier resolves it; the actual
    code path is identical for OpenAI-compat endpoints.

    Thread safety:  ✅  AsyncOpenAI client is event-loop-scoped.
    Async safety:   ✅
    """

    @property
    def vendor(self) -> str:
        return "openai"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        self._client = openai.AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=timeout_s,
        )

    async def acomplete(
        self,
        messages: Sequence[Message],
        *, model: str, temperature: float = 0.2, max_tokens: int | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: str | None = None,
        agent_version_id: str | None = None,
        node_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> CompletionResult:
        try:
            resp = await self._client.chat.completions.create(
                model=model,
                messages=[self._to_vendor_message(m) for m in messages],
                temperature=temperature,
                max_tokens=max_tokens,
                tools=list(tools) if tools else openai.NotGiven(),
                tool_choice=tool_choice if tool_choice else openai.NotGiven(),
                response_format=({"type": response_format}
                                  if response_format else openai.NotGiven()),
                stream=False,
            )
        except openai.APIError as e:
            raise VendorApiError("openai", e.status_code or 0, str(e)) from e
        return self._to_completion_result(resp)

    async def astream(
        self,
        messages: Sequence[Message],
        *, model: str, temperature: float = 0.2, max_tokens: int | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: str | None = None,
        agent_version_id: str | None = None,
        node_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        stream = await self._client.chat.completions.create(
            model=model, stream=True, stream_options={"include_usage": True},
            messages=[self._to_vendor_message(m) for m in messages],
            temperature=temperature, max_tokens=max_tokens,
            tools=list(tools) if tools else openai.NotGiven(),
            tool_choice=tool_choice if tool_choice else openai.NotGiven(),
            response_format=({"type": response_format}
                              if response_format else openai.NotGiven()),
        )
        try:
            async for chunk in stream:
                yield self._to_stream_chunk(chunk)
        except asyncio.CancelledError:
            await stream.close()
            raise
        except openai.APIError as e:
            raise StreamInterruptedError(str(e)) from e

    async def supported_models(self) -> tuple[str, ...]:
        # Vendor returns all models; we cache the list with a 1h TTL.
        ...

    # ── Mappers ──────────────────────────────────────────────────────
    @staticmethod
    def _to_vendor_message(m: Message) -> dict[str, Any]: ...
    @staticmethod
    def _to_completion_result(resp) -> CompletionResult: ...
    @staticmethod
    def _to_stream_chunk(chunk) -> StreamChunk:
        """Map OpenAI chunk → StreamChunk.

        Per Q29 [DECIDED]: emit one chunk per complete tool_call event
        (collapsed from token-level deltas).
        """
        ...
```

The mappers are straightforward dict-to-dataclass conversions — they're
the most-tested bits because every vendor's quirks live there.

---

## 8. The `LangChainProvider` adapter

```python
# packages/llm_gateway/src/llm_gateway/impl/langchain_adapter.py
from __future__ import annotations
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage

from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.types import (
    CompletionResult, Message, MessageRole, StreamChunk, Usage,
)


class LangChainProvider(AbstractLLMProvider):
    """Wrap any LangChain BaseChatModel.

    DESIGN: bridge to LangChain's ecosystem
        ✅ Get every LangChain integration "free" (Cohere, Mistral, …).
        ❌ LangChain's interface evolves; we pin a version range.
        ❌ Streaming token usage from LangChain is sometimes missing —
           we estimate via TokenEstimator on output content as a fallback.
    """

    @property
    def vendor(self) -> str:
        return self._model.__class__.__name__.lower()

    def __init__(self, model: BaseChatModel) -> None:
        self._model = model

    async def acomplete(self, messages, *, model, **kwargs) -> CompletionResult: ...
    async def astream(self, messages, *, model, **kwargs) -> AsyncIterator[StreamChunk]: ...
    async def supported_models(self) -> tuple[str, ...]: ...

    @staticmethod
    def _to_lc_messages(messages: Sequence[Message]):
        out = []
        for m in messages:
            if m.role == MessageRole.SYSTEM:
                out.append(SystemMessage(content=m.content or ""))
            elif m.role == MessageRole.USER:
                out.append(HumanMessage(content=m.content or ""))
            else:
                out.append(AIMessage(content=m.content or ""))
        return out
```

---

## 9. The token estimator

```python
# packages/llm_gateway/src/llm_gateway/tokens.py
from __future__ import annotations
from collections.abc import Sequence

import tiktoken

from llm_gateway.types import Message
from providify import Singleton


@Singleton
class TokenEstimator:
    """Estimates input tokens for budget pre-call enforcement.

    Falls back to character-based heuristic (chars/4) when no
    tiktoken encoding is available for the model.
    """

    _ENCODING_BY_MODEL = {
        "gpt-4o": "o200k_base",
        "gpt-4o-mini": "o200k_base",
        "gpt-4": "cl100k_base",
        "gpt-3.5-turbo": "cl100k_base",
    }

    def estimate_input(self, messages: Sequence[Message], model: str) -> int:
        encoding_name = self._ENCODING_BY_MODEL.get(model)
        if encoding_name is None:
            # Heuristic: ~4 chars per token
            total_chars = sum(len(m.content or "") for m in messages)
            return total_chars // 4
        enc = tiktoken.get_encoding(encoding_name)
        total = 0
        for m in messages:
            if m.content:
                total += len(enc.encode(m.content))
            total += 4    # role + delimiter overhead
        return total
```

---

## 10. The pricing table

```python
# packages/llm_gateway/src/llm_gateway/pricing.py
from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float


class PriceTable:
    """Loads + serves model pricing.

    Layered: workspace override > platform default. Both are JSON.
    """

    def __init__(self, default_path: Path) -> None:
        self._default = self._load(default_path)
        self._workspace_overrides: dict[str, dict[str, ModelPrice]] = {}

    def get(self, *, vendor: str, model: str, workspace_id: str | None = None) -> ModelPrice:
        if workspace_id and workspace_id in self._workspace_overrides:
            override = self._workspace_overrides[workspace_id].get(f"{vendor}:{model}")
            if override is not None:
                return override
        # vendor-level then global
        return (self._default.get(f"{vendor}:{model}")
                or self._default.get(f"{vendor}:*")
                or ModelPrice(input_per_mtok=0.0, output_per_mtok=0.0))

    def cost_usd(self, vendor: str, model: str, input_tokens: int,
                 output_tokens: int, workspace_id: str | None = None) -> float:
        p = self.get(vendor=vendor, model=model, workspace_id=workspace_id)
        return (input_tokens / 1_000_000) * p.input_per_mtok + \
               (output_tokens / 1_000_000) * p.output_per_mtok

    def upsert_workspace_override(self, workspace_id: str,
                                   prices: dict[str, ModelPrice]) -> None:
        self._workspace_overrides[workspace_id] = prices

    @staticmethod
    def _load(path: Path) -> dict[str, ModelPrice]:
        data = json.loads(path.read_text())
        out: dict[str, ModelPrice] = {}
        for vendor, models in data.items():
            for name, pricing in models.items():
                out[f"{vendor}:{name}"] = ModelPrice(**pricing)
        return out
```

The default JSON file ships at `packages/llm_gateway/src/llm_gateway/pricing.default.json`.

---

## 11. The DI Configuration

```python
# packages/llm_gateway/src/llm_gateway/di.py
from providify import Configuration, Inject, Provider

from credentials.abc import AbstractCredentialStore
from deployment.profiles import PROFILES_BY_NAME
from llm_gateway.abc import AbstractLLMProvider
from llm_gateway.impl.anthropic import AnthropicProvider
from llm_gateway.impl.bedrock import BedrockProvider
from llm_gateway.impl.langchain_adapter import LangChainProvider
from llm_gateway.impl.litellm import LiteLLMProvider
from llm_gateway.impl.ollama import OllamaProvider
from llm_gateway.impl.openai import OpenAIProvider
from llm_gateway.impl.vllm import VLlmProvider
from llm_gateway.pricing import PriceTable
from llm_gateway.router import LlmRouter
from llm_gateway.settings import LlmSettings
from llm_gateway.tokens import TokenEstimator
from providify_extensions.qualifiers import (
    Anthropic, Bedrock, LangChainAdapter, LiteLlm, Ollama, OpenAI, VLlm,
)
from settings.loader import load_settings


@Configuration
class LlmSettingsConfig:
    @Provider(singleton=True)
    def settings(self) -> LlmSettings:
        import os
        return load_settings(LlmSettings, profile=os.environ["BUILDER_PROFILE"])


@Configuration
class LlmProvidersConfig:
    """Registers AbstractLLMProvider impls qualified by vendor.

    Per Q47 + Q5 + air-gapped guard: only register cloud providers if
    the active profile permits cloud LLMs.
    """

    def __init__(self, settings: Inject[LlmSettings]) -> None:
        self._s = settings
        import os
        self._profile = PROFILES_BY_NAME[os.environ["BUILDER_PROFILE"]]

    @Provider(singleton=True, qualifier=OpenAI, priority=10)
    def openai(self) -> AbstractLLMProvider | None:
        if not self._profile.enable_cloud_llm_providers:
            return None
        if not self._s.openai_api_key:
            return None
        return OpenAIProvider(api_key=self._s.openai_api_key)

    @Provider(singleton=True, qualifier=Anthropic, priority=10)
    def anthropic(self) -> AbstractLLMProvider | None:
        if not self._profile.enable_cloud_llm_providers:
            return None
        if not self._s.anthropic_api_key:
            return None
        return AnthropicProvider(api_key=self._s.anthropic_api_key)

    @Provider(singleton=True, qualifier=Bedrock, priority=10)
    def bedrock(self) -> AbstractLLMProvider | None:
        if not self._profile.enable_cloud_llm_providers:
            return None
        return BedrockProvider(region=self._s.aws_region)

    @Provider(singleton=True, qualifier=Ollama, priority=10)
    def ollama(self) -> AbstractLLMProvider | None:
        if not self._s.ollama_base_url:
            return None
        return OllamaProvider(base_url=self._s.ollama_base_url)

    @Provider(singleton=True, qualifier=VLlm, priority=10)
    def vllm(self) -> AbstractLLMProvider | None:
        if not self._s.vllm_base_url:
            return None
        return VLlmProvider(base_url=self._s.vllm_base_url, api_key=self._s.vllm_api_key or "")

    @Provider(singleton=True, qualifier=LiteLlm, priority=10)
    def litellm(self) -> AbstractLLMProvider | None:
        if not self._s.litellm_base_url:
            return None
        return LiteLLMProvider(base_url=self._s.litellm_base_url,
                               api_key=self._s.litellm_api_key or "")

    @Provider(singleton=True, qualifier=LangChainAdapter, priority=5)
    def langchain(self) -> AbstractLLMProvider | None:
        # Constructed lazily; LangChain's chat models are picked per-call
        # via reflection of the user's environment.
        return None     # placeholder; LangChain adapter is opt-in

    # Shared helpers (price table, token estimator)
    @Provider(singleton=True)
    def price_table(self) -> PriceTable:
        from pathlib import Path
        return PriceTable(Path(__file__).parent / "pricing.default.json")

    @Provider(singleton=True)
    def token_estimator(self) -> TokenEstimator:
        return TokenEstimator()

    @Provider(singleton=True)
    def router(self) -> LlmRouter:
        # providify's Instance[AbstractLLMProvider] is injected automatically
        # via the Singleton's __init__.
        from providify import Instance
        return LlmRouter(Instance[AbstractLLMProvider])  # placeholder
```

> Note on returning `None`: providify treats `None` from a `@Provider`
> as "no binding registered." Other code can use
> `Annotated[AbstractLLMProvider, InjectMeta(qualifier=OpenAI, optional=True)]`
> to detect missing providers. The `LlmRouter`'s
> `Instance.resolvable(qualifier=...)` check uses this.

---

## 12. Connection points

### Imports

```
llm_gateway
├── core_types
├── providify
├── providify_extensions   (qualifiers, markers)
├── observability          (TelemetryInterceptor — separate package)
└── credentials            (api_key resolution at runtime)
```

`credentials` is imported only by the `LlmProvidersConfig` to resolve
api_key values from the credential store at startup. The provider
classes themselves don't depend on `credentials` — they accept api_key
strings.

### Imported by

| Caller | Uses |
|---|---|
| `runner_core` | `LlmRouter.acomplete` / `astream` (every LLM node call) |
| `budget` | (BudgetInterceptor wraps the Protocol methods) |
| `observability` | (TelemetryInterceptor wraps the Protocol methods) |
| `dataset` | (DatasetCaptureLLMDecorator wraps the Protocol) |
| `guardrails` | (GuardrailLLMDecorator wraps the Protocol) |

The interceptor binding is automatic — they discover targets via the
`@BudgetTracked` / `@Telemetered` markers on the Protocol methods at
their `@PostConstruct` time.

### How decorators stack

The actual instance returned by `Inject[AbstractLLMProvider]` is wrapped
left-to-right by **decorators** (in priority order):

```
GuardrailLLMDecorator
  └── DatasetCaptureLLMDecorator
        └── (raw OpenAIProvider)
```

And by **interceptors** (which providify installs around method calls,
not via Decorator pattern):

```
TelemetryInterceptor (100)
  └── BudgetInterceptor (90)
        └── (raw method)
```

So a single `provider.acomplete(...)` call goes through:
1. `GuardrailLLMDecorator.acomplete` (input guards)
2. `DatasetCaptureLLMDecorator.acomplete`
3. `TelemetryInterceptor` (start span)
4. `BudgetInterceptor` (pre-call estimate)
5. `OpenAIProvider.acomplete` (vendor call)
6. `BudgetInterceptor` (post-call account)
7. `TelemetryInterceptor` (close span)
8. `DatasetCaptureLLMDecorator` (publish event)
9. `GuardrailLLMDecorator.acomplete` (output guards)

---

## 13. Tests

| File | Asserts |
|---|---|
| `unit/test_router.py` | Vendor inference; falls back to openai; raises ProviderNotConfigured for unconfigured |
| `unit/test_token_estimator.py` | tiktoken-based estimates; fallback heuristic |
| `unit/test_pricing.py` | per-workspace overrides; cost calculation |
| `integration/test_openai_smoke.py` | one round-trip with respx-mocked OpenAI |
| `integration/test_anthropic_smoke.py` | same with Anthropic |
| `integration/test_ollama_local.py` | OllamaContainer with tiny model |
| `contract/test_llm_provider_contract.py` | parametrized over all impls |

### The contract suite

```python
class TestLLMProviderContract:
    async def test_acomplete_returns_message(self, provider):
        result = await provider.acomplete(
            [Message(role=MessageRole.USER, content="hi")],
            model="<provider's smallest model>",
        )
        assert result.content is not None
        assert result.usage.input_tokens > 0
        assert result.usage.output_tokens > 0

    async def test_astream_yields_chunks_then_final_usage(self, provider): ...
    async def test_tool_call_round_trip(self, provider): ...
    async def test_stream_cancellation_cleans_up(self, provider): ...
    async def test_vendor_error_wrapped_in_VendorApiError(self, provider): ...
```

All impls must pass.

---

## 14. Adding a new provider

```
1. Add the qualifier to providify_extensions.qualifiers.
2. Create impl/<vendor>.py implementing AbstractLLMProvider.
3. Add a @Provider method to LlmProvidersConfig (return None when not configured).
4. Add the vendor → qualifier mapping to LlmRouter._VENDOR_QUALIFIERS.
5. Add price entries to pricing.default.json.
6. Pass the contract suite (test_llm_provider_contract.py).
7. Update tech-design/packages/llm_gateway.md (this file) §1 + §11.
```
