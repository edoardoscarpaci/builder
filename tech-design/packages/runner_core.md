# `runner_core` — Tech Design

> **Layer 4.** The platform's hot path. Loads an IR, builds a
> LangGraph `StateGraph`, executes it, mediates outbound calls, handles
> HITL pauses. Every chat completion in the platform comes through
> here.

---

## 1. Purpose

- `AgentLoader`: per-runner-pod LRU of compiled `StateGraph`s,
  keyed by `agent_version_id`.
- `AgentExecutor`: drives a single agent run (stream or task); manages
  state across iterations; handles cancellation.
- `MediatedCallExecutor`: every outbound call (tool, MCP, sub-agent)
  is gated by authz + recorded.
- `HitlBridge`: pauses execution and resumes from NATS messages.
- `Checkpointer`: LangGraph's persistence hook, backed by Postgres so
  any runner pod can resume.
- `BulkheadRegistry`: per-`agent_version_id` semaphores prevent one
  hot agent from saturating the pod.

---

## 2. File layout

```
packages/runner_core/
├── pyproject.toml
├── README.md
└── src/runner_core/
    ├── __init__.py
    ├── abc.py                          ← AbstractAgentLoader, AbstractCheckpointer
    ├── errors.py                       ← RunnerCoreError + subclasses
    ├── types.py                        ← CompiledAgent, RunRequest, RunEvent, RunOutcome
    ├── settings.py                     ← RunnerCoreSettings
    ├── di.py                           ← RunnerCoreConfig
    ├── loader.py                       ← AgentLoader
    ├── builder.py                      ← StateGraphBuilder (IR → LangGraph)
    ├── executor.py                     ← AgentExecutor
    ├── mediated.py                     ← MediatedCallExecutor
    ├── hitl_bridge.py                  ← HitlBridge
    ├── checkpointer.py                 ← PostgresCheckpointer (LangGraph adapter)
    ├── bulkhead.py                     ← BulkheadRegistry
    ├── registry_client.py              ← RegistryClient (HTTP to registry service)
    ├── nodes/                          ← Runtime adapters per IR node kind
    │   ├── __init__.py
    │   ├── llm_node.py                 ← LLM node runner (calls LlmRouter)
    │   ├── router_node.py              ← Router (conditional edge selection)
    │   ├── transform_node.py
    │   ├── hitl_node.py
    │   ├── memory_node.py
    │   ├── fan_out_node.py
    │   ├── fan_in_node.py
    │   ├── subagent_node.py
    │   ├── tool_node.py
    │   ├── http_call_node.py
    │   └── guardrail_node.py
    └── py.typed
└── tests/
    ├── unit/
    │   ├── test_loader.py
    │   ├── test_bulkhead.py
    │   ├── test_mediated.py
    │   ├── test_router_node.py
    │   └── test_hitl_bridge.py
    └── integration/
        ├── test_executor_chat.py
        ├── test_executor_task.py
        ├── test_hitl_round_trip.py
        └── test_resume_across_pods.py
```

---

## 3. Public API

```python
# packages/runner_core/src/runner_core/__init__.py
"""runner_core — Agent execution engine."""

from runner_core.abc import AbstractAgentLoader, AbstractCheckpointer
from runner_core.bulkhead import BulkheadRegistry
from runner_core.errors import (
    AgentNotLoadedError, CheckpointMissingError, ExecutionTimeoutError,
    HitlTimeoutError, MediatedCallNotPermitted, RunnerCoreError,
    StateGraphBuildError,
)
from runner_core.executor import AgentExecutor
from runner_core.hitl_bridge import HitlBridge
from runner_core.loader import AgentLoader
from runner_core.mediated import MediatedCallExecutor
from runner_core.settings import RunnerCoreSettings
from runner_core.types import (
    CompiledAgent, RunEvent, RunOutcome, RunRequest, RunStatus,
)

__all__ = [
    "AbstractAgentLoader", "AbstractCheckpointer", "AgentExecutor",
    "AgentLoader", "AgentNotLoadedError", "BulkheadRegistry",
    "CheckpointMissingError", "CompiledAgent",
    "ExecutionTimeoutError", "HitlBridge", "HitlTimeoutError",
    "MediatedCallExecutor", "MediatedCallNotPermitted",
    "RunEvent", "RunnerCoreError", "RunnerCoreSettings",
    "RunOutcome", "RunRequest", "RunStatus", "StateGraphBuildError",
]
```

---

## 4. Value objects

```python
# packages/runner_core/src/runner_core/types.py
from __future__ import annotations
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from core_types.ids import AgentVersionId, RequestId, RunId, SessionId, WorkspaceId
from core_types.ir import IRAgentDefinition
from langgraph.graph.state import CompiledStateGraph
from llm_gateway.types import Message


class RunStatus(StrEnum):
    RUNNING        = "running"
    AWAITING_HUMAN = "awaiting_human"
    COMPLETED      = "completed"
    FAILED         = "failed"
    BUDGET_BLOCKED = "budget_blocked"
    GUARDRAIL_BLOCKED = "guardrail_blocked"
    CANCELLED      = "cancelled"


@dataclass(frozen=True, slots=True, kw_only=True)
class CompiledAgent:
    """In-memory cache entry for a single agent version."""
    agent_version_id: AgentVersionId
    workspace_id: WorkspaceId
    ir: IRAgentDefinition
    graph: CompiledStateGraph                           # LangGraph compiled graph
    agent_identity: str                                 # 'service:agent:<version_id>@<workspace>'
    permitted_tools: frozenset[str]                     # tool ids whitelisted at compile
    permitted_mcp_tools: frozenset[str]                 # 'server.tool' whitelist
    permitted_sub_agents: frozenset[str]                # sub-agent ids whitelisted


@dataclass(frozen=True, slots=True, kw_only=True)
class RunRequest:
    request_id: RequestId
    workspace_id: WorkspaceId
    agent_version_id: AgentVersionId
    session_id: SessionId | None
    messages: Sequence[Message]
    streaming: bool = True
    extra_state: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunEvent:
    """One event in a streaming run.

    Translated to SSE chunks at the openai_compat layer.
    """
    kind: str                                           # 'delta' | 'tool_call' | 'state' | 'hitl_pause' | 'final'
    payload: Mapping[str, Any]
    node_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RunOutcome:
    run_id: RunId
    status: RunStatus
    final_state: Mapping[str, Any]
    duration_ms: float
    cost_usd: float
    errors: tuple[str, ...] = field(default_factory=tuple)
```

---

## 5. The agent loader (LRU + per-key locks)

```python
# packages/runner_core/src/runner_core/loader.py
from __future__ import annotations
import asyncio
import logging
import time
from collections.abc import Callable

from cachetools import LRUCache
from providify import Inject, Live, PostConstruct, PreDestroy, Singleton

from compiler.serialization import ir_from_json
from core_types.ids import AgentVersionId
from core_types.tenant import TenantContext
from credentials.abc import AbstractCredentialStore
from runner_core.abc import AbstractAgentLoader
from runner_core.builder import StateGraphBuilder
from runner_core.errors import AgentNotLoadedError, StateGraphBuildError
from runner_core.registry_client import RegistryClient
from runner_core.types import CompiledAgent


_logger = logging.getLogger(__name__)


@Singleton
class AgentLoader(AbstractAgentLoader):
    """LRU cache of compiled StateGraphs.

    DESIGN: per-key lock + double-check on cache miss
        ✅ Concurrent requests for the same agent_version share one fetch.
        ✅ Cache size 128 fits typical pod memory.
        ❌ Cold start on a new agent_version_id pays a registry HTTP +
           compile cost (~200ms).

    DESIGN: NATS-driven cache invalidation
        ✅ studio.events.agent.published triggers eviction.
        ✅ Evicted entry refreshed on next request.
    """

    def __init__(
        self,
        registry: Inject[RegistryClient],
        credentials: Inject[AbstractCredentialStore],
        builder: Inject[StateGraphBuilder],
    ) -> None:
        self._registry = registry
        self._credentials = credentials
        self._builder = builder
        self._cache: LRUCache[AgentVersionId, CompiledAgent] = LRUCache(maxsize=128)
        self._locks: dict[AgentVersionId, asyncio.Lock] = {}
        self._meta_lock: asyncio.Lock | None = None

    async def load(self, agent_version_id: AgentVersionId) -> CompiledAgent:
        cached = self._cache.get(agent_version_id)
        if cached is not None:
            return cached
        lock = await self._get_key_lock(agent_version_id)
        async with lock:
            cached = self._cache.get(agent_version_id)
            if cached is not None:
                return cached
            compiled = await self._fetch_and_compile(agent_version_id)
            self._cache[agent_version_id] = compiled
            return compiled

    async def evict(self, agent_version_id: AgentVersionId) -> None:
        self._cache.pop(agent_version_id, None)
        _logger.info("agent evicted from loader",
                     extra={"agent_version_id": agent_version_id})

    async def _fetch_and_compile(self, agent_version_id) -> CompiledAgent:
        start = time.perf_counter()
        try:
            ir_blob = await self._registry.fetch_ir_snapshot(agent_version_id)
            ir = ir_from_json(ir_blob)
            secrets = await self._credentials.bootstrap_for_agent(
                agent_version_id=agent_version_id,
                credential_refs=[c.name for c in ir.all_credentials],
            )
            graph = await self._builder.build(ir, secrets)
            compiled = CompiledAgent(
                agent_version_id=agent_version_id,
                workspace_id=ir.workspace_id,
                ir=ir,
                graph=graph,
                agent_identity=f"service:agent:{agent_version_id}@{ir.workspace_id}",
                permitted_tools=frozenset(t.id for t in ir.tools),
                permitted_mcp_tools=frozenset(_mcp_keys(ir)),
                permitted_sub_agents=frozenset(s.sub_agent_ref for s in ir.nodes if s.kind == "subagent"),
            )
            elapsed = (time.perf_counter() - start) * 1000
            _logger.info("agent loaded",
                         extra={"agent_version_id": agent_version_id, "elapsed_ms": elapsed})
            return compiled
        except Exception as e:
            raise StateGraphBuildError(str(e)) from e

    async def _get_key_lock(self, key) -> asyncio.Lock:
        if self._meta_lock is None:
            self._meta_lock = asyncio.Lock()
        async with self._meta_lock:
            if key not in self._locks:
                self._locks[key] = asyncio.Lock()
            return self._locks[key]

    def loaded_keys(self) -> tuple[AgentVersionId, ...]:
        return tuple(self._cache.keys())
```

---

## 6. The IR-to-StateGraph builder

This is where the IR is turned into a runnable LangGraph
`StateGraph` at runtime — the equivalent of what the codegen backend
produces as static Python, but built dynamically inside the runner.

```python
# packages/runner_core/src/runner_core/builder.py
from __future__ import annotations
from collections.abc import Mapping
from typing import Any

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.base import BaseCheckpointSaver
from providify import Inject, Singleton

from core_types.ir import IRAgentDefinition, IRRouterNode, NodeKind
from runner_core.abc import AbstractCheckpointer
from runner_core.nodes import (
    fan_in_node, fan_out_node, guardrail_node, hitl_node, http_call_node,
    llm_node, memory_node, router_node, subagent_node, tool_node,
    transform_node,
)


_NODE_RUNNERS = {
    NodeKind.LLM:           llm_node.make_runner,
    NodeKind.ROUTER:        router_node.make_runner,
    NodeKind.TRANSFORM:     transform_node.make_runner,
    NodeKind.HITL:          hitl_node.make_runner,
    NodeKind.MEMORY_READ:   memory_node.make_read_runner,
    NodeKind.MEMORY_WRITE:  memory_node.make_write_runner,
    NodeKind.FAN_OUT:       fan_out_node.make_runner,
    NodeKind.FAN_IN:        fan_in_node.make_runner,
    NodeKind.SUBAGENT:      subagent_node.make_runner,
    NodeKind.TOOL:          tool_node.make_runner,
    NodeKind.HTTP_CALL:     http_call_node.make_runner,
    NodeKind.GUARDRAIL:     guardrail_node.make_runner,
}


@Singleton
class StateGraphBuilder:
    """Builds a LangGraph StateGraph from an IRAgentDefinition.

    Each node-kind module supplies a `make_runner(node, ir, container)`
    factory that returns an async callable LangGraph can register.
    """

    def __init__(self, checkpointer: Inject[AbstractCheckpointer]) -> None:
        self._checkpointer = checkpointer

    async def build(
        self,
        ir: IRAgentDefinition,
        secrets: Mapping[str, str],
    ) -> Any:
        graph = StateGraph(self._state_typed_dict(ir))
        for node in ir.nodes:
            factory = _NODE_RUNNERS[node.kind]
            runner = factory(node, ir, secrets=secrets)
            graph.add_node(node.id, runner)
        # Edges
        for edge in ir.edges:
            self._add_edge(graph, edge, ir)
        graph.set_entry_point(ir.entrypoint)
        # Compile with checkpointer for HITL resume
        return graph.compile(checkpointer=self._checkpointer.langgraph_saver())

    def _state_typed_dict(self, ir: IRAgentDefinition) -> type:
        """Synthesize a TypedDict matching ir.state_schema fields."""
        ...

    def _add_edge(self, graph, edge, ir):
        # Plain edge or conditional (Router source)
        src_node = next(n for n in ir.nodes if n.id == edge.from_node)
        if isinstance(src_node, IRRouterNode):
            # Add conditional edge using router_node's resolver
            ...
        else:
            graph.add_edge(edge.from_node, edge.to_node)
```

---

## 7. The executor

```python
# packages/runner_core/src/runner_core/executor.py
from __future__ import annotations
import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from providify import Inject, Live, Singleton

from authz.abc import AbstractAuthorizer
from core_types.tenant import TenantContext
from runner_core.bulkhead import BulkheadRegistry
from runner_core.errors import ExecutionTimeoutError
from runner_core.loader import AgentLoader
from runner_core.types import RunEvent, RunOutcome, RunRequest, RunStatus


_logger = logging.getLogger(__name__)


@Singleton
class AgentExecutor:
    """Runs a single agent invocation; produces a stream of RunEvents.

    DESIGN: streaming-first
        ✅ The same code path serves SSE chat completions and
           SSE-over-HTTP test runs in studio.
        ✅ Task-mode is just `collect()` over the stream.
        ❌ Slightly more complex than a synchronous run() function.

    Async safety:   ✅
    """

    def __init__(
        self,
        loader: Inject[AgentLoader],
        bulkheads: Inject[BulkheadRegistry],
        authorizer: Inject[AbstractAuthorizer],
        tenant: Live[TenantContext],
    ) -> None:
        self._loader = loader
        self._bulkheads = bulkheads
        self._authorizer = authorizer
        self._tenant = tenant

    async def stream(self, req: RunRequest) -> AsyncIterator[RunEvent]:
        """Yield RunEvents as the agent runs."""
        compiled = await self._loader.load(req.agent_version_id)
        bulkhead = await self._bulkheads.acquire(req.agent_version_id, max_concurrent=32)
        async with bulkhead:
            async for event in self._run_compiled(compiled, req):
                yield event

    async def collect(self, req: RunRequest) -> RunOutcome:
        """Run the agent and return the final outcome (task mode)."""
        events: list[RunEvent] = []
        async for ev in self.stream(req):
            events.append(ev)
            if ev.kind == "final":
                return self._outcome_from_events(events)
        return self._outcome_from_events(events)

    async def _run_compiled(self, compiled, req) -> AsyncIterator[RunEvent]:
        """Iterate LangGraph's astream and convert nodes/state to RunEvents."""
        try:
            async with asyncio.timeout(compiled.ir.runtime.timeout_seconds):
                async for chunk in compiled.graph.astream(
                    self._initial_state(compiled, req),
                    config=self._build_config(compiled, req),
                ):
                    yield from self._translate_chunk(chunk)
        except asyncio.TimeoutError as e:
            raise ExecutionTimeoutError(
                f"Run exceeded {compiled.ir.runtime.timeout_seconds}s",
            ) from e

    def _initial_state(self, compiled, req) -> dict[str, Any]: ...
    def _build_config(self, compiled, req) -> dict[str, Any]: ...
    def _translate_chunk(self, chunk) -> AsyncIterator[RunEvent]: ...
    def _outcome_from_events(self, events) -> RunOutcome: ...
```

---

## 8. The MediatedCallExecutor (every outbound call)

This is the **security perimeter** for tool / MCP / sub-agent calls.
The agent's LLM may emit a tool-call request; the runtime never blindly
trusts that — it consults the IR's permitted set + authz check before
invoking.

```python
# packages/runner_core/src/runner_core/mediated.py
from __future__ import annotations
import logging
from typing import Any

from providify import Inject, Live, Singleton

from authz.abc import AbstractAuthorizer
from authz.types import AuthzResource, AuthzSubject
from core_types.tenant import TenantContext, RbacRole, Region
from llm_gateway.types import ToolCall
from mcp_client.abc import AbstractMcpTransport
from runner_core.errors import MediatedCallNotPermitted
from runner_core.types import CompiledAgent


_logger = logging.getLogger(__name__)


@Singleton
class MediatedCallExecutor:
    """Mediates every outbound call from an agent.

    Resolves the target from the **agent definition**, never the LLM
    output. Builds an AuthzSubject with the agent's service identity
    and consults the authorizer before invoking.
    """

    def __init__(
        self,
        authorizer: Inject[AbstractAuthorizer],
        mcp: Inject[AbstractMcpTransport],
        tenant: Live[TenantContext],
    ) -> None:
        self._authorizer = authorizer
        self._mcp = mcp
        self._tenant = tenant

    async def dispatch_tool_call(
        self,
        compiled: CompiledAgent,
        tool_call: ToolCall,
    ) -> Any:
        """Invoke a tool the agent's LLM requested."""
        tool_id = tool_call.function.name
        if tool_id not in compiled.permitted_tools | compiled.permitted_mcp_tools:
            raise MediatedCallNotPermitted(
                f"Tool {tool_id!r} not in agent definition's permitted set."
            )
        tenant = await self._tenant.aget()
        subject = self._agent_subject(compiled, tenant)
        decision = await self._authorizer.check(
            subject,
            AuthzResource(type="tool", id=tool_id, workspace_id=compiled.workspace_id),
            "tool:invoke",
        )
        if not decision.allowed:
            raise MediatedCallNotPermitted(
                f"Authz denied tool:invoke on {tool_id!r}: {decision.reason}"
            )
        # Dispatch
        if tool_id in compiled.permitted_mcp_tools:
            return await self._dispatch_mcp(tool_id, tool_call.function.arguments)
        return await self._dispatch_function(compiled, tool_id, tool_call.function.arguments)

    async def dispatch_subagent(self, compiled: CompiledAgent, sub_agent_ref: str, payload):
        """Invoke a sub-agent (internal or external A2A)."""
        if sub_agent_ref not in compiled.permitted_sub_agents:
            raise MediatedCallNotPermitted(
                f"Sub-agent {sub_agent_ref!r} not in permitted set."
            )
        ...  # similar authz check + dispatch (a2a or internal)

    @staticmethod
    def _agent_subject(compiled, tenant) -> AuthzSubject:
        """Build an AuthzSubject for the agent's service identity."""
        return AuthzSubject(
            user_id=compiled.agent_identity,
            workspace_id=tenant.workspace_id,
            roles=(RbacRole.SERVICE,),
            auth_method="service",
            mfa_satisfied=False,
            region=tenant.region,
        )

    async def _dispatch_mcp(self, tool_id, arguments_json) -> Any: ...
    async def _dispatch_function(self, compiled, tool_id, arguments_json) -> Any: ...
```

---

## 9. The HITL bridge

```python
# packages/runner_core/src/runner_core/hitl_bridge.py
from __future__ import annotations
import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from providify import Inject, Observes, PostConstruct, Singleton

from core_types.ids import CheckpointId
from messaging.abc import AbstractEventPublisher, AbstractEventSubscriber
from messaging.contracts.hitl import (
    HitlDecisionReceivedEnvelope, HitlPauseRequestedEnvelope,
)
from messaging.topics import Topic
from runner_core.errors import CheckpointMissingError, HitlTimeoutError


_logger = logging.getLogger(__name__)


@Singleton
class HitlBridge:
    """Bridges between AgentExecutor (in-process) and hitl-gateway (NATS).

    On HITL pause:
        - executor calls `pause()`; bridge persists checkpoint + publishes NATS event.
    On HITL resume:
        - bridge subscribes to `hitl.events.decision_received`; sets the
          asyncio.Event for the matching checkpoint; executor resumes.
    """

    def __init__(
        self,
        publisher: Inject[AbstractEventPublisher],
        subscriber: Inject[AbstractEventSubscriber],
    ) -> None:
        self._publisher = publisher
        self._subscriber = subscriber
        # Per-checkpoint asyncio.Event + result holder
        self._waiters: dict[CheckpointId, asyncio.Event] = {}
        self._results: dict[CheckpointId, Mapping[str, Any]] = {}

    @PostConstruct
    async def start(self) -> None:
        await self._subscriber.subscribe(
            Topic.HITL_DECISION_RECEIVED, self._on_decision,
        )

    async def pause_and_wait(
        self,
        checkpoint_id: CheckpointId,
        envelope: HitlPauseRequestedEnvelope,
        timeout_seconds: float,
    ) -> Mapping[str, Any]:
        """Persist the checkpoint, publish NATS event, await the decision."""
        event = asyncio.Event()
        self._waiters[checkpoint_id] = event
        try:
            await self._publisher.publish(Topic.HITL_PAUSE_REQUESTED, envelope)
            try:
                async with asyncio.timeout(timeout_seconds):
                    await event.wait()
            except asyncio.TimeoutError as e:
                raise HitlTimeoutError(
                    f"HITL checkpoint {checkpoint_id} timed out after {timeout_seconds}s"
                ) from e
            result = self._results.pop(checkpoint_id, None)
            if result is None:
                raise CheckpointMissingError(checkpoint_id)
            return result
        finally:
            self._waiters.pop(checkpoint_id, None)

    async def _on_decision(self, payload: bytes) -> None:
        envelope = HitlDecisionReceivedEnvelope.model_validate_json(payload)
        cp_id = CheckpointId(envelope.checkpoint_id)
        self._results[cp_id] = envelope.payload
        event = self._waiters.get(cp_id)
        if event is not None:
            event.set()
        else:
            # The runner that started the run is no longer this pod;
            # checkpointer-driven cross-pod resume handles it.
            _logger.info("HITL decision received for foreign checkpoint",
                         extra={"checkpoint_id": cp_id})
```

---

## 10. The Postgres checkpointer

```python
# packages/runner_core/src/runner_core/checkpointer.py
from __future__ import annotations
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from providify import Inject, Singleton

from persistence.engine import AsyncEngineFactory
from runner_core.abc import AbstractCheckpointer


@Singleton
class PostgresCheckpointer(AbstractCheckpointer):
    """Wraps LangGraph's AsyncPostgresSaver; bound to our engine.

    The checkpointer table lives in the tenant schema (per workspace),
    so resumes naturally respect tenant isolation.
    """

    def __init__(self, engine_factory: AsyncEngineFactory) -> None:
        self._engine_factory = engine_factory
        self._saver: BaseCheckpointSaver | None = None

    def langgraph_saver(self) -> BaseCheckpointSaver:
        if self._saver is None:
            # AsyncPostgresSaver expects a connection pool; we use ours.
            self._saver = AsyncPostgresSaver.from_conn_string(...)  # configured at runtime
        return self._saver
```

---

## 11. The bulkhead registry

```python
# packages/runner_core/src/runner_core/bulkhead.py
from __future__ import annotations
import asyncio

from providify import Singleton

from core_types.ids import AgentVersionId


@Singleton
class BulkheadRegistry:
    """Per-agent_version_id semaphore that bounds concurrent runs.

    Pattern from CODING_STANDARD §11: per-key lazy creation.
    """

    def __init__(self) -> None:
        self._semaphores: dict[AgentVersionId, asyncio.Semaphore] = {}
        self._meta: asyncio.Lock | None = None

    async def acquire(
        self, key: AgentVersionId, *, max_concurrent: int = 32,
    ) -> asyncio.Semaphore:
        if self._meta is None:
            self._meta = asyncio.Lock()
        async with self._meta:
            if key not in self._semaphores:
                self._semaphores[key] = asyncio.Semaphore(max_concurrent)
            return self._semaphores[key]
```

The `Semaphore` is returned (not awaited inside the registry), so the
caller does:

```python
sem = await self._bulkheads.acquire(agent_version_id)
async with sem:                               # ← wait for permit
    ...
```

---

## 12. The DI Configuration

```python
# packages/runner_core/src/runner_core/di.py
from providify import Configuration, Inject, PostConstruct, Provider

from authz.abc import AbstractAuthorizer
from credentials.abc import AbstractCredentialStore
from mcp_client.abc import AbstractMcpTransport
from messaging.abc import AbstractEventPublisher, AbstractEventSubscriber
from persistence.engine import AsyncEngineFactory
from providify_extensions.events.studio import AgentPublished
from runner_core.abc import AbstractAgentLoader, AbstractCheckpointer
from runner_core.builder import StateGraphBuilder
from runner_core.bulkhead import BulkheadRegistry
from runner_core.checkpointer import PostgresCheckpointer
from runner_core.executor import AgentExecutor
from runner_core.hitl_bridge import HitlBridge
from runner_core.loader import AgentLoader
from runner_core.mediated import MediatedCallExecutor
from runner_core.registry_client import RegistryClient


@Configuration
class RunnerCoreConfig:
    def __init__(
        self,
        engine: Inject[AsyncEngineFactory],
        publisher: Inject[AbstractEventPublisher],
        subscriber: Inject[AbstractEventSubscriber],
        credentials: Inject[AbstractCredentialStore],
        mcp: Inject[AbstractMcpTransport],
        authorizer: Inject[AbstractAuthorizer],
    ) -> None:
        self._engine = engine
        self._pub = publisher
        self._sub = subscriber
        self._creds = credentials
        self._mcp = mcp
        self._authorizer = authorizer

    @Provider(singleton=True)
    def registry_client(self) -> RegistryClient:
        return RegistryClient(...)

    @Provider(singleton=True)
    def checkpointer(self) -> AbstractCheckpointer:
        return PostgresCheckpointer(self._engine)

    @Provider(singleton=True)
    def state_graph_builder(self, checkpointer: Inject[AbstractCheckpointer]
                            ) -> StateGraphBuilder:
        return StateGraphBuilder(checkpointer)

    @Provider(singleton=True)
    def loader(
        self,
        registry: Inject[RegistryClient],
        builder: Inject[StateGraphBuilder],
    ) -> AbstractAgentLoader:
        return AgentLoader(registry, self._creds, builder)

    @Provider(singleton=True)
    def bulkheads(self) -> BulkheadRegistry:
        return BulkheadRegistry()

    @Provider(singleton=True)
    def hitl_bridge(self) -> HitlBridge:
        return HitlBridge(self._pub, self._sub)

    @Provider(singleton=True)
    def mediated_executor(self) -> MediatedCallExecutor:
        # tenant context injected via Live[T]; providify handles it.
        from providify import Live
        from core_types.tenant import TenantContext
        return MediatedCallExecutor(self._authorizer, self._mcp, Live[TenantContext])

    @Provider(singleton=True)
    def executor(
        self,
        loader: Inject[AbstractAgentLoader],
        bulkheads: Inject[BulkheadRegistry],
    ) -> AgentExecutor:
        from providify import Live
        from core_types.tenant import TenantContext
        return AgentExecutor(loader, bulkheads, self._authorizer, Live[TenantContext])

    @PostConstruct
    async def subscribe_invalidations(
        self, loader: Inject[AbstractAgentLoader],
    ) -> None:
        """Subscribe to agent.published events to evict the cache."""
        async def _on(payload: bytes) -> None:
            from messaging.contracts.agent import AgentPublishedEnvelope
            envelope = AgentPublishedEnvelope.model_validate_json(payload)
            await loader.evict(envelope.agent_version_id)
        from messaging.topics import Topic
        await self._sub.subscribe(Topic.STUDIO_AGENT_PUBLISHED, _on)
```

---

## 13. Connection points

| Imports from | Uses |
|---|---|
| `core_types` | IR types, ids, TenantContext |
| `compiler` | `ir_from_json` (registry returns canonical JSON) |
| `llm_gateway` | `LlmRouter` via the per-node runner |
| `mcp_client` | `AbstractMcpTransport` |
| `memory` | `AbstractVectorStore`, `AbstractEpisodicStore` (memory nodes) |
| `guardrails` | `AbstractInputGuard`, `AbstractOutputGuard` (guardrail nodes) |
| `budget` | (interceptor wraps LLM provider; runner_core sees it via DI) |
| `credentials` | `AbstractCredentialStore` (bootstrap) |
| `authz` | `AbstractAuthorizer` (mediated calls) |
| `audit` | (audit interceptor wraps service methods) |
| `messaging` | `AbstractEventPublisher` / `Subscriber` (HITL bridge) |
| `persistence` | `AsyncEngineFactory` (checkpointer) |

| Imported by | Uses |
|---|---|
| `runner` (service) | `AgentExecutor.stream` / `collect` |
| `openai_compat` | `AgentExecutor.stream` (turns RunEvents into SSE chunks) |
| `a2a` | `AgentExecutor` (A2A task creation) |

---

## 14. Tests

| File | Asserts |
|---|---|
| `unit/test_loader.py` | LRU eviction; concurrent miss → single fetch; double-check works |
| `unit/test_bulkhead.py` | semaphore acquire/release; correct max_concurrent |
| `unit/test_mediated.py` | denies tool not in permitted set; calls authorizer; raises on deny |
| `unit/test_router_node.py` | conditional routing picks correct branch; default fallback |
| `unit/test_hitl_bridge.py` | pause publishes; decision sets event; timeout raises |
| `integration/test_executor_chat.py` | full streaming run with mocked LLM; events ordered |
| `integration/test_executor_task.py` | task-mode collects to RunOutcome |
| `integration/test_hitl_round_trip.py` | pause → publish → resume → completion |
| `integration/test_resume_across_pods.py` | pod A pauses; pod B resumes via checkpointer |

---

## 15. Performance budget

| Operation | Target |
|---|---|
| Cache-hit load | < 1ms |
| Cache-miss load | < 200ms p99 (registry + compile) |
| Per-node overhead | < 5ms (excluding the actual work) |
| Mediated authz check | < 5ms (Casbin cache hit) |
| Bulkhead acquire when free | < 1ms |
| Bulkhead acquire under contention | wait time depends; HPA scales pod count |

---

## 16. Operational notes

- **Cancellation propagation:** when the HTTP client disconnects,
  `AgentExecutor.stream` receives `CancelledError`. We propagate it so
  in-flight LLM streams close (per `llm_gateway` impl notes).
- **Cross-pod resume:** any runner pod can resume a paused agent because
  the checkpointer is Postgres-backed. The pod that picks up the resume
  is whichever one has the cache hit (or fetches fresh).
- **Memory pressure:** LRU size is conservative (128); on hot pods we
  rely on HPA scaling rather than larger caches. The agent definition
  size is bounded (~hundreds of KB for IR).
- **Hot patches:** evicting an agent on cache invalidation forces a re-
  fetch; this is **eventually consistent** — a request mid-flight
  that landed before the eviction will still complete on the old
  version (acceptable per immutable-version semantics).
