# 06 — MCP Implementation

> Target: **MCP 2025-11-25** (https://modelcontextprotocol.io/specification/2025-11-25).
> Transport: **Streamable HTTP** (SSE-only is deprecated).
>
> We implement BOTH directions:
> - **Inbound (server)** — Runner exposes each agent as an MCP server, so
>   external MCP clients (Claude Desktop, Cursor, custom) can call the
>   agent's skills as tools.
> - **Outbound (client)** — Runner consumes external MCP servers (the
>   agent's `tools[]` in IR). Studio-api also runs an outbound client to
>   refresh the tool catalogue.

---

## 1. Inbound — runner as MCP server

```
POST   /mcp/{agent_id}            JSON-RPC; client sends Initialize, tools/list, tools/call
GET    /mcp/{agent_id}            optional SSE listening channel (server pushes notifications)
DELETE /mcp/{agent_id}            terminate session

Required headers:
  Mcp-Session-Id    (server-assigned at Initialize; client must echo)
  MCP-Protocol-Version: 2025-11-25
  Origin            (validated; reject unknown to prevent DNS rebinding)
  Authorization: Bearer <token>
```

### Initialize

```json
// → request
{
  "jsonrpc":"2.0","id":1,"method":"initialize",
  "params":{
    "protocolVersion":"2025-11-25",
    "capabilities":{ "tools":{}, "resources":{}, "prompts":{} },
    "clientInfo":{"name":"claude-desktop","version":"1.0.0"}
  }
}

// ← response (with header Mcp-Session-Id: 1868a90c…)
{
  "jsonrpc":"2.0","id":1,
  "result":{
    "protocolVersion":"2025-11-25",
    "capabilities":{ "tools":{}, "resources":{}, "prompts":{} },
    "serverInfo":{"name":"builder-runner","version":"v_a1b2c3..."}
  }
}
```

### tools/list

We map each agent skill to an MCP tool. For most agents this is a single
tool named after the skill; for multi-skill agents (declared in IR
`metadata.skill_id` per entry node) we expose multiple.

```json
// ← response
{
  "jsonrpc":"2.0","id":2,
  "result":{
    "tools":[
      {
        "name":"triage_email",
        "description":"Classifies an email into billing/tech/sales.",
        "inputSchema":{
          "type":"object",
          "required":["email_text"],
          "properties":{ "email_text":{"type":"string"} }
        }
      }
    ],
    "nextCursor":null
  }
}
```

### tools/call

```json
// → request
{ "jsonrpc":"2.0","id":3,"method":"tools/call",
  "params":{ "name":"triage_email",
              "arguments":{ "email_text":"My invoice is wrong" } } }

// ← response (single-shot if not streaming)
{ "jsonrpc":"2.0","id":3,
  "result":{
    "content":[{"type":"text","text":"{\"category\":\"billing\"}"}],
    "isError":false
  } }
```

If the request is streamed (Accept: text/event-stream), the server replies
with `Content-Type: text/event-stream`, sends progress notifications via
JSON-RPC `notifications/progress`, and ends with the final response on the
same SSE stream.

---

## 2. Outbound — runner as MCP client

Used by `ToolCallNode` in the IR and by `LlmNode` whose `tools[]` references
external MCP tools.

```python
# packages/mcp_client/src/mcp_client/session.py
@Singleton
class McpClientFactory:
    """Creates and caches McpSession per (server_id, agent_id)."""
    def __init__(
        self,
        transports: InjectInstances[AbstractMcpTransport],
        observability: Inject[Tracer],
    ) -> None: ...

    async def connect(self, server: McpServerConfig) -> McpSession: ...

class McpSession:
    """One active MCP session against an external server."""
    session_id: str | None
    protocol_version: str
    server_info: dict
    capabilities: dict

    async def initialize(self) -> None: ...
    async def list_tools(self, *, cursor: str | None = None) -> list[McpTool]: ...
    async def call_tool(self, name: str, arguments: dict) -> McpToolResult: ...
    async def close(self) -> None: ...
```

Transports:
- `StdioTransport` — `subprocess.create_subprocess_exec(command, ...)`,
  message framing per MCP stdio spec (newline-delimited JSON).
- `StreamableHttpTransport` — uses an `httpx.AsyncClient` with SSE support
  via `httpx-sse` for server-pushed notifications.

```python
# packages/mcp_client/src/mcp_client/transport/streamable_http.py
class StreamableHttpTransport(AbstractMcpTransport):
    """
    DESIGN: one transport instance per session
        ✅ Mcp-Session-Id is per-session — clean lifecycle
        ✅ httpx pooling done internally; we just delegate
        ❌ Reconnect needs to be in this class (Last-Event-ID)
    """

    async def open(self, settings: McpHttpSettings) -> None: ...
    async def request(self, msg: JsonRpcRequest) -> JsonRpcResponse | AsyncIterator[ServerEvent]: ...
    async def listen(self) -> AsyncIterator[ServerEvent]:
        # GET /mcp with Accept: text/event-stream; reconnect via Last-Event-ID
        ...
    async def close(self) -> None: ...
```

`Mcp-Session-Id` handling:
- Initialize response sets it (or HTTP header `MCP-Session-Id`).
- Echoed on every subsequent request.
- 404 from the server → start a new session (re-initialize).
- DELETE on `close()`.

---

## 3. Tool catalogue (studio-api side)

```
POST /v1/mcp-servers/{id}/refresh-catalog
   → connects (transport per server config), tools/list + resources/list + prompts/list,
     stores into mcp_tool_catalog table.
```

The Studio UI queries the catalogue when the user adds a `ToolCall` or `LLM`
node to know which tools are available.

---

## 4. Security warnings (per spec)

- Validate `Origin` header on Streamable HTTP. Reject if absent or not in
  the allow-list (workspace-level config).
- Bind to `127.0.0.1` for local stdio-equivalent deployments (not 0.0.0.0).
- Authentication: per-server config — API key, OAuth, or none.
- DNS-rebinding mitigation: the runner is exposed to the public internet
  with a strict origin whitelist per agent.

---

## 5. Authentication

For inbound MCP, the workspace API key authorises the call. The
`workspace_api_keys` table maps key → workspace; the runner verifies via
the same gateway used by the OpenAI-compat endpoint.

For outbound MCP, the credential-store stores `mcp_<server_id>_token` keys
referenced from the IR's `McpToolRef`.

---

## 6. providify wiring (client)

```python
# packages/mcp_client/src/mcp_client/transport/di.py
@Configuration
class McpTransportConfig:
    @Provider(qualifier=StdioTransport)
    def stdio(self) -> AbstractMcpTransport: ...
    @Provider(qualifier=StreamableHttpTransport)
    def http(self) -> AbstractMcpTransport: ...
    @Provider(singleton=True)
    def factory(self,
                stdio: Annotated[AbstractMcpTransport, InjectMeta(qualifier=StdioTransport)],
                http: Annotated[AbstractMcpTransport, InjectMeta(qualifier=StreamableHttpTransport)],
                ) -> McpClientFactory: ...
```

---

## 7. Tests

- Integration: a real MCP server via the official Python SDK
  (`mcp-server-everything`) in a testcontainer with stdio transport.
- Streamable-HTTP: spin up a small FastAPI test server that answers
  `tools/list` / `tools/call` and assert behaviour.

---

## 8. Notable spec consequences

- We do **not** implement the deprecated SSE-only transport; only stdio +
  Streamable HTTP. Older clients fall through the spec's backwards-compat
  "try POST initialize first; if 405, fall back to GET /sse" probe; we
  document we do not support pre-2025-03-26 clients.
- Session resumability via `Last-Event-ID` is implemented for inbound
  (so dropped reviewer connections to the runner's MCP endpoint can resume
  their progress notifications).
