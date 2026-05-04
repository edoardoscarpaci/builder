# 06 — OpenAI-Compatible Chat Completions

> Endpoint: `POST /v1/chat/completions`. Drop-in compatible with the OpenAI
> Chat Completions API so existing OpenAI SDKs/clients can call our agents
> by setting `OPENAI_BASE_URL=https://runner.builder.example.com/v1`.

---

## 1. Endpoint shape

```
POST /v1/chat/completions
Authorization: Bearer <workspace-api-key>
X-Builder-Agent: <agent_id>            ← required: which of our agents to invoke
X-Builder-Version: <version_id>        ← optional: pin a version
Content-Type: application/json
Accept: application/json | text/event-stream
```

### Request body

```json
{
  "model": "builder/<agent_id>",       // we accept this OR the X-Builder-Agent header
  "messages": [
    { "role":"system","content":"..."},      // optional override of agent's system prompt
    { "role":"user","content":"Hello" },
    { "role":"assistant","content":"Hi!" },
    { "role":"tool","tool_call_id":"call_1","content":"{\"result\":42}" }
  ],
  "stream": true,
  "temperature": 0.0,                  // forwarded as override to the LLM node
  "max_tokens": 1024,
  "tools": [...],                       // optional: client-supplied tools (forwarded as constraint)
  "tool_choice": "auto",
  "user": "<end-user-id>",             // forwarded as conversation.id attribute
  "metadata": { "correlation_id":"..." }
}
```

### Non-streaming response (`stream:false`)

```json
{
  "id":"chatcmpl-abc",
  "object":"chat.completion",
  "created":1735000000,
  "model":"builder/<agent_id>",
  "choices":[
    {
      "index":0,
      "message":{
        "role":"assistant",
        "content":"Hello there!",
        "tool_calls":[
          {
            "id":"call_xyz",
            "type":"function",
            "function":{ "name":"triage", "arguments":"{\"category\":\"billing\"}" }
          }
        ]
      },
      "finish_reason":"tool_calls"
    }
  ],
  "usage":{ "prompt_tokens":120, "completion_tokens":34, "total_tokens":154 }
}
```

### Streaming response (`stream:true`)

`Content-Type: text/event-stream`. Each chunk:

```
data: {"id":"chatcmpl-abc","object":"chat.completion.chunk","created":1735000000,
        "model":"builder/<agent_id>",
        "choices":[{"index":0,"delta":{"role":"assistant","content":"Hello"},"finish_reason":null}]}

data: {"id":"chatcmpl-abc","object":"chat.completion.chunk","created":1735000000,
        "model":"builder/<agent_id>",
        "choices":[{"index":0,"delta":{"content":" there!"},"finish_reason":null}]}

data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{},"finish_reason":"stop"}],
        "usage":{"prompt_tokens":120,"completion_tokens":34,"total_tokens":154}}

data: [DONE]
```

Tool-call streaming format:

```
data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{
            "tool_calls":[{"index":0,"id":"call_xyz","type":"function",
                           "function":{"name":"triage","arguments":""}}]
        },"finish_reason":null}]}

data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{
            "tool_calls":[{"index":0,"function":{"arguments":"{\"category"}}]
        },"finish_reason":null}]}

data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{
            "tool_calls":[{"index":0,"function":{"arguments":"\":\"billing\"}"}}]
        },"finish_reason":null}]}

data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}

data: [DONE]
```

(Per OpenAI streaming spec — `tool_calls` deltas are append-only by `index`,
`arguments` accumulates as a single JSON string the client must concat.)

---

## 2. Internal mapping

```python
# packages/openai_compat/src/openai_compat/server.py
@router.post("/v1/chat/completions")
async def chat_completions(
    body: ChatCompletionRequest,
    runner: Inject[RunnerService],
    tenant: Live[TenantContext],
):
    agent_id = _extract_agent_id(body)        # X-Builder-Agent header or model="builder/<id>"
    is_stream = body.stream

    chunks = runner.invoke(
        agent_id=agent_id,
        version_id=_extract_version_id(),
        input_messages=_to_internal_messages(body.messages),
        execution_mode=ExecutionMode.CHATBOT,
        correlation_id=_or_new(body.metadata.get("correlation_id")),
    )

    if is_stream:
        return StreamingResponse(
            _to_sse(chunks, agent_id, body.model),
            media_type="text/event-stream",
        )
    else:
        return await _to_one_shot(chunks, agent_id, body.model)
```

`_to_sse` and `_to_one_shot` translate `StreamChunk` instances into the
OpenAI deltas above. `tool_call_mapper.py` handles the bidirectional mapping
between our internal tool-call representation and OpenAI's `tool_calls`
array.

---

## 3. Edge cases

- `messages` with `role:"system"` from the client: forwarded as an
  **override** to the agent's first LLM node's system prompt iff the agent's
  IR allows it (`graph.metadata.allow_system_override == true`); else 422.
- `tool_choice: "none"` — disables tool calls in the runner.
- `function_call`/`functions` (deprecated) — silently mapped to
  `tool_choice`/`tools` for backwards-compat.
- `n > 1` — not supported (422).
- `logprobs` — not supported (silently dropped).
- `stream_options.include_usage` — supported; emits the final `usage` chunk
  per OpenAI spec.
- `response_format: { type: "json_schema", ... }` — forwarded to the LLM
  node only if it natively supports structured outputs.

---

## 4. HITL during chat completions

Per design, when an agent pauses for HITL we send:

```
data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{"content":""},"finish_reason":null}],
        "metadata":{"builder.hitl":{"checkpoint_id":"cp_...","instruction":"..."}}}

data: {"id":"chatcmpl-abc",...,
        "choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}
data: [DONE]
```

The non-standard `metadata.builder.hitl` field signals to clients that a
manual decision is pending. To "resume", a client invokes the chat
completion again with the same `correlation_id` after the decision has been
applied (the runner re-attaches at the checkpoint). For pure-OpenAI clients
that can't see the field, the stream simply ends and the run is
"awaiting" — the user can resume from the studio UI.

---

## 5. Errors (OpenAI-compatible)

We mirror OpenAI's error envelope where reasonable:

```json
{
  "error":{
    "message":"Budget exceeded for workspace abc",
    "type":"budget_error",
    "code":"E_BUDGET_EXCEEDED",
    "param":null
  }
}
```

| HTTP | type | code |
|---|---|---|
| 400 | `invalid_request_error` | `E_BAD_REQUEST` |
| 401 | `authentication_error` | `E_UNAUTHORIZED` |
| 402 | `budget_error` | `E_BUDGET_EXCEEDED` |
| 403 | `permission_error` | `E_FORBIDDEN` |
| 404 | `not_found_error` | `E_AGENT_NOT_FOUND` |
| 422 | `invalid_request_error` | `E_GUARDRAIL_VIOLATION`, `E_COMPILE_FAILED` |
| 429 | `rate_limit_error` | `E_BULKHEAD_FULL` |
| 502 | `api_error` | `E_LLM_PROVIDER_ERROR` |

---

## 6. Tests

- Compat suite: replay a corpus of real OpenAI SDK test fixtures (Python
  + JS) and assert the byte stream matches expected for both streaming and
  non-streaming.
- Tool-call streaming: verify that the chunked `arguments` concatenate to a
  valid JSON string and parse cleanly with `json.loads`.
- Backpressure: simulate slow client; assert we don't OOM by buffering.
