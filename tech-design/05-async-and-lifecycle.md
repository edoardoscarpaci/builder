# 05 — Async, Concurrency & Lifecycle

> **Purpose:** Pin down the async-Python and lifecycle rules every
> package must follow. These rules are not optional — they're how we
> avoid the three most common production failures in async Python:
>
> 1. Event-loop-not-running errors from locks created at import time.
> 2. Silent task failures from unawaited coroutines.
> 3. Stale-state bugs from a `@Singleton` capturing a request-scoped
>    dependency.

---

## 1. The `asyncio.Lock` rule

Locks are **never** created at module level or in `__init__`. They are
created lazily on first use inside an `async def` method, which is
guaranteed to be inside a running event loop.

```python
# ❌ WRONG — raises RuntimeError on Python 3.10+
class TokenCache:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()       # No event loop yet!

# ✅ CORRECT — lazy creation
class TokenCache:
    def __init__(self) -> None:
        self._lock: asyncio.Lock | None = None

    async def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def get(self, key: str) -> Token:
        lock = await self._get_lock()
        async with lock:
            ...
```

This applies equally to `asyncio.Semaphore`, `asyncio.Event`,
`asyncio.Queue`. **All** asyncio primitives are created lazily.

### Why this hurts especially in our codebase

providify constructs `@Singleton` instances during
`container.awarm_up()`, which **does** run inside an event loop. So
strictly speaking, eager `asyncio.Lock()` would work for our
singletons. But:
- It would break for unit tests that construct objects outside an
  event loop.
- It would break if we ever migrate a singleton to dependent scope.
- The lazy pattern is uniform — fewer rules to remember.

So we keep the rule for everyone.

---

## 2. The "always await" rule

Every `async def` returns a coroutine. An unawaited coroutine is a
silent bug — its side effects never run, its exceptions never raise.

```python
# ❌ WRONG — coroutine discarded
def schedule_cleanup(self) -> None:
    self._cleanup()                       # never runs

# ✅ CORRECT — fire-and-forget via create_task with retention
def schedule_cleanup(self) -> None:
    task = asyncio.create_task(self._cleanup())
    self._tasks.add(task)
    task.add_done_callback(self._tasks.discard)
```

### Enable asyncio debug mode in dev

```bash
PYTHONASYNCIODEBUG=1 uv run pytest
```

This catches "coroutine was never awaited" warnings at runtime. CI
runs with this flag set; warnings become test failures.

---

## 3. Background tasks pattern

A class that owns long-running tasks (heartbeat loops, sweeper jobs,
NATS subscribers) follows this pattern:

```python
@Singleton
class HeartbeatPublisher:
    def __init__(self, publisher: Inject[AbstractEventPublisher]) -> None:
        self._publisher = publisher
        self._tasks: set[asyncio.Task] = set()
        self._stopping = False

    @PostConstruct
    async def start(self) -> None:
        task = asyncio.create_task(self._loop(), name="HeartbeatPublisher._loop")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @PreDestroy
    async def stop(self) -> None:
        self._stopping = True
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _loop(self) -> None:
        try:
            while not self._stopping:
                try:
                    await self._publisher.publish(Topic.REGISTRY_HEARTBEAT, ...)
                except Exception:
                    _logger.exception("heartbeat publish failed")
                await asyncio.sleep(15)
        except asyncio.CancelledError:
            pass
```

Rules:
- Tasks live in a `set[asyncio.Task]` instance attribute (not module-
  level) so they can be cancelled per instance.
- `name=` on `create_task` shows up in debugger / aiomonitor.
- The loop swallows non-cancellation exceptions (don't kill the
  whole loop on one publish failure).
- `_stopping` is a defensive idempotency flag for cancel().

---

## 4. Scope safety — the `Live[T]` rule

A `@Singleton` (or any wider-than-the-dep scope) **must** wrap any
narrower-scoped dependency in `Live[T]` (or use `Instance[T]`).
providify's validator rejects violators with `LiveInjectionRequiredError`.

```python
# ❌ Stale forever — captures one TenantContext at construction
@Singleton
class AgentService:
    def __init__(self, tenant: TenantContext) -> None:
        self._tenant = tenant

# ✅ Re-resolves on every access
@Singleton
class AgentService:
    def __init__(self, tenant: Live[TenantContext]) -> None:
        self._tenant = tenant

    async def list_agents(self) -> list[Agent]:
        ctx = await self._tenant.aget()
        return await self._repo.list(workspace_id=ctx.workspace_id)
```

### Class-level `Live[T]` works too

```python
@Singleton
class AgentService:
    _tenant: Live[TenantContext]   # set after __init__ via providify
    repo:   Inject[AgentRepository]
```

### When to prefer `Instance[T]` over `Live[T]`

Use `Instance[T]` when the qualifier is decided **at call time**,
not at injection time:

```python
@Singleton
class LlmRouter:
    def __init__(self, providers: Instance[AbstractLLMProvider]) -> None:
        self._providers = providers

    async def route(self, vendor: str, messages: list[Message]) -> CompletionResult:
        # Qualifier chosen at runtime
        provider = await self._providers.aget(qualifier=_qualifier_for(vendor))
        return await provider.acomplete(messages)
```

`Live[T]` is for "always re-resolve the same binding" (tenant context,
request id). `Instance[T]` is for "I'll pick a different binding each
call" (the LLM router selecting between OpenAI / Anthropic / Ollama).

---

## 5. Per-request scope — the `@RequestScoped` lifecycle

Every API request opens a `container.arequest()` scope. Inside this
scope, `@RequestScoped` instances are cached; on exit, their
`@PreDestroy` runs.

```python
# packages/auth/src/auth/middleware.py
@app.middleware("http")
async def tenant_middleware(request: Request, call_next):
    container: DIContainer = request.app.state.container
    auth = container.get(AbstractAuthProvider)
    token = _extract_bearer(request)
    subject = await auth.verify_token(token)
    ctx = TenantContext(
        workspace_id=subject.workspace_id,
        user_id=subject.user_id,
        region=subject.region,
        plan=load_plan(subject.workspace_id),
        rbac_roles=subject.roles,
    )
    async with container.arequest():            # opens scope
        container.set_scoped(TenantContext, ctx)
        response = await call_next(request)     # handler runs here
    return response
                                                # scope closes here:
                                                # @RequestScoped @PreDestroy hooks fire
```

### What lives at request scope

| Class | Scope | Reason |
|---|---|---|
| `TenantContext` | `@RequestScoped` (set via `set_scoped`) | One per request; tenant identity |
| `AsyncSession` (SQLAlchemy) | `@RequestScoped` | One DB session per request |
| `AuthzContext` (cache for Q43) | `@RequestScoped` | Memoize authz checks within a request |
| `BudgetCounter` (per-request usage tally) | `@RequestScoped` | Aggregate cost per request |
| `TraceContext` (span ids) | `@RequestScoped` | Correlation across calls in this request |
| `AuditBuffer` | `@RequestScoped` | Collect audit rows; flush at scope exit |

### What lives at session scope

`@SessionScoped` is keyed by `session_id` (chatbot session). Lives
across many requests for the same conversation:

| Class | Scope | Reason |
|---|---|---|
| `ConversationMemoryView` | `@SessionScoped` | Cached memory recall per session |
| `ChatStreamState` | `@SessionScoped` | Streaming-state machine per session |

### Closing scopes

- `@RequestScoped` scope closes at the end of the FastAPI middleware
  `async with`. Sync `@PreDestroy` fires; async `@PreDestroy` is
  awaited.
- `@SessionScoped` scope is opened explicitly via
  `container.asession(session_id)`. Must be paired with explicit
  `invalidate_session(session_id)` on conversation end (or TTL-based
  cleanup).

---

## 6. Lifespan — the service startup/shutdown contract

Every service uses the same lifespan template:

```python
# services/<svc>/src/<svc>/lifespan.py
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from providify import DIContainer

from <svc>.di import <ServiceName>Config


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Startup: build container, install root config, scan, warm up, set on app.state.
    Shutdown: ashutdown() — runs every singleton's @PreDestroy in reverse order.
    """
    container = DIContainer()
    await container.ainstall(<ServiceName>Config)
    container.scan("<svc>", recursive=True)
    await container.awarm_up()                       # fail fast on bad wiring
    app.state.container = container
    try:
        yield
    finally:
        await container.ashutdown()
```

### Startup order (per `02-di-wiring-map.md` §8)

```
1. Settings layer       (frozen pydantic-settings)
2. Infra layer         (KMS, secrets, object store, persistence, messaging, observability)
3. Domain layer        (auth, authz, audit, budget, llm_gateway, …, runner_core, a2a, …)
4. Background tasks    (heartbeats, sweepers — created in @PostConstruct)
```

### Shutdown order (reverse)

```
1. Background tasks    (cancel + await)
2. Domain singletons   (close pools, flush buffers)
3. Infra singletons    (drain NATS, close DB, flush OTel exporter)
4. Settings layer      (no-op; just typed records)
```

### Drain semantics for NATS publishers

```python
@PreDestroy
async def close(self) -> None:
    if self._nc is not None:
        await self._nc.drain()    # flushes pending publishes; resolves once done
```

`drain()` is preferred over `close()` because it lets in-flight
messages through (preventing data loss on shutdown).

---

## 7. Streaming responses

Streaming is the dominant pattern for chat completions (`SSE`) and
HITL events (`WebSocket`). Rules:

### SSE generator pattern

```python
# packages/openai_compat/src/openai_compat/router.py
async def stream_response(
    request: ChatCompletionRequest,
) -> AsyncIterator[ChatCompletionChunk]:
    """
    Yields SSE-format chunks. The `async for` consumes the LLM stream and
    converts each StreamChunk to OpenAI ChatCompletionChunk.
    """
    async for chunk in provider.astream(request.messages, ...):
        yield ChatCompletionChunk(
            id=request.id,
            choices=[Choice(delta=Delta(content=chunk.delta), index=0)],
        )
```

The FastAPI route returns `StreamingResponse`:

```python
@router.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    if request.stream:
        return StreamingResponse(
            _sse_format(stream_response(request)),
            media_type="text/event-stream",
        )
    else:
        return await _collect(stream_response(request))
```

### Cancellation propagation

If the client disconnects mid-stream, FastAPI's `StreamingResponse`
cancels the generator. This bubbles through `astream()` as
`asyncio.CancelledError`. Provider implementations must propagate it:

```python
# packages/llm_gateway/src/llm_gateway/impl/openai.py
async def astream(self, messages, **kwargs):
    response = await self._client.chat.completions.create(
        messages=[m.model_dump() for m in messages], stream=True, **kwargs)
    try:
        async for chunk in response:
            yield self._to_stream_chunk(chunk)
    except asyncio.CancelledError:
        # Client disconnected; tell the vendor to stop streaming
        await response.aclose()
        raise
```

The downstream `BudgetInterceptor` and `DatasetCaptureLLMDecorator`
both use `async for ... finally:` patterns so they see the
`CancelledError` and account for the partial stream.

---

## 8. The "no work in `__init__`" rule

`__init__` is sync. It cannot:
- Open network connections.
- Acquire async locks.
- Read from disk via `aiofiles`.
- Make HTTP calls.

If you need any of these at startup, do them in `@PostConstruct`:

```python
@Singleton
class VaultClient:
    def __init__(self, settings: Inject[VaultSettings]) -> None:
        self._settings = settings
        self._client: hvac.Client | None = None

    @PostConstruct
    async def connect(self) -> None:
        self._client = hvac.Client(url=self._settings.url, token=self._settings.token)
        if not await self._authenticated():
            raise SecretsStoreUnavailable("Vault auth failed at startup")
```

`__init__` accepts injected dependencies and stores them. That's it.

---

## 9. Locking strategies

### Per-key locks (lazy dict of locks)

Use when you want serialized access per key (e.g., per-credential
read, per-agent_version_id load):

```python
class AgentLoader:
    def __init__(self) -> None:
        self._cache: LRUCache[str, CompiledAgent] = LRUCache(maxsize=128)
        self._locks: dict[str, asyncio.Lock] = {}
        self._locks_meta: asyncio.Lock | None = None

    async def _get_key_lock(self, key: str) -> asyncio.Lock:
        if self._locks_meta is None:
            self._locks_meta = asyncio.Lock()
        async with self._locks_meta:
            if key not in self._locks:
                self._locks[key] = asyncio.Lock()
            return self._locks[key]

    async def load(self, agent_version_id: str) -> CompiledAgent:
        cached = self._cache.get(agent_version_id)
        if cached is not None:
            return cached
        lock = await self._get_key_lock(agent_version_id)
        async with lock:
            cached = self._cache.get(agent_version_id)   # double-check
            if cached is not None:
                return cached
            cached = await self._fetch_and_compile(agent_version_id)
            self._cache[agent_version_id] = cached
            return cached
```

The "double-check after acquiring lock" prevents thundering-herd when
many concurrent requests miss the cache for the same key.

### Bulkheads (semaphores) — see CODING_STANDARD §11

Created lazily, scoped per agent_version_id:

```python
class BulkheadRegistry:
    def __init__(self) -> None:
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self._meta: asyncio.Lock | None = None

    async def acquire(self, key: str, max_concurrent: int) -> asyncio.Semaphore:
        if self._meta is None:
            self._meta = asyncio.Lock()
        async with self._meta:
            if key not in self._semaphores:
                self._semaphores[key] = asyncio.Semaphore(max_concurrent)
            return self._semaphores[key]
```

---

## 10. Async generators — closing matters

Async generators **must** be closed when the consumer stops early.
Otherwise resources leak (open HTTP connections, vendor SDKs holding
sockets):

```python
# ❌ leaks if the consumer breaks early
async def consume(stream):
    async for chunk in stream:
        if some_condition(chunk):
            return     # generator never closed

# ✅ explicit close via aclosing()
from contextlib import aclosing

async def consume(stream):
    async with aclosing(stream) as s:
        async for chunk in s:
            if some_condition(chunk):
                return
```

The `aclosing()` context manager is in `contextlib` since Python 3.10.
Use it whenever you might break out of an `async for` early.

---

## 11. The deadlock-detection rule

When a class has multiple async methods that take locks, **always
acquire locks in the same order**:

```python
class BalancedAccount:
    def __init__(self) -> None:
        self._lock_a: asyncio.Lock | None = None
        self._lock_b: asyncio.Lock | None = None

    # ✅ both methods acquire A then B
    async def transfer_a_to_b(self) -> None:
        async with await self._get_lock_a():
            async with await self._get_lock_b():
                ...

    async def transfer_b_to_a(self) -> None:
        async with await self._get_lock_a():       # NOT B then A
            async with await self._get_lock_b():
                ...
```

Lock ordering is documented in the class docstring under `Async safety:`.

---

## 12. Cancellation-safe code

`asyncio.CancelledError` is special — it must propagate so the event
loop can cancel cleanly. **Never** catch it without re-raising:

```python
# ❌ swallows cancellation
try:
    await something()
except Exception:
    log_and_continue()

# ✅ explicit re-raise of CancelledError
try:
    await something()
except asyncio.CancelledError:
    raise
except Exception:
    log_and_continue()
```

The standard pattern in our codebase: use `try`/`except Exception`
which **does not** catch `CancelledError` in Python 3.8+. But if you
write `except BaseException`, you must explicitly re-raise.

---

## 13. The `@Disposes` pattern

For resources produced by `@Provider` factories, use `@Disposes`
inside a `@Configuration` to define teardown:

```python
@Configuration
class PersistenceConfig:
    @Provider(scope=Scope.SINGLETON)
    async def engine(self, settings: Inject[PersistenceSettings]) -> AsyncEngine:
        return create_async_engine(settings.url, pool_size=settings.pool_size)

    @Disposes(AsyncEngine)
    async def dispose_engine(self, engine: AsyncEngine) -> None:
        await engine.dispose()
```

`@Disposes` runs during `container.ashutdown()` for cached singletons.
It receives the resolved instance.

---

## 14. The `@PreDestroy` ordering trap

Singletons are destroyed in **reverse-construction** order. If A
depends on B (A constructed after B), A is destroyed first. **A's
`@PreDestroy` may still call B's methods**, but A must not call B
after B's `@PreDestroy` has run.

In practice this means: don't have a singleton call into a different
singleton from inside `@PreDestroy`. If you must, use
`asyncio.shield()` to keep the call from being cancelled:

```python
@PreDestroy
async def flush(self) -> None:
    try:
        await asyncio.shield(self._publisher.publish(...))
    except (PublishFailed, asyncio.CancelledError):
        pass
```

---

## 15. Test patterns

### Avoiding real sleep

Tests **never** call `asyncio.sleep` with non-trivial delays. Inject a
clock:

```python
class Clock(Protocol):
    def now(self) -> datetime: ...

class FakeClock:
    def __init__(self, start: datetime) -> None:
        self._t = start
    def now(self) -> datetime:
        return self._t
    def advance(self, delta: timedelta) -> None:
        self._t += delta
```

Inject `Clock` into anything that reads time. In tests, use
`FakeClock`; in production, the real `SystemClock` (provider-bound).

### Awaiting tasks before assertions

```python
async def test_heartbeat_publishes(container, fake_publisher):
    hb = container.get(HeartbeatPublisher)
    await hb.start()
    await asyncio.sleep(0)              # let the loop tick once
    await hb.stop()                     # cleanly cancel
    assert len(fake_publisher.calls) >= 1
```

`await asyncio.sleep(0)` yields to the loop without delay — useful
to let scheduled tasks make progress.

---

## 16. Cheat sheet

| Need | Do this |
|---|---|
| Create a lock / semaphore / event | Lazily inside an async method, never in `__init__` |
| Background loop | `@PostConstruct` creates `Task`, `@PreDestroy` cancels |
| Inject narrow scope into wide | `Live[T]` |
| Inject many bindings | `InjectInstances[T]` |
| Pick binding at runtime | `Instance[T]` |
| Wait for many tasks | `asyncio.gather(*tasks, return_exceptions=True)` |
| Time-bounded work | `asyncio.wait_for(coro, timeout=N)` raises `TimeoutError` |
| Stop a stream early | `async with aclosing(stream) as s:` |
| Open a per-request scope | `async with container.arequest():` |
| Inject the active tenant | `tenant: Live[TenantContext]` |
| Cancel-safe error swallow | catch `Exception`, not `BaseException` |
| Per-key serialization | dict-of-asyncio.Lock with double-check |
| Resource teardown for `@Provider` | `@Disposes(<Type>)` in a `@Configuration` |
