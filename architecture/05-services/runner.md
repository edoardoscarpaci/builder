# 05 — Runner

> The hot path. Stateless multi-tenant FastAPI service that loads agent IRs
> on demand and exposes A2A + MCP + OpenAI-compatible endpoints simultaneously.

---

## 1. Process

```
runner process (Python 3.12)
├── FastAPI on :8090
│   ├── /v1/chat/completions          ← OpenAI compat (SSE)
│   ├── /a2a                          ← A2A JSON-RPC
│   ├── /.well-known/agent-card.json  ← A2A discovery (per-agent via subdomain or path)
│   ├── /mcp                          ← MCP Streamable HTTP
│   ├── /tasks                        ← async task mode
│   └── /healthz, /readyz, /metrics
├── Agent loader (LRU cache, per-pod)
│   └── Loads IR from studio-api on first request
├── Bootstrap client → credential-store
├── LangGraph executor (compiled StateGraph per agent_version)
└── Per-agent bulkheads (semaphore caps concurrent runs per agent)
```

**Q8 [DECIDED]** — v1 ships **multi-tenant runner pods only**. All
agents share the runner deployment with per-`agent_version_id` bulkheads
(asyncio semaphores) for blast-radius containment. The dedicated-pool
mode is **designed but not implemented** in v1 — the IR, registry, and
Helm values carry placeholders (`runner.dedicated: false` default;
`agent_deployments.runner_pool_id` column NULL-tolerant) so a future
release can enable it without schema or API changes. Until then, no
runtime branches on these placeholders.

Operational implication: a buggy or runaway agent can saturate one
runner pod's CPU and starve other agents on that pod. Mitigations:
- Bulkhead semaphore caps per-agent concurrency (default 32).
- HPA on RPS + p95 latency scales pod count horizontally.
- Workspace-level rate-limit at the API Gateway prevents one workspace
  from monopolizing the fleet.
- The k8s ResourceQuota per-workspace namespace (Q21) sets a ceiling on
  pod-count escalation per tenant.

---

## 2. Startup sequence

```python
# services/runner/src/runner/lifespan.py
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    container = DIContainer()
    await container.ainstall(RunnerConfig)
    container.scan("runner", recursive=True)
    await container.awarm_up()           # connects NATS, Vault, OTel exporter, …

    # Register heartbeat with the registry
    pub: AbstractEventPublisher = container.get(AbstractEventPublisher,
                                                qualifier=RegistryHeartbeatBus)
    heartbeat_task = asyncio.create_task(_heartbeat_loop(pub))
    app.state._tasks = {heartbeat_task}
    heartbeat_task.add_done_callback(app.state._tasks.discard)

    app.state.container = container
    try:
        yield
    finally:
        for t in app.state._tasks:
            t.cancel()
        await container.ashutdown()


async def _heartbeat_loop(pub: AbstractEventPublisher) -> None:
    while True:
        await pub.publish("registry.heartbeat", RunnerHeartbeat(
            runner_id=settings.runner_id,
            pod=os.environ["HOSTNAME"],
            loaded_agents=tuple(_loader.loaded_keys()),
            ts=datetime.now(UTC),
        ))
        await asyncio.sleep(15)
```

---

## 3. Agent loading & caching

```python
# packages/runner_core/src/runner_core/loader.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from providify import Singleton, Inject, Live

from cachetools import LRUCache

@dataclass(frozen=True, slots=True)
class LoadedAgent:
    agent_id: AgentId
    version_id: AgentVersionId
    graph: AgentGraph
    compiled: Any                          # langgraph.CompiledStateGraph
    credentials: dict[str, str]
    loaded_at: datetime

@Singleton
class AgentLoader:
    """
    LRU-cached IR + compiled-StateGraph store.

    DESIGN: cache by (agent_id, version_id)
        ✅ Idempotent across pod restarts; identical version_id → identical compiled graph
        ✅ Eviction: LRU, configurable max_agents per pod
        ❌ First request for new version is slow (compile + bootstrap creds)
    """

    def __init__(
        self,
        studio_client: Inject[AbstractStudioClient],
        bootstrap: Inject[AbstractCredentialBootstrapClient],
        builder: Inject[StateGraphBuilder],
        settings: Inject[RunnerSettings],
    ) -> None:
        self._cache: LRUCache[tuple[AgentId, AgentVersionId], LoadedAgent] = (
            LRUCache(maxsize=settings.max_loaded_agents)
        )
        self._lock_per_key: dict[tuple, asyncio.Lock] = {}
        self._global_lock_factory: asyncio.Lock | None = None
        self._studio = studio_client
        self._bootstrap = bootstrap
        self._builder = builder

    async def load(self, agent_id: AgentId, version_id: AgentVersionId | None) -> LoadedAgent:
        if version_id is None:
            version_id = await self._studio.get_active_version(agent_id)
        key = (agent_id, version_id)
        if key in self._cache:
            return self._cache[key]

        lock = await self._key_lock(key)
        async with lock:
            if key in self._cache:    # double-checked
                return self._cache[key]
            graph: AgentGraph = await self._studio.get_ir(agent_id, version_id)
            creds = await self._bootstrap.bootstrap(agent_id=agent_id, version_id=version_id)
            compiled = await self._builder.build(graph)        # langgraph compile
            loaded = LoadedAgent(agent_id, version_id, graph, compiled, creds, datetime.now(UTC))
            self._cache[key] = loaded
            return loaded

    def loaded_keys(self) -> list[tuple]:
        return list(self._cache.keys())

    async def _key_lock(self, key: tuple) -> asyncio.Lock:
        # Lazily create; CODING_STANDARD §11
        if self._global_lock_factory is None:
            self._global_lock_factory = asyncio.Lock()
        async with self._global_lock_factory:
            if key not in self._lock_per_key:
                self._lock_per_key[key] = asyncio.Lock()
        return self._lock_per_key[key]
```

`StateGraphBuilder` consumes the IR and returns a compiled LangGraph.
Crucially it shares the **same node-implementation Python code** as the
codegen output (the templates are turned into runtime modules behind a
factory): when codegen emits `node_classify(state)`, the runner's builder
constructs a similar callable from the IR — so behaviour is identical.

```python
# packages/runner_core/src/runner_core/executor.py
@Singleton
class StateGraphBuilder:
    """Builds a runtime StateGraph from an AgentGraph IR."""

    def __init__(
        self,
        node_factories: InjectInstances[AbstractNodeFactory],
        checkpointer: Inject[AbstractCheckpointer],
    ) -> None:
        self._factories = {f.kind: f for f in node_factories}
        self._checkpointer = checkpointer

    async def build(self, ir: AgentGraph) -> CompiledStateGraph:
        from langgraph.graph import StateGraph, END
        g = StateGraph(AgentState)
        has_hitl = any(n.kind == NodeKind.HITL for n in ir.nodes)
        for node in ir.nodes:
            if node.kind in (NodeKind.START, NodeKind.END):
                continue
            factory = self._factories[node.kind]
            g.add_node(node.id, await factory.build(node, ir))
        # Edge wiring (conditional vs plain) follows
        ...
        return g.compile(checkpointer=self._checkpointer if has_hitl else None)
```

`AbstractNodeFactory` is implemented per node kind; e.g.,
`LlmNodeFactory(node, graph) -> Callable[[AgentState], Awaitable[dict]]`.
The factory injects `LLMProvider` (qualified by `node.provider`) at build time.

---

## 4. Endpoints

### 4.1 OpenAI-compatible

```
POST /v1/chat/completions
Headers:
  Authorization: Bearer <api_key>            ← workspace-scoped api key
  X-Builder-Agent: <agent_id>                ← which agent to invoke
  Accept: text/event-stream | application/json

Body (request): see openai-compat.md

Response — non-streaming: ChatCompletion
Response — streaming    : SSE of ChatCompletionChunk
```

The api-key → workspace mapping is verified at the gateway (NGINX/Traefik
auth) which sets `X-Workspace-Id` header. Runner trusts it.

### 4.2 A2A

```
GET  /.well-known/agent-card.json     ← static per-agent (cached)
                                          (for path-based: /a/{agent_id}/.well-known/agent-card.json)
POST /a2a                             ← JSON-RPC 2.0
```

JSON-RPC methods (per A2A v1.0.0): `SendMessage`, `SendStreamingMessage`,
`GetTask`, `ListTasks`, `CancelTask`, `SubscribeToTask`, `GetExtendedAgentCard`.

See `06-protocols/a2a-implementation.md` for shapes.

### 4.3 MCP

```
POST /mcp/{agent_id}     ← Streamable HTTP (JSON-RPC); MCP-Session-Id header
GET  /mcp/{agent_id}     ← optional SSE listening channel
DELETE /mcp/{agent_id}   ← terminate session
```

MCP transport is **Streamable HTTP** (the deprecated SSE-only is not
supported). See `06-protocols/mcp-implementation.md`.

### 4.4 Task mode

```
POST /v1/tasks
   { agent_id, input, callback_url? }
   → { task_id, status_url, sse_url }

GET  /v1/tasks/{task_id}
   → Task

GET  /v1/tasks/{task_id}/events
   → SSE
```

Tasks persist to `runner_tasks` table; reaper cleans up after 24h
(configurable per workspace).

---

## 5. Multiplexing the three protocols

All three protocols ultimately invoke the same `RunnerService.invoke()`:

```python
@Singleton
class RunnerService:
    """Single execution entrypoint shared by openai_compat, a2a, mcp, tasks."""

    def __init__(
        self,
        loader: Inject[AgentLoader],
        bulkheads: Inject[BulkheadPool],
        streamer: Inject[StreamMultiplexer],
        tenant: Live[TenantContext],
    ) -> None: ...

    async def invoke(
        self,
        *,
        agent_id: AgentId,
        version_id: AgentVersionId | None,
        input_messages: list[Message],
        execution_mode: ExecutionMode,
        correlation_id: str,
    ) -> AsyncIterator[StreamChunk]:
        """
        Yields normalized StreamChunk objects. The protocol-adapter layer
        encodes them into SSE / JSON-RPC streaming / SSE-MCP / task events.
        """
        loaded = await self._loader.load(agent_id, version_id)
        async with self._bulkheads.acquire(agent_id):
            initial = AgentState(messages=input_messages, correlation_id=correlation_id)
            async for state_update in loaded.compiled.astream(initial, stream_mode="values"):
                yield self._streamer.encode(state_update)
```

`StreamChunk` is a normalised type; per-protocol adapters re-encode:

```python
@dataclass(frozen=True, slots=True)
class StreamChunk:
    kind: str          # "delta" | "tool_call" | "hitl_paused" | "final" | "error"
    data: dict
```

Adapters live in:
- `services/runner/src/runner/api/openai_compat.py`
- `services/runner/src/runner/api/a2a.py`
- `services/runner/src/runner/api/mcp.py`
- `services/runner/src/runner/api/tasks.py`

---

## 6. Bulkheads (per-agent semaphores)

```python
@Singleton
class BulkheadPool:
    """Per-agent concurrency cap to prevent one bad agent from starving the pod."""

    def __init__(self, settings: Inject[RunnerSettings]) -> None:
        self._caps = settings.per_agent_concurrency_default
        self._sems: dict[AgentId, asyncio.Semaphore] = {}
        self._lock: asyncio.Lock | None = None

    async def acquire(self, agent_id: AgentId) -> AsyncContextManager[None]:
        sem = await self._get_sem(agent_id)
        return _SemContext(sem)

    async def _get_sem(self, agent_id: AgentId) -> asyncio.Semaphore:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if agent_id not in self._sems:
                self._sems[agent_id] = asyncio.Semaphore(self._caps)
            return self._sems[agent_id]
```

---

## 7. HITL bridge

When `LangGraph.interrupt()` fires inside a node, runtime persists the
checkpoint via `AsyncPostgresSaver`. The runner detects the interrupt by
inspecting the streamed state:

```python
if state_update.get("__interrupt__"):
    await self._hitl_client.pause(
        checkpoint_id=state_update["__interrupt__"]["checkpoint_id"],
        agent_id=loaded.agent_id,
        node_id=state_update["__interrupt__"]["node_id"],
        payload=state_update["__interrupt__"]["payload"],
        timeout=state_update["__interrupt__"]["timeout_sec"],
        correlation_id=correlation_id,
    )
    yield StreamChunk("hitl_paused", {...})
```

Resume — the HITL gateway POSTs to `runner /resume/{checkpoint_id}` with the
decision. Runner re-enters `compiled.astream()` from the checkpoint; LangGraph
resolves the `interrupt()` call with the decision payload and continues.

```
POST /resume/{checkpoint_id}
   { decision: "approve" | "reject" | "modify", payload?: {...} }
   → { run_id, sse_url }     ← caller can re-attach to the stream
```

---

## 8. Errors

`runner.errors.RunnerError(BuilderCoreError)` with subclasses:

| Class | HTTP | Notes |
|---|---|---|
| `AgentNotFoundError` | 404 | unknown agent_id |
| `AgentVersionNotFoundError` | 404 | unknown version |
| `BulkheadFullError` | 429 | per-agent cap reached |
| `BootstrapFailedError` | 502 | credential-store unreachable |
| `LLMProviderError` | 502 | upstream LLM error |
| `BudgetExceededError` | 402 | budget interceptor blocked |
| `GuardrailViolationError` | 422 | input/output guardrail rejected |
| `HitlGatewayUnreachableError` | 502 | HITL pause failed |
| `CompiledGraphError` | 500 | LangGraph runtime error |

---

## 9. Observability

- Every invocation creates a parent span `gen_ai.invoke_agent` with attributes:
  - `gen_ai.agent.id` = `agent_id`
  - `gen_ai.agent.name` = `graph.name`
  - `gen_ai.workflow.name` = `workflow.{topology}`
  - `gen_ai.conversation.id` = correlation_id
  - `workspace.id` = tenant.workspace_id
- Each LLM call: `gen_ai.chat <model>` span (TelemetryInterceptor on
  `LLMProvider.acomplete`).
- Each tool call: `execute_tool <tool_name>` span.
- Counters: `gen_ai.client.token.usage` (with `gen_ai.system` attribute).
See `10-observability-and-budget.md` for full attribute table.

---

## 10. Tests

- Unit: `TestRunnerService` with stub `AgentLoader`, stub LLM via `@Alternative`.
- Integration: `tests/integration/test_run_endpoint.py` with testcontainers
  Postgres + a `MockOpenAIProvider` `@Alternative` registered. Runs a
  small graph end-to-end through `/v1/chat/completions` SSE.
- Contract: replays canonical A2A / MCP / OpenAI requests and asserts
  byte-level response shapes.
