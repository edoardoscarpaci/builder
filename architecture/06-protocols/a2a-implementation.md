# 06 — A2A Protocol Implementation

> Target: **A2A v1.0.0** (https://a2a-protocol.org/latest/specification/).
> Transport: HTTP + JSON-RPC 2.0; streaming via SSE.

---

## 1. Agent-card endpoint

Each agent in our platform exposes its card at:

```
https://runner.builder.example.com/a/{agent_id}/.well-known/agent-card.json
```

[ASSUMPTION] Path-based routing rather than per-agent subdomains. Subdomains
would be more "well-known"-spec-canonical but mean wildcard TLS + DNS automation.

### Card schema (our shape)

```json
{
  "schemaVersion": "1.0.0",
  "name": "support-triage",
  "description": "Triages incoming support emails into categories.",
  "url": "https://runner.builder.example.com/a/7b9d.../a2a",
  "provider": {
    "name": "ExampleCo",
    "url": "https://example.com"
  },
  "version": "v_a1b2c3d4e5f6",
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "extendedAgentCard": true,
    "skills": [
      {
        "id": "triage_email",
        "name": "Triage email",
        "description": "Classifies an email into billing/tech/sales.",
        "inputSchema": {
          "type": "object",
          "required": ["email_text"],
          "properties": { "email_text": { "type": "string" } }
        },
        "outputSchema": {
          "type": "object",
          "properties": { "category": { "enum": ["billing","tech","sales"] } }
        },
        "acceptedInputModes": ["text/plain","application/json"],
        "producedOutputModes": ["application/json"]
      }
    ]
  },
  "securitySchemes": {
    "apiKey": {
      "type": "apiKey",
      "in": "header",
      "name": "Authorization"
    }
  },
  "signature": null
}
```

The card is generated from the agent's IR by `a2a/server.py`:
- `name`, `description` ← from `metadata`
- `version` ← `agent_version_id`
- `skills[*]` ← derived from named entry-point nodes (we tag entry LLM nodes
  with `metadata.skill_id` to expose them as A2A skills; or default: one
  skill named after the agent)
- `inputSchema/outputSchema` ← from the entry-port type and exit-port type
- `signature` (A2A v0.3+) — populated when `agent_versions.signed_card_jwt`
  is set; otherwise null.

---

## 2. JSON-RPC endpoint

```
POST /a/{agent_id}/a2a
Content-Type: application/json
Accept: application/json | text/event-stream
Authorization: Bearer <api-key or oauth>
A2A-Version: 1.0.0
```

### Methods supported

| Method | Maps to runner internal |
|---|---|
| `SendMessage` | `RunnerService.invoke()` (non-stream) |
| `SendStreamingMessage` | `RunnerService.invoke()` (stream → SSE) |
| `GetTask` | `task_repo.get(task_id)` |
| `ListTasks` | `task_repo.list()` |
| `CancelTask` | `task_repo.cancel(task_id)` |
| `SubscribeToTask` | re-attach SSE stream to live task |
| `GetExtendedAgentCard` | studio-api.get_extended_card |

### `SendMessage` request

```json
{
  "jsonrpc": "2.0",
  "id": "rpc-1",
  "method": "SendMessage",
  "params": {
    "message": {
      "messageId": "msg-1",
      "contextId": "ctx-1",
      "role": "user",
      "parts": [
        { "kind": "text", "text": "I need a refund." }
      ],
      "metadata": {}
    }
  }
}
```

### `SendStreamingMessage` request — SSE response

`Accept: text/event-stream`. Server streams a sequence of:

```
event: status
data: { "kind":"TaskStatusUpdateEvent", "taskId":"t_1",
         "status": { "state":"WORKING", "timestamp":"...", "message": null } }

event: artifact
data: { "kind":"TaskArtifactUpdateEvent", "taskId":"t_1",
         "artifact": { "name":"reply", "parts":[{"kind":"text","text":"Hello "}] },
         "lastChunk": false, "append": true }

event: artifact
data: { ... "parts":[{"kind":"text","text":"there!"}], "lastChunk": true }

event: status
data: { "kind":"TaskStatusUpdateEvent", "taskId":"t_1",
         "status": { "state":"COMPLETED", "timestamp":"..." } }
```

### Task object shape

```json
{
  "id": "t_5e7f...",
  "contextId": "ctx-1",
  "status": {
    "state": "INPUT_REQUIRED",     // or SUBMITTED|WORKING|COMPLETED|FAILED|CANCELED|REJECTED|AUTH_REQUIRED
    "message": { "role":"agent","parts":[{"kind":"text","text":"Please confirm..."}] },
    "timestamp": "..."
  },
  "artifacts": [
    { "name":"reply","parts":[{"kind":"text","text":"..."}]}
  ],
  "history": [...],
  "metadata": {}
}
```

`INPUT_REQUIRED` is how we surface HITL: when the runner pauses, the A2A
adapter sets the task status to `INPUT_REQUIRED` with a message describing
the pending decision; the caller resumes by sending a new `SendMessage`
with the decision.

---

## 3. Mapping internal `StreamChunk` → A2A events

```python
# packages/a2a/src/a2a/streaming.py
def encode_chunk_to_a2a_event(chunk: StreamChunk, task_id: str) -> SseEvent:
    if chunk.kind == "delta":
        return SseEvent(event="artifact", data={
            "kind": "TaskArtifactUpdateEvent",
            "taskId": task_id,
            "artifact": {
                "name": chunk.data.get("artifact_name", "reply"),
                "parts": [{ "kind": "text", "text": chunk.data["text"] }],
            },
            "lastChunk": False,
            "append": True,
        })
    if chunk.kind == "tool_call":
        return SseEvent(event="status", data={
            "kind": "TaskStatusUpdateEvent",
            "taskId": task_id,
            "status": { "state": "WORKING", "timestamp": now_iso(), "message": None },
        })
    if chunk.kind == "hitl_paused":
        return SseEvent(event="status", data={
            "kind": "TaskStatusUpdateEvent",
            "taskId": task_id,
            "status": {
                "state": "INPUT_REQUIRED",
                "timestamp": now_iso(),
                "message": {
                    "role": "agent",
                    "parts": [{ "kind": "text", "text": chunk.data["instruction"] }],
                },
            },
        })
    if chunk.kind == "final":
        return SseEvent(event="status", data={
            "kind": "TaskStatusUpdateEvent",
            "taskId": task_id,
            "status": { "state": "COMPLETED", "timestamp": now_iso() },
        })
    if chunk.kind == "error":
        return SseEvent(event="status", data={
            "kind": "TaskStatusUpdateEvent",
            "taskId": task_id,
            "status": {
                "state": "FAILED", "timestamp": now_iso(),
                "message": { "role":"agent","parts":[{"kind":"text","text": chunk.data["message"]}]},
            },
        })
```

---

## 4. Authentication

`securitySchemes` declared in the agent card. The runner requires an
`Authorization: Bearer <api-key>` matching a workspace's issued API key
(`workspace_api_keys` table). For OAuth2-protected agents (premium tier),
the `oauth2` scheme is declared; runner validates JWT via the
configured introspection endpoint.

---

## 5. Outbound A2A client

When an internal agent has a `SubgraphNode(invocation_mode=a2a)`, the
runner uses the `A2AClient` from `packages/a2a/src/a2a/client.py`:

```python
class A2AClient:
    async def send_streaming(self, agent_url: str, message: A2AMessage,
                             auth: AuthCreds) -> AsyncIterator[A2AEvent]: ...
```

Discovery: `GET {agent_url}/.well-known/agent-card.json` → cache.

---

## 6. Spec-driven type modules

```python
# packages/a2a/src/a2a/types/agent_card.py
from __future__ import annotations
from dataclasses import dataclass, field

@dataclass(frozen=True, slots=True)
class AgentCardSkill:
    id: str
    name: str
    description: str
    inputSchema: dict
    outputSchema: dict
    acceptedInputModes: tuple[str, ...]
    producedOutputModes: tuple[str, ...]

@dataclass(frozen=True, slots=True)
class AgentCardCapabilities:
    streaming: bool
    pushNotifications: bool
    extendedAgentCard: bool
    skills: tuple[AgentCardSkill, ...]

@dataclass(frozen=True, slots=True)
class AgentCard:
    schemaVersion: str
    name: str
    description: str
    url: str
    version: str
    provider: dict
    capabilities: AgentCardCapabilities
    securitySchemes: dict
    signature: str | None = None
```

---

## 7. Tests

- Contract tests using fixtures from the official A2A SDK test corpus.
- Round-trip: `IR → AgentCard → JSON → AgentCard` byte-equal.
- SSE: assert each `event:` and `data:` shape against frozen golden files.

---

## 8. Notable spec constraints

- A2A requires `messageId` to be unique per `contextId` — we generate UUIDv7.
- `Task.status.timestamp` must be RFC 3339 with milliseconds — use
  `datetime.now(UTC).isoformat(timespec="milliseconds")`.
- Cancellation: `CancelTask` must succeed even if task is already terminal;
  return current status without changing state.
