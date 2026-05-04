# 05 — Registry

> Tracks live runners, aggregates A2A agent cards (cross-workspace
> directory), and powers the topology view.

---

## 1. Process

```
registry on :8086
├── /v1/runners                 ← list known runners
├── /v1/runners/{id}/heartbeat  ← (push) runner heartbeats — also via NATS
├── /v1/agent-cards             ← aggregated A2A discovery feed
└── /v1/topology                ← dependency graph between agents
```

---

## 2. Schema

```sql
CREATE TABLE runner_registrations (
    runner_id      uuid PRIMARY KEY,
    pod_name       text,
    region         text NOT NULL,
    plan_tier      text NOT NULL,
    workspace_id   uuid,                 -- NULL = shared pool
    advertised_url text NOT NULL,
    last_heartbeat timestamptz NOT NULL,
    loaded_agents  jsonb NOT NULL,       -- [{ agent_id, version_id }, ...]
    capabilities   jsonb NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_runner_workspace ON runner_registrations(workspace_id);
CREATE INDEX idx_runner_region    ON runner_registrations(region);
CREATE INDEX idx_runner_alive     ON runner_registrations(last_heartbeat);

CREATE TABLE agent_card_cache (
    agent_id       uuid PRIMARY KEY,
    workspace_id   uuid NOT NULL,
    card_json      jsonb NOT NULL,
    sig            text,                  -- A2A v0.3+ signed card
    refreshed_at   timestamptz NOT NULL,
    runner_id      uuid REFERENCES runner_registrations(runner_id) ON DELETE SET NULL
);
```

---

## 3. Heartbeat

Runners push to NATS subject `registry.heartbeat` every 15 s. Registry
subscriber upserts `runner_registrations`. Stale rows (no heartbeat for
60 s) are pruned by a sweeper.

---

## 4. Agent-card aggregation

When a runner loads an agent, it pushes the agent card to NATS subject
`registry.agent_cards`. Registry stores in `agent_card_cache`.

`GET /v1/agent-cards?workspace_id=&label=` lists discoverable cards
(filtered by RBAC — viewer can only see cards in their workspaces).

---

## 5. Topology

`GET /v1/topology?workspace_id=…` walks `agent_versions.ir.subgraph_refs`
and produces a directed graph of "agent A invokes agent B" relationships
(internal SubgraphNode + external A2A SubgraphNode). Useful for the
"impact of changing agent X" view.

---

## 6. providify wiring

```python
@Configuration
class RegistryConfig:
    def __init__(self, persistence, messaging, observability): ...

@Singleton
class HeartbeatService:
    @PostConstruct
    async def subscribe(self) -> None:
        await self._sub.subscribe("registry.heartbeat", self._on_heartbeat)
        await self._sub.subscribe("registry.agent_cards", self._on_card)

    async def _on_heartbeat(self, msg: RunnerHeartbeat) -> None:
        await self._repo.upsert(msg)
```

---

## 7. Errors

Standard `RegistryError(BuilderCoreError)` hierarchy.
