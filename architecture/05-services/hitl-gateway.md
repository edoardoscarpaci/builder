# 05 — HITL Gateway

> Owns the human-in-the-loop state machine. Persists checkpoints, fans out
> assignments to reviewers via WebSocket, applies decisions, and triggers
> the runner to resume.

---

## 1. Process

```
hitl-gateway on :8088
├── REST  /v1/checkpoints              ← runner pushes pause requests here
│        /v1/checkpoints/{id}          ← reviewer GET (with assignment ack)
│        /v1/checkpoints/{id}/decision ← reviewer POSTs approve/reject/modify
│        /v1/checkpoints/{id}/timeout  ← internal: timeout reaper triggers
├── WS   /ws/hitl                      ← reviewers connect, receive assignments
└── Background tasks
     ├── TTL reaper (scans for expired checkpoints; applies timeoutAction)
     └── Heartbeat to registry
```

---

## 2. State machine

```
   ┌──────────────────┐  pushed by runner
   ▼                  │
PENDING ─assign──▶ ASSIGNED ─decide──▶ DECIDED ─resume_ack──▶ RESUMED
   │                  │
   │ timeout          │ timeout
   ▼                  ▼
TIMED_OUT ───apply timeoutAction───▶ RESUMED
```

States are persisted in `hitl_checkpoints` (DDL in `07-data/postgres-schema.sql`).
Transitions emit NATS events on `hitl.events.*`.

---

## 3. REST endpoints

### Pause (runner-facing)

```
POST /v1/checkpoints                 mTLS only — runner SVID
{
  "checkpoint_id": "cp_...",
  "agent_id": "...",
  "agent_version_id": "...",
  "node_id": "human-review",
  "workspace_id": "...",
  "instruction": "Confirm escalation",
  "payload": {...},                   ← what to show the human
  "timeout_sec": 600,
  "timeout_action": { "kind": "node", "node": "__end__" },
  "assignee_strategy": "any_reviewer",
  "assignee_user_id": null,
  "allowed_actions": ["approve","reject","modify"],
  "callback_url": "http://runner-…/resume/cp_...",
  "correlation_id": "..."
}
→ 202 Accepted    { "expires_at": "..." }
```

### Reviewer (studio-facing)

```
GET  /v1/checkpoints?status=assigned&workspace_id=…  ← list my pending tasks
GET  /v1/checkpoints/{id}                            ← detail (instruction, payload, allowed_actions)

POST /v1/checkpoints/{id}/decision
{
  "decision": "approve" | "reject" | "modify",
  "payload": {...}                ← optional, only when modify
}
→ 200 OK
```

---

## 4. WebSocket — `/ws/hitl`

Connect with `Sec-WebSocket-Protocol: bearer.<jwt>`.

Subscription:
```json
{ "type": "subscribe", "filter": { "workspace_ids": ["..."] } }
```

Server → Client messages:

| `type` | `data` |
|---|---|
| `assignment` | `{ checkpoint_id, agent_name, instruction, payload, timeout_sec, expires_at, allowed_actions }` |
| `decided` | `{ checkpoint_id, decided_by_user_id, decision, ts }` |
| `revoked` | `{ checkpoint_id, reason }` (e.g., timeout, peer decided first) |
| `heartbeat` | `{ ts }` (every 30 s; clients reply with pong) |

Client → Server:

| `type` | `data` |
|---|---|
| `subscribe` | filter |
| `ack` | `{ checkpoint_id }` (i'm taking it; reduce broadcast count) |
| `pong` | `{}` |

---

## 5. Assignment strategy

```python
@Singleton
class AssignmentService:
    """
    DESIGN: strategies as @Component qualifiers
        ✅ Adding a new strategy = adding a class; no enum to update
        ❌ Strategy choice happens server-side; users can't compose them
    """

    def __init__(
        self,
        strategies: InjectInstances[AbstractAssignmentStrategy],
    ) -> None:
        self._by_kind = {s.kind: s for s in strategies}

    async def assign(self, checkpoint: HitlCheckpoint) -> list[UserId]:
        return await self._by_kind[checkpoint.assignee_strategy].select(checkpoint)
```

Strategies:
- `AnyReviewerStrategy`: broadcast to all `reviewer`-role users in workspace
- `UserIdStrategy`: single specified user
- `RoundRobinStrategy`: per-workspace counter in Redis

---

## 6. Decision application + resume

```python
@Singleton
class DecisionService:
    async def apply(self, checkpoint_id: CheckpointId, decision: Decision) -> None:
        async with self._tx.begin():
            cp = await self._repo.lock(checkpoint_id)         # SELECT FOR UPDATE
            if cp.status != "ASSIGNED":
                raise InvalidStateTransition(cp.status, "DECIDED")
            await self._repo.update(cp, status="DECIDED", decision=decision)

        # POST to runner callback
        try:
            await self._runner_client.resume(cp.callback_url, decision)
            await self._repo.update(cp, status="RESUMED")
        except RunnerUnreachableError:
            # Runner moved or restarted; resume must be retried by sweeper
            _logger.warning("runner unreachable; resume queued for retry")
        await self._events.publish("hitl.events.decision_received", ...)
```

---

## 7. TTL reaper

```python
@Singleton
class TtlReaper:
    """
    Periodic task that finds expired checkpoints and applies their
    timeout_action.

    DESIGN: persistent timeouts vs in-process timers
        ✅ Survives gateway pod restarts
        ❌ Granularity ~30 s — long enough for users to notice but small
           enough to not delay flows significantly
    """

    @PostConstruct
    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())
        self._tasks: set[asyncio.Task] = {self._task}
        self._task.add_done_callback(self._tasks.discard)

    async def _loop(self) -> None:
        while True:
            try:
                expired = await self._repo.find_expired(limit=200)
                for cp in expired:
                    await self._apply_timeout(cp)
            except Exception:
                _logger.exception("ttl reaper iteration failed; continuing")
            await asyncio.sleep(self._settings.reap_interval_sec)

    async def _apply_timeout(self, cp: HitlCheckpoint) -> None:
        action = cp.timeout_action
        if action.kind == "fail":
            decision = Decision(decision="timeout_fail")
        elif action.kind == "node":
            decision = Decision(decision="timeout_route", payload={"target_node": action.node})
        elif action.kind == "agent":
            decision = Decision(decision="timeout_invoke_agent", payload={"agent_id": str(action.agent)})
        await self._decision.apply(cp.checkpoint_id, decision)
```

---

## 8. providify wiring

```python
# services/hitl-gateway/src/hitl_gateway/di.py
@Configuration
class HitlConfig:
    def __init__(
        self,
        observability, persistence, messaging, observability,
    ): ...

@Singleton
class WsHub:
    """Maintains active connections, broadcasts assignments."""

    def __init__(self, tenant: Live[TenantContext]) -> None: ...
    @PostConstruct
    async def start(self) -> None: ...
    async def broadcast(self, workspace_id: WorkspaceId, msg: dict) -> None: ...
```

---

## 9. Errors

`hitl.errors.HitlError(BuilderCoreError)`:

| Class | HTTP |
|---|---|
| `CheckpointNotFoundError` | 404 |
| `InvalidStateTransition` | 409 |
| `RunnerUnreachableError` | 502 |
| `AssignmentFailedError` | 500 |

---

## 10. Tests

- Unit: state-machine transition matrix tests.
- Integration: full pause → assign → decide → resume against testcontainers
  Postgres + Redis, with a stub runner that records resume calls.
- WS: pytest-websocket-style fixture asserts assignment delivery.
