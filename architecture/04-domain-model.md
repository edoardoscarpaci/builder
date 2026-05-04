# 04 — Domain Model: IR, YAML Schema, State

> Goal: a reader can write `packages/core_types/src/core_types/ir/*.py` directly
> from this doc.

---

## 1. Layered model

```
YAML (canonical artifact, what users edit)
   │  parse + validate against JSON Schema
   ▼
SyntaxTree (loose, post-parse, before refs resolved)
   │  resolve refs, type-check, scope-check, resolve creds
   ▼
IR (typed AgentGraph)
   │  codegen
   ▼
Generated Python project (langgraph backend)
```

The IR is the contract. Compiler emits IR; codegen consumes IR.

---

## 2. Identifiers and value objects

```python
# packages/core_types/src/core_types/identifiers.py
from __future__ import annotations
from typing import NewType

WorkspaceId       = NewType("WorkspaceId", str)        # uuid4
UserId            = NewType("UserId", str)
AgentId           = NewType("AgentId", str)
AgentVersionId    = NewType("AgentVersionId", str)     # sha256(yaml) prefix-hex
McpServerId       = NewType("McpServerId", str)
NodeId            = NewType("NodeId", str)             # unique within a graph
PortId            = NewType("PortId", str)             # "out", "out.left", …
EdgeId            = NewType("EdgeId", str)
RunId             = NewType("RunId", str)
CheckpointId      = NewType("CheckpointId", str)
CredentialRefKey  = NewType("CredentialRefKey", str)   # "openai_api_key", …
```

```python
# packages/core_types/src/core_types/enums.py
from enum import StrEnum

class Region(StrEnum):
    US = "us"
    EU = "eu"

class Plan(StrEnum):
    FREE = "free"
    TEAM = "team"
    ENTERPRISE = "enterprise"

class ExecutionMode(StrEnum):
    CHATBOT = "chatbot"          # SSE streaming, conversational
    TASK    = "task"             # async background job

class Topology(StrEnum):
    SINGLE        = "single"
    SWARM         = "swarm"
    HIERARCHICAL  = "hierarchical"
    FANOUT_FANIN  = "fanout_fanin"
    SUPERVISOR    = "supervisor"

class NodeKind(StrEnum):
    LLM         = "llm"
    TRANSFORM   = "transform"
    COMPUTATION = "computation"
    ROUTER      = "router"
    HITL        = "hitl"
    MEMORY      = "memory"
    TOOL_CALL   = "tool_call"
    FAN_OUT     = "fan_out"
    FAN_IN      = "fan_in"
    SUBGRAPH    = "subgraph"
    CODE_EXEC   = "code_execute"
    HTTP_CALL   = "http_call"
    RAG         = "rag"          # v1.1; IR-ready, codegen stubs
    START       = "__start__"
    END         = "__end__"

class HitlAction(StrEnum):
    APPROVE = "approve"
    REJECT  = "reject"
    MODIFY  = "modify"

class GuardrailKind(StrEnum):
    CONTENT_FILTER  = "content_filter"
    PII_DETECTOR    = "pii_detector"
    INPUT_LENGTH    = "input_length"
    CUSTOM          = "custom"

class BudgetPolicyKind(StrEnum):
    BLOCK  = "block"
    WARN   = "warn"
    NOTIFY = "notify"

class Role(StrEnum):
    OWNER    = "owner"
    ADMIN    = "admin"
    EDITOR   = "editor"
    RUNNER   = "runner"
    REVIEWER = "reviewer"
    VIEWER   = "viewer"
```

---

## 3. Reference types — never hold secret values

```python
# packages/core_types/src/core_types/ir/refs.py
from __future__ import annotations
from dataclasses import dataclass
from core_types.identifiers import CredentialRefKey, McpServerId

@dataclass(frozen=True, slots=True)
class CredentialRef:
    """
    A logical handle to a secret. The actual value is resolved at runtime by
    the credential-store via the bootstrap protocol. The IR carries only refs.

    DESIGN: ref-only IR
        ✅ IR can be stored, diffed, exported, exhibited in code without leaking secrets
        ✅ Value resolution is auditable (single chokepoint = credential-store)
        ❌ Adds one async hop on agent first-load (acceptable; cached after)
    """
    key: CredentialRefKey                  # e.g. "openai_api_key"
    description: str = ""                  # for the UI

@dataclass(frozen=True, slots=True)
class McpToolRef:
    """References a tool exposed by an external MCP server."""
    server_id: McpServerId
    tool_name: str
    version: str | None = None             # MCP server version pin, optional

@dataclass(frozen=True, slots=True)
class MemoryRef:
    """References a memory namespace shared across nodes within an agent."""
    namespace: str                         # e.g. "default", "user_profile"
    kind: str                              # "vector" | "kv" | "episodic"
```

---

## 4. IR — typed graph

```python
# packages/core_types/src/core_types/ir/ports.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Literal

PortDirection = Literal["in", "out"]

@dataclass(frozen=True, slots=True)
class PortType:
    """JSON-Schema-like type tag for ports — used by type-check phase."""
    schema: dict           # JSON Schema fragment, immutable
    name: str              # human label

@dataclass(frozen=True, slots=True)
class Port:
    id: PortId
    direction: PortDirection
    type: PortType
    required: bool = True
```

```python
# packages/core_types/src/core_types/ir/edges.py
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Edge:
    id: EdgeId
    source_node: NodeId
    source_port: PortId
    target_node: NodeId
    target_port: PortId

@dataclass(frozen=True, slots=True)
class ConditionalEdge(Edge):
    """
    Used by RouterNode. The `condition` is a tag the router emits; runtime
    matches it against the edge's tag.
    """
    condition: str
```

```python
# packages/core_types/src/core_types/ir/nodes.py
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import timedelta

from core_types.enums import (
    NodeKind, GuardrailKind, BudgetPolicyKind, HitlAction
)
from core_types.identifiers import NodeId, AgentId
from core_types.ir.refs import CredentialRef, McpToolRef, MemoryRef
from core_types.ir.ports import Port


# ── Base ─────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class IrNode:
    """Common to every IR node."""
    id: NodeId
    kind: NodeKind
    label: str                             # display name in canvas
    inputs: tuple[Port, ...]
    outputs: tuple[Port, ...]
    metadata: tuple[tuple[str, str], ...] = ()   # frozen kv pairs


# ── Nodes ────────────────────────────────────────────────────────

@dataclass(frozen=True, slots=True)
class LlmNode(IrNode):
    provider: str                          # OpenAI | Anthropic | … (qualifier-name string)
    model: str                             # "gpt-4o", "claude-3-5-sonnet-20241022", …
    system_prompt: str
    user_prompt_template: str              # jinja-compatible
    temperature: float = 0.0
    max_tokens: int | None = None
    response_format: str | None = None     # "json_schema" | None
    tools: tuple[McpToolRef, ...] = ()
    credential: CredentialRef | None = None  # resolved at runtime
    pre_guardrails: tuple[GuardrailKind, ...] = ()
    post_guardrails: tuple[GuardrailKind, ...] = ()
    memory_reads: tuple[MemoryRef, ...] = ()
    memory_writes: tuple[MemoryRef, ...] = ()


@dataclass(frozen=True, slots=True)
class TransformNode(IrNode):
    """Pure function over JSON state. Implementation chosen by `kind_specific`."""
    expression: str                        # JMESPath expression, applied to input
    output_schema: dict | None = None      # JSON Schema fragment, optional


@dataclass(frozen=True, slots=True)
class ComputationNode(IrNode):
    """Strongly-typed pre-built ops (sum, average, count, group_by, …)."""
    op: str                                # enum-like
    params: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class RouterNode(IrNode):
    """
    Emits a tag that selects one outgoing ConditionalEdge.
    Decision is either:
      - rule-based (boolean expression on state), OR
      - LLM-based (a small classifier LLM call).
    """
    routing_kind: str                      # "rule" | "llm"
    rules: tuple["RouterRule", ...] = ()
    llm: LlmNode | None = None             # only if routing_kind == "llm"


@dataclass(frozen=True, slots=True)
class RouterRule:
    expression: str                        # boolean JMESPath
    label: str                             # the tag emitted on match


@dataclass(frozen=True, slots=True)
class HitlNode(IrNode):
    """
    Pauses the graph (LangGraph interrupt()) and registers a checkpoint
    awaiting human action.
    """
    instruction: str                       # what the human is asked to do
    payload_template: str                  # jinja: what to display to the human
    timeout: timedelta
    timeout_action: "TimeoutAction"
    assignee_strategy: str = "any_reviewer"  # "user_id" | "any_reviewer" | "round_robin"
    assignee_user_id: str | None = None
    allowed_actions: tuple[HitlAction, ...] = (
        HitlAction.APPROVE, HitlAction.REJECT, HitlAction.MODIFY,
    )


@dataclass(frozen=True, slots=True)
class TimeoutAction:
    kind: str                              # "node" | "agent" | "fail"
    node: NodeId | None = None
    agent: AgentId | None = None


@dataclass(frozen=True, slots=True)
class MemoryNode(IrNode):
    op: str                                # "read" | "write" | "search"
    ref: MemoryRef
    query_template: str | None = None
    top_k: int | None = None


@dataclass(frozen=True, slots=True)
class ToolCallNode(IrNode):
    """Direct invocation of an MCP tool (no LLM involved)."""
    tool: McpToolRef
    arguments_template: str                # jinja → JSON


@dataclass(frozen=True, slots=True)
class FanOutNode(IrNode):
    """Splits state into N branches by mapping over a list field."""
    map_path: str                          # JMESPath to the list to map over
    item_var: str = "item"
    parallelism: int = 4


@dataclass(frozen=True, slots=True)
class FanInNode(IrNode):
    """Joins branches with a reducer."""
    reducer: str                           # "concat_list" | "merge_dict" | "first_completed"


@dataclass(frozen=True, slots=True)
class SubgraphNode(IrNode):
    """References another agent in the same workspace (composition)."""
    agent_id: AgentId
    invocation_mode: str = "internal"      # "internal" | "a2a"


@dataclass(frozen=True, slots=True)
class CodeExecuteNode(IrNode):
    """Sandboxed Python execution. v1 emits a stub that raises."""
    code: str
    language: str = "python"
    timeout: timedelta = timedelta(seconds=10)


@dataclass(frozen=True, slots=True)
class HttpCallNode(IrNode):
    method: str                            # "GET" | "POST" | …
    url_template: str
    headers_template: dict[str, str] = field(default_factory=dict)
    body_template: str | None = None
    credential: CredentialRef | None = None
    timeout: timedelta = timedelta(seconds=30)


@dataclass(frozen=True, slots=True)
class RagNode(IrNode):
    """v1.1; IR present, codegen stub."""
    vector_store: MemoryRef
    embedder: str
    top_k: int = 5
    rerank: bool = False
```

```python
# packages/core_types/src/core_types/ir/graph.py
from __future__ import annotations
from dataclasses import dataclass, field

from core_types.enums import Topology, ExecutionMode
from core_types.identifiers import AgentId, NodeId
from core_types.ir.edges import Edge
from core_types.ir.nodes import IrNode

@dataclass(frozen=True, slots=True)
class GuardrailConfig:
    pre: tuple[GuardrailKind, ...] = ()
    post: tuple[GuardrailKind, ...] = ()
    pii_redact: bool = False
    custom_module: str | None = None       # dotted path to user-supplied callable

@dataclass(frozen=True, slots=True)
class BudgetConfig:
    daily_usd: float | None = None
    per_call_usd: float | None = None
    daily_input_tokens: int | None = None
    daily_output_tokens: int | None = None
    policy: BudgetPolicyKind = BudgetPolicyKind.BLOCK

@dataclass(frozen=True, slots=True)
class ObservabilityConfig:
    export_telemetry: bool = True          # OTel emit
    export_dataset: bool = False           # chat I/O capture (requires pii_redact)

@dataclass(frozen=True, slots=True)
class AgentGraph:
    """
    The IR root. Immutable. Hashing this dataclass produces the agent_version_id.
    """
    api_version: str                       # "builder.dev/v1alpha1"
    agent_id: AgentId
    name: str
    description: str
    topology: Topology
    execution_mode: ExecutionMode
    nodes: tuple[IrNode, ...]
    edges: tuple[Edge, ...]
    entry_node: NodeId                     # must be __start__
    exit_nodes: tuple[NodeId, ...]         # must each be __end__
    guardrails: GuardrailConfig = field(default_factory=GuardrailConfig)
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    observability: ObservabilityConfig = field(default_factory=ObservabilityConfig)
    metadata: tuple[tuple[str, str], ...] = ()
```

---

## 5. YAML schema — `builder.dev/v1alpha1`

```python
# packages/core_types/src/core_types/yaml_schema/__init__.py
from __future__ import annotations
from typing import Final

API_VERSION: Final = "builder.dev/v1alpha1"
```

### Full JSON Schema (excerpt — key shapes)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://builder.dev/schemas/v1alpha1/agent.schema.json",
  "title": "Builder Agent Definition v1alpha1",
  "type": "object",
  "additionalProperties": false,
  "required": ["apiVersion", "kind", "metadata", "spec"],
  "properties": {
    "apiVersion": { "const": "builder.dev/v1alpha1" },
    "kind": { "const": "Agent" },
    "metadata": {
      "type": "object",
      "required": ["name", "agentId"],
      "properties": {
        "name": { "type": "string", "minLength": 1, "maxLength": 100 },
        "agentId": { "type": "string", "format": "uuid" },
        "description": { "type": "string" },
        "labels": {
          "type": "object",
          "additionalProperties": { "type": "string" }
        }
      }
    },
    "spec": {
      "type": "object",
      "required": ["topology", "executionMode", "nodes", "edges", "entryNode"],
      "additionalProperties": false,
      "properties": {
        "topology": { "enum": ["single","swarm","hierarchical","fanout_fanin","supervisor"] },
        "executionMode": { "enum": ["chatbot", "task"] },
        "guardrails": { "$ref": "#/$defs/guardrails" },
        "budget": { "$ref": "#/$defs/budget" },
        "observability": { "$ref": "#/$defs/observability" },
        "nodes": { "type": "array", "items": { "$ref": "#/$defs/node" }, "minItems": 1 },
        "edges": { "type": "array", "items": { "$ref": "#/$defs/edge" } },
        "entryNode": { "type": "string", "minLength": 1 },
        "exitNodes": { "type": "array", "items": { "type": "string" }, "minItems": 1 }
      }
    }
  },
  "$defs": {
    "node": {
      "type": "object",
      "required": ["id", "kind", "label"],
      "discriminator": { "propertyName": "kind" },
      "oneOf": [
        { "$ref": "#/$defs/llmNode" },
        { "$ref": "#/$defs/routerNode" },
        { "$ref": "#/$defs/hitlNode" },
        { "$ref": "#/$defs/memoryNode" },
        { "$ref": "#/$defs/toolCallNode" },
        { "$ref": "#/$defs/transformNode" },
        { "$ref": "#/$defs/computationNode" },
        { "$ref": "#/$defs/fanOutNode" },
        { "$ref": "#/$defs/fanInNode" },
        { "$ref": "#/$defs/subgraphNode" },
        { "$ref": "#/$defs/codeExecuteNode" },
        { "$ref": "#/$defs/httpCallNode" }
      ]
    },
    "llmNode": {
      "type": "object",
      "additionalProperties": false,
      "required": ["id", "kind", "label", "provider", "model"],
      "properties": {
        "id": { "type": "string" },
        "kind": { "const": "llm" },
        "label": { "type": "string" },
        "provider": { "enum": ["openai","anthropic","bedrock","vertex","ollama","langchain"] },
        "model": { "type": "string" },
        "systemPrompt": { "type": "string" },
        "userPromptTemplate": { "type": "string" },
        "temperature": { "type": "number", "minimum": 0, "maximum": 2 },
        "maxTokens": { "type": "integer", "minimum": 1 },
        "responseFormat": { "enum": ["text", "json_schema"] },
        "tools": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["serverId", "toolName"],
            "properties": {
              "serverId": { "type": "string", "format": "uuid" },
              "toolName": { "type": "string" },
              "version": { "type": "string" }
            }
          }
        },
        "credential": {
          "type": "object",
          "required": ["key"],
          "properties": {
            "key": { "type": "string", "pattern": "^[a-z][a-z0-9_]*$" },
            "description": { "type": "string" }
          }
        },
        "preGuardrails":  { "type": "array", "items": { "$ref": "#/$defs/guardrailKind" } },
        "postGuardrails": { "type": "array", "items": { "$ref": "#/$defs/guardrailKind" } },
        "memoryReads":  { "type": "array", "items": { "$ref": "#/$defs/memoryRef" } },
        "memoryWrites": { "type": "array", "items": { "$ref": "#/$defs/memoryRef" } }
      }
    },
    "hitlNode": {
      "type": "object",
      "additionalProperties": false,
      "required": ["id", "kind", "label", "instruction", "timeout", "timeoutAction"],
      "properties": {
        "id": { "type": "string" },
        "kind": { "const": "hitl" },
        "label": { "type": "string" },
        "instruction": { "type": "string" },
        "payloadTemplate": { "type": "string" },
        "timeout": { "type": "string", "format": "duration" },   // ISO 8601
        "timeoutAction": {
          "type": "object",
          "required": ["kind"],
          "properties": {
            "kind": { "enum": ["node","agent","fail"] },
            "node": { "type": "string" },
            "agent": { "type": "string", "format": "uuid" }
          }
        },
        "assigneeStrategy": { "enum": ["any_reviewer","user_id","round_robin"] },
        "assigneeUserId": { "type": "string", "format": "uuid" },
        "allowedActions": { "type": "array", "items": { "enum": ["approve","reject","modify"] } }
      }
    },
    "edge": {
      "type": "object",
      "required": ["id","sourceNode","sourcePort","targetNode","targetPort"],
      "properties": {
        "id": { "type": "string" },
        "sourceNode": { "type": "string" },
        "sourcePort": { "type": "string" },
        "targetNode": { "type": "string" },
        "targetPort": { "type": "string" },
        "condition": { "type": "string", "description": "router-edge tag" }
      }
    },
    "guardrails": {
      "type": "object",
      "properties": {
        "pre": { "type": "array", "items": { "$ref": "#/$defs/guardrailKind" } },
        "post": { "type": "array", "items": { "$ref": "#/$defs/guardrailKind" } },
        "piiRedact": { "type": "boolean" },
        "customModule": { "type": "string" }
      }
    },
    "guardrailKind": { "enum": ["content_filter","pii_detector","input_length","custom"] },
    "memoryRef": {
      "type": "object",
      "required": ["namespace","kind"],
      "properties": {
        "namespace": { "type": "string" },
        "kind": { "enum": ["vector","kv","episodic"] }
      }
    },
    "budget": {
      "type": "object",
      "properties": {
        "dailyUsd": { "type": "number", "minimum": 0 },
        "perCallUsd": { "type": "number", "minimum": 0 },
        "dailyInputTokens": { "type": "integer", "minimum": 0 },
        "dailyOutputTokens": { "type": "integer", "minimum": 0 },
        "policy": { "enum": ["block","warn","notify"] }
      }
    },
    "observability": {
      "type": "object",
      "properties": {
        "exportTelemetry": { "type": "boolean" },
        "exportDataset":   { "type": "boolean" }
      }
    }
    /* … remaining node $defs follow the same pattern … */
  }
}
```

(Full schema in `packages/core_types/src/core_types/yaml_schema/v1alpha1.json`.)

### Sample valid YAML

```yaml
apiVersion: builder.dev/v1alpha1
kind: Agent
metadata:
  name: support-triage
  agentId: 7b9d0a7e-7a32-4a0d-8c4d-6f0d9b66a1c1
  description: Triages incoming support emails into categories.
spec:
  topology: supervisor
  executionMode: chatbot
  guardrails:
    pre: [content_filter, input_length]
    post: [pii_detector]
    piiRedact: true
  budget:
    dailyUsd: 25.00
    policy: block
  observability:
    exportTelemetry: true
    exportDataset: true     # requires piiRedact above
  nodes:
    - id: __start__
      kind: __start__
      label: Start
    - id: classifier
      kind: llm
      label: Classify intent
      provider: openai
      model: gpt-4o-mini
      systemPrompt: "Classify the user message into: billing, tech, or sales."
      userPromptTemplate: "{{ input.message }}"
      temperature: 0
      credential: { key: openai_api_key }
    - id: router
      kind: router
      label: Route by intent
    - id: human-review
      kind: hitl
      label: Human review of high-value
      instruction: "Confirm escalation"
      payloadTemplate: "Customer said: {{ input.message }}"
      timeout: PT10M
      timeoutAction: { kind: node, node: __end__ }
    - id: __end__
      kind: __end__
      label: End
  edges:
    - { id: e1, sourceNode: __start__, sourcePort: out, targetNode: classifier, targetPort: in }
    - { id: e2, sourceNode: classifier, sourcePort: out, targetNode: router,    targetPort: in }
    - { id: e3, sourceNode: router, sourcePort: out, targetNode: human-review,  targetPort: in,  condition: billing }
    - { id: e4, sourceNode: router, sourcePort: out, targetNode: __end__,        targetPort: in,  condition: tech }
    - { id: e5, sourceNode: human-review, sourcePort: out, targetNode: __end__,  targetPort: in }
  entryNode: __start__
  exitNodes: [__end__]
```

---

## 6. Runtime State — LangGraph channels

The `runner_core/state.py` defines the `State` TypedDict that LangGraph uses
across the compiled `StateGraph`. Reducers are explicit per channel.

```python
# packages/runner_core/src/runner_core/state.py
from __future__ import annotations
from collections.abc import Sequence
from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages

# DESIGN: shared State TypedDict
#   ✅ Same shape across every generated agent — enables tooling, debugging, type checks
#   ✅ Reducers are explicit — no surprise merges
#   ❌ Forces every node to use these channel names; convention not enforcement


def _append(left: list, right: Sequence) -> list:
    """Concat reducer for list channels."""
    return [*left, *right]


def _merge_dict(left: dict, right: dict) -> dict:
    """Shallow-merge reducer; right wins on conflict."""
    return {**left, **right}


def _last_write_wins(_left: Any, right: Any) -> Any:
    return right


class AgentState(TypedDict, total=False):
    # The conversation. add_messages handles append + dedup-by-id.
    messages: Annotated[list, add_messages]

    # Free-form structured payload nodes can read/write.
    payload: Annotated[dict, _merge_dict]

    # Tool call results, append-only.
    tool_results: Annotated[list, _append]

    # Memory namespace caches (populated by MemoryNode read).
    memory_cache: Annotated[dict, _merge_dict]

    # Routing tag emitted by a RouterNode (last one wins).
    routing_tag: Annotated[str, _last_write_wins]

    # HITL state — gets set when an interrupt fires.
    hitl: Annotated[dict, _merge_dict]

    # Errors — non-fatal warnings collected during execution.
    warnings: Annotated[list, _append]

    # Trace context (correlation IDs).
    correlation_id: Annotated[str, _last_write_wins]
```

---

## 7. Compiler error model

```python
# packages/compiler/src/compiler/errors.py
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum

from core_types.errors import BuilderCoreError
from core_types.identifiers import NodeId, EdgeId, PortId

class CompilerErrorCode(StrEnum):
    SCHEMA_INVALID         = "E_SCHEMA_INVALID"
    UNKNOWN_NODE_KIND      = "E_UNKNOWN_NODE_KIND"
    DUPLICATE_NODE_ID      = "E_DUPLICATE_NODE_ID"
    UNKNOWN_NODE_REF       = "E_UNKNOWN_NODE_REF"
    PORT_TYPE_MISMATCH     = "E_PORT_TYPE_MISMATCH"
    DANGLING_EDGE          = "E_DANGLING_EDGE"
    NO_ENTRY_NODE          = "E_NO_ENTRY_NODE"
    NO_EXIT_NODE           = "E_NO_EXIT_NODE"
    CYCLE_FORBIDDEN_HERE   = "E_CYCLE_FORBIDDEN_HERE"
    UNRESOLVED_CREDENTIAL  = "E_UNRESOLVED_CREDENTIAL"
    UNRESOLVED_MCP_TOOL    = "E_UNRESOLVED_MCP_TOOL"
    SUBGRAPH_TARGET_MISSING= "E_SUBGRAPH_TARGET_MISSING"
    BUDGET_VIOLATION       = "E_BUDGET_VIOLATION"
    DATASET_NEEDS_PII      = "E_DATASET_NEEDS_PII"

class CompileError(BuilderCoreError):
    """Base for all compile errors."""

@dataclass(frozen=True, slots=True)
class CompileIssue:
    code: CompilerErrorCode
    message: str
    severity: str                          # "error" | "warning"
    node_id: NodeId | None = None
    edge_id: EdgeId | None = None
    port_id: PortId | None = None
    yaml_pointer: str | None = None        # JSON Pointer into the original YAML

@dataclass(frozen=True, slots=True)
class CompileResult:
    success: bool
    ir: AgentGraph | None
    issues: tuple[CompileIssue, ...]
```

---

## 8. Hash-based agent versioning

```python
# packages/core_types/src/core_types/ir/version.py
from __future__ import annotations
import hashlib
import json

from core_types.ir.graph import AgentGraph

def compute_version_id(graph: AgentGraph) -> str:
    """
    Deterministic SHA-256 of the IR. Two compilations of identical YAML
    produce the same version_id → enables idempotent runner caches.

    DESIGN: hash the IR, not the YAML
        ✅ Whitespace and key-order changes in YAML don't bump the version
        ✅ Codegen output is reproducible per version_id
        ❌ Requires a stable serializer — we use canonical JSON sorted keys
    """
    canon = json.dumps(_to_dict(graph), sort_keys=True, separators=(",", ":"))
    return "v_" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]

def _to_dict(g: AgentGraph) -> dict:
    """Canonical conversion of a frozen dataclass tree to a plain dict."""
    # Implementation walks the dataclass tree; tuples become lists; enums become values.
    ...
```

---

## 9. Bidirectional canvas mapping

The frontend `canvas/persistence.ts` performs a lossless round-trip:

```
Canvas (xyflow nodes/edges + per-node "config" object)
     ↕  YAML
```

For every IR `NodeKind`, the editor has a corresponding `Inspector` component
that reads/writes the same fields. The schema in `v1alpha1.json` is shipped to
the frontend and used by `react-jsonschema-form` (or zod-based custom forms)
to ensure the UI cannot produce invalid YAML.

---

## 10. Errors thrown across the system

```python
# packages/core_types/src/core_types/errors.py
class BuilderCoreError(Exception):
    """Base for all platform errors."""

class IRError(BuilderCoreError):
    """IR construction/integrity error."""

# Per-service base classes inherit from this:
#   compiler.errors.CompileError(BuilderCoreError)
#   codegen.errors.CodegenError(BuilderCoreError)
#   runner.errors.RunnerError(BuilderCoreError)
#   hitl.errors.HitlError(BuilderCoreError)
#   credentials.errors.CredentialError(BuilderCoreError)
```

Single-rooted hierarchy makes catch-all logging simple while preserving
specific error types where needed.
