# `core_types` — Tech Design

> **Layer 1, foundation.** Imported by every package. Stdlib-only (no
> third-party deps). Defines the types that flow through the system:
> the IR, value objects, identifier newtypes, and the root exception.

---

## 1. Purpose

A single import-cycle-safe home for:
- The **IR** (Intermediate Representation) of an agent definition.
- Identifier newtypes (`WorkspaceId`, `UserId`, `AgentId`, …).
- Cross-cutting value objects (`TenantContext`, `Pagination`, `Cursor`).
- API/spec version constants (`IR_API_VERSION`, `A2A_VERSION`, …).
- The root exception class (`BuilderError`).

**No business logic lives here.** No I/O. No async methods.

---

## 2. File layout

```
packages/core_types/
├── pyproject.toml
├── README.md
└── src/core_types/
    ├── __init__.py            ← public exports
    ├── errors.py              ← BuilderError + CorruptArtifactError
    ├── ids.py                 ← typed identifiers (NewType)
    ├── tenant.py              ← TenantContext, Region, Plan, RbacRole
    ├── pagination.py          ← Pagination, Cursor
    ├── versions.py            ← API/spec version constants
    ├── ir/
    │   ├── __init__.py        ← re-exports
    │   ├── definition.py      ← IRAgentDefinition
    │   ├── nodes.py           ← IRNode hierarchy (one frozen dataclass per kind)
    │   ├── edges.py           ← IREdge, IRPort
    │   ├── tools.py           ← IRTool, IRMcpToolRef
    │   ├── memory.py          ← IRMemoryStore
    │   ├── guardrails.py      ← IRGuardrail
    │   ├── runtime.py         ← IRRuntimeConfig (mode, timeout, budget hint)
    │   ├── credentials.py     ← IRCredentialRef, ResolvedCredential
    │   └── state.py           ← IRStateField, IRStateSchema
    └── py.typed
```

**No `abc.py`, no `impl/`, no `di.py`.** This package has zero
abstractions or implementations — it's pure data shapes.

---

## 3. Public API (the full export list)

```python
# packages/core_types/src/core_types/__init__.py
"""
core_types — Type foundation for the platform.

Public API:
    Errors        : BuilderError, CorruptArtifactError
    Identifiers   : WorkspaceId, UserId, AgentId, AgentVersionId, …
    Tenancy       : TenantContext, Region, Plan, RbacRole
    Pagination    : Pagination, Cursor
    Versions      : IR_API_VERSION, A2A_VERSION, MCP_VERSION
    IR types      : IRAgentDefinition + every IR node / edge / port / tool / etc.
"""

from core_types.errors import BuilderError, CorruptArtifactError
from core_types.ids import (
    WorkspaceId, UserId, AgentId, AgentVersionId, DeploymentId,
    CredentialId, McpServerId, RunId, CheckpointId, RoleId, GroupId,
    SessionId, RequestId, TaskId, NodeId, EdgeId,
)
from core_types.ir import (
    IRAgentDefinition,
    IRNode,
    IRLlmNode, IRRouterNode, IRTransformNode, IRHitlNode,
    IRMemoryReadNode, IRMemoryWriteNode, IRFanOutNode, IRFanInNode,
    IRSubgraphNode, IRSubAgentNode, IRToolNode, IRHttpCallNode,
    IRCodeExecuteNode, IRGuardrailNode,
    IREdge, IRPort, PortKind,
    IRTool, IRMcpToolRef,
    IRMemoryStore, MemoryKind,
    IRGuardrail, GuardrailKind, GuardrailAction,
    IRRuntimeConfig, ExecutionMode,
    IRCredentialRef, ResolvedCredential,
    IRStateField, IRStateSchema, ReducerKind,
    IRTimeout, TimeoutAction, NodeTimeoutAction, AgentTimeoutAction, FailTimeoutAction,
    NodeKind,
)
from core_types.pagination import Pagination, Cursor
from core_types.tenant import TenantContext, Region, Plan, RbacRole
from core_types.versions import (
    IR_API_VERSION, A2A_VERSION, MCP_VERSION, SCHEMA_VERSION,
)

__all__ = [
    # Errors
    "BuilderError",
    "CorruptArtifactError",
    # Identifiers
    "AgentId", "AgentVersionId", "CheckpointId", "CredentialId", "DeploymentId",
    "EdgeId", "GroupId", "McpServerId", "NodeId", "RequestId", "RoleId",
    "RunId", "SessionId", "TaskId", "UserId", "WorkspaceId",
    # IR root
    "IRAgentDefinition",
    # IR node types
    "IRCodeExecuteNode", "IREdge", "IRFanInNode", "IRFanOutNode",
    "IRGuardrailNode", "IRHitlNode", "IRHttpCallNode", "IRLlmNode",
    "IRMemoryReadNode", "IRMemoryWriteNode", "IRNode", "IRPort",
    "IRRouterNode", "IRSubgraphNode", "IRSubAgentNode", "IRToolNode",
    "IRTransformNode",
    # IR support types
    "IRCredentialRef", "IRGuardrail", "IRMcpToolRef", "IRMemoryStore",
    "IRRuntimeConfig", "IRStateField", "IRStateSchema", "IRTimeout",
    "IRTool", "ResolvedCredential",
    # IR enums
    "ExecutionMode", "GuardrailAction", "GuardrailKind", "MemoryKind",
    "NodeKind", "PortKind", "ReducerKind",
    # Timeout actions (tagged union)
    "AgentTimeoutAction", "FailTimeoutAction", "NodeTimeoutAction", "TimeoutAction",
    # Pagination
    "Cursor", "Pagination",
    # Tenancy
    "Plan", "RbacRole", "Region", "TenantContext",
    # Versions
    "A2A_VERSION", "IR_API_VERSION", "MCP_VERSION", "SCHEMA_VERSION",
]
```

---

## 4. Identifiers

Newtypes for every entity ID. Catches "passed UserId where AgentId is
expected" at type-check time:

```python
# packages/core_types/src/core_types/ids.py
from __future__ import annotations
from typing import NewType


WorkspaceId       = NewType("WorkspaceId", str)
UserId            = NewType("UserId", str)
AgentId           = NewType("AgentId", str)
AgentVersionId    = NewType("AgentVersionId", str)
DeploymentId      = NewType("DeploymentId", str)
CredentialId      = NewType("CredentialId", str)
McpServerId       = NewType("McpServerId", str)
RunId             = NewType("RunId", str)
CheckpointId      = NewType("CheckpointId", str)
RoleId            = NewType("RoleId", str)
GroupId           = NewType("GroupId", str)
SessionId         = NewType("SessionId", str)
RequestId         = NewType("RequestId", str)
TaskId            = NewType("TaskId", str)
NodeId            = NewType("NodeId", str)
EdgeId            = NewType("EdgeId", str)
```

All IDs are ULID strings (Crockford base32, 26 chars, sortable). The
factory function lives in `providify_extensions.id_factory`:

```python
from providify_extensions.id_factory import new_id
agent_id = AgentId(new_id())
```

`core_types` itself doesn't ship a factory because it's stdlib-only.

---

## 5. Tenancy types

```python
# packages/core_types/src/core_types/tenant.py
from __future__ import annotations
from dataclasses import dataclass, field
from enum import StrEnum

from core_types.ids import UserId, WorkspaceId


class Region(StrEnum):
    US = "us"
    EU = "eu"


class Plan(StrEnum):
    FREE = "free"
    TEAM = "team"
    ENTERPRISE = "enterprise"


class RbacRole(StrEnum):
    OWNER     = "owner"
    ADMIN     = "admin"
    DEVELOPER = "developer"
    OPERATOR  = "operator"
    AUDITOR   = "auditor"
    VIEWER    = "viewer"
    SERVICE   = "service"


@dataclass(frozen=True, slots=True, kw_only=True)
class TenantContext:
    """
    The active tenant for one request.

    Populated by auth middleware (``container.set_scoped(TenantContext, ctx)``)
    and consumed via ``Live[TenantContext]`` everywhere downstream.

    Attributes:
        workspace_id: the active workspace.
        user_id: the verified caller.
        region: where the workspace is pinned.
        plan: subscription plan (drives feature flags).
        rbac_roles: roles the caller has in this workspace.
        is_service: True when subject is a service account, not a human.
        request_id: correlation id (set by middleware).
        custom_attributes: opaque dict for ABAC condition evaluation.
    """
    workspace_id: WorkspaceId
    user_id: UserId
    region: Region
    plan: Plan
    rbac_roles: tuple[RbacRole, ...]
    is_service: bool = False
    request_id: str | None = None
    custom_attributes: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    def workspace_id_safe(self) -> str:
        """Underscore form for use in Postgres schema names: `ws_<safe_id>`."""
        return self.workspace_id.lower().replace("-", "_")
```

> Note: `custom_attributes` is a tuple of (k, v) pairs (not a dict)
> because frozen dataclasses with `slots=True` don't accept dict
> defaults cleanly. The wrapper helper `dict(custom_attributes)` is
> used at access sites.

---

## 6. The IR — the central artifact

The IR is the **canonical in-memory representation** of an agent
definition. It's the input to codegen, the runtime executor, and the
on-disk storage format (serialized to JSON).

```python
# packages/core_types/src/core_types/ir/definition.py
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime

from core_types.ids import AgentVersionId, NodeId, WorkspaceId
from core_types.ir.credentials import ResolvedCredential
from core_types.ir.guardrails import IRGuardrail
from core_types.ir.memory import IRMemoryStore
from core_types.ir.nodes import IRNode
from core_types.ir.runtime import IRRuntimeConfig
from core_types.ir.state import IRStateSchema
from core_types.ir.tools import IRTool


@dataclass(frozen=True, slots=True, kw_only=True)
class IRAgentDefinition:
    """
    The canonical IR. Produced by the compiler from validated YAML.

    DESIGN: every IR is fully resolved
        ✅ All credential refs are replaced with ResolvedCredential pointers
           (vault_path + env_var_name; never the value).
        ✅ All sub-agent / tool references are resolved or marked unresolved
           (compiler diagnostic surfaces unresolved at validation).
        ✅ State schema is explicit (no implicit conventions across nodes).
    """
    api_version: str                              # e.g. "builder.io/v1alpha1"
    workspace_id: WorkspaceId
    agent_version_id: AgentVersionId
    name: str
    description: str
    runtime: IRRuntimeConfig
    entrypoint: NodeId
    state_schema: IRStateSchema
    nodes: tuple[IRNode, ...]
    edges: tuple[IREdge, ...]
    tools: tuple[IRTool, ...]
    sub_agent_refs: tuple[IRSubAgentRef, ...]
    mcp_server_refs: tuple[IRMcpServerRef, ...]
    guardrails: tuple[IRGuardrail, ...]
    memory_stores: tuple[IRMemoryStore, ...]
    all_credentials: tuple[ResolvedCredential, ...]      # deduped union
    yaml_sha256: str                                      # content hash
    compiled_at: datetime
```

### Node types

`IRNode` is the abstract base. Each kind is a frozen dataclass
subclass. The full list:

```python
# packages/core_types/src/core_types/ir/nodes.py
from __future__ import annotations
from abc import ABC
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from core_types.ids import NodeId
from core_types.ir.credentials import IRCredentialRef


class NodeKind(StrEnum):
    LLM           = "llm"
    ROUTER        = "router"
    TRANSFORM     = "transform"
    HITL          = "hitl"
    MEMORY_READ   = "memory_read"
    MEMORY_WRITE  = "memory_write"
    FAN_OUT       = "fan_out"
    FAN_IN        = "fan_in"
    SUBGRAPH      = "subgraph"
    SUBAGENT      = "subagent"
    TOOL          = "tool"
    HTTP_CALL     = "http_call"
    CODE_EXECUTE  = "code_execute"
    GUARDRAIL     = "guardrail"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRNode(ABC):
    """Abstract base for IR nodes. Concrete subclasses are kind-specific."""
    id: NodeId
    label: str
    description: str = ""
    kind: NodeKind                                # set on the subclass

    # All nodes have explicit input/output ports
    input_ports: tuple[IRPort, ...]
    output_ports: tuple[IRPort, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class IRLlmNode(IRNode):
    kind: NodeKind = NodeKind.LLM
    model: str                                    # "gpt-4o" / "claude-opus-4-7" / …
    credential_ref: IRCredentialRef
    system_prompt: str
    temperature: float = 0.2
    max_tokens: int | None = None
    top_p: float | None = None
    response_format: str | None = None            # "json_object" | "text"
    tool_refs: tuple[str, ...] = field(default_factory=tuple)   # tool ids on this agent
    mcp_tool_refs: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class IRRouterNode(IRNode):
    kind: NodeKind = NodeKind.ROUTER
    conditions: tuple[IRRouterCondition, ...]     # evaluated in order
    default_target: NodeId | None


@dataclass(frozen=True, slots=True, kw_only=True)
class IRRouterCondition:
    expression: str                               # ABAC-style expression on state
    target: NodeId


@dataclass(frozen=True, slots=True, kw_only=True)
class IRTransformNode(IRNode):
    kind: NodeKind = NodeKind.TRANSFORM
    transform_kind: str                           # "jq" | "jmespath" | "python_lambda" | "json_schema_validate"
    expression: str


@dataclass(frozen=True, slots=True, kw_only=True)
class IRHitlNode(IRNode):
    kind: NodeKind = NodeKind.HITL
    message_template: str                         # rendered with state
    assigned_role: str | None
    assigned_user_id: str | None
    assigned_group_id: str | None
    timeout: IRTimeout
    sinks: tuple[str, ...]                        # "ws" | "email" | "slack" | "webhook"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMemoryReadNode(IRNode):
    kind: NodeKind = NodeKind.MEMORY_READ
    store_id: str                                 # references a IRMemoryStore.id
    operation: str                                # "vector" | "kv" | "episodic"
    namespace_template: str                       # rendered with state
    top_k: int = 5


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMemoryWriteNode(IRNode):
    kind: NodeKind = NodeKind.MEMORY_WRITE
    store_id: str
    operation: str
    namespace_template: str
    content_template: str                         # what to write


@dataclass(frozen=True, slots=True, kw_only=True)
class IRFanOutNode(IRNode):
    kind: NodeKind = NodeKind.FAN_OUT
    targets: tuple[NodeId, ...]                   # all run in parallel
    concurrency_limit: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IRFanInNode(IRNode):
    kind: NodeKind = NodeKind.FAN_IN
    expected_inputs: int                          # how many fan-out branches feed in
    reducer: str                                  # "concat" | "first_winner" | "merge_dict"
    timeout_seconds: float | None = None
    on_partial: str = "abort"                     # "abort" | "proceed_with_partial"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRSubgraphNode(IRNode):
    kind: NodeKind = NodeKind.SUBGRAPH
    inner: IRAgentDefinition                      # nested IR (recursive)


@dataclass(frozen=True, slots=True, kw_only=True)
class IRSubAgentNode(IRNode):
    kind: NodeKind = NodeKind.SUBAGENT
    sub_agent_ref: str                            # "agent:<id>" or "external:<url>"
    protocol: str                                 # "internal" | "a2a"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRToolNode(IRNode):
    kind: NodeKind = NodeKind.TOOL
    tool_id: str                                  # references IRTool.id


@dataclass(frozen=True, slots=True, kw_only=True)
class IRHttpCallNode(IRNode):
    kind: NodeKind = NodeKind.HTTP_CALL
    method: str
    url_template: str
    headers_template: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    body_template: str | None = None
    credential_ref: IRCredentialRef | None = None
    expect_json: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class IRCodeExecuteNode(IRNode):
    kind: NodeKind = NodeKind.CODE_EXECUTE
    runtime: str                                  # "python" only in v1
    source: str
    inputs: tuple[str, ...]                       # state field names to pass
    outputs: tuple[str, ...]                      # state field names to set
    # NOTE: v1 stub — codegen raises CodeExecuteUnsupportedError.


@dataclass(frozen=True, slots=True, kw_only=True)
class IRGuardrailNode(IRNode):
    """A standalone guardrail node (vs decorator-applied guardrails)."""
    kind: NodeKind = NodeKind.GUARDRAIL
    guard_kind: str                               # "content_filter" | "pii" | "input_length" | …
    config: tuple[tuple[str, str], ...]
    on_violation: str                             # "block" | "redact" | "warn"
```

### Edges and ports

```python
# packages/core_types/src/core_types/ir/edges.py
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum

from core_types.ids import EdgeId, NodeId


class PortKind(StrEnum):
    CONTROL = "control"           # drives execution order
    DATA    = "data"               # carries a typed value


@dataclass(frozen=True, slots=True, kw_only=True)
class IRPort:
    id: str                       # "default" | "out_a" | "in_messages" | …
    name: str                     # human label
    kind: PortKind
    schema: dict[str, object] | None = None       # JSON Schema for DATA ports
    required: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class IREdge:
    id: EdgeId
    from_node: NodeId
    from_port: str
    to_node: NodeId
    to_port: str
    condition: str | None = None
```

### State schema

```python
# packages/core_types/src/core_types/ir/state.py
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum


class ReducerKind(StrEnum):
    REPLACE = "replace"
    APPEND = "append"
    MERGE = "merge"
    SUM = "sum"
    MAX = "max"
    MIN = "min"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRStateField:
    name: str
    type_descriptor: str                          # JSON schema string, e.g. '{"type":"string"}'
    reducer: ReducerKind = ReducerKind.REPLACE
    default_value: str | None = None              # JSON-encoded
    required_at_entrypoint: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class IRStateSchema:
    fields: tuple[IRStateField, ...]
```

### Timeout actions (tagged union)

```python
# packages/core_types/src/core_types/ir/runtime.py (excerpt)
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
from typing import Union

from core_types.ids import AgentVersionId, NodeId


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeTimeoutAction:
    kind: str = "node"
    target: NodeId


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentTimeoutAction:
    kind: str = "agent"
    agent_version_id: AgentVersionId


@dataclass(frozen=True, slots=True, kw_only=True)
class FailTimeoutAction:
    kind: str = "fail"


TimeoutAction = Union[NodeTimeoutAction, AgentTimeoutAction, FailTimeoutAction]


@dataclass(frozen=True, slots=True, kw_only=True)
class IRTimeout:
    duration_seconds: float
    action: TimeoutAction


class ExecutionMode(StrEnum):
    CHATBOT = "chatbot"
    TASK    = "task"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRRuntimeConfig:
    mode: ExecutionMode
    max_iterations: int = 25
    timeout_seconds: float = 120.0
    streaming: bool = True
    max_cost_usd_per_call: float | None = None
```

---

## 7. Versions

```python
# packages/core_types/src/core_types/versions.py
from __future__ import annotations
from typing import Final


IR_API_VERSION: Final[str] = "builder.io/v1alpha1"
A2A_VERSION:    Final[str] = "1.0.0"
MCP_VERSION:    Final[str] = "2025-11-25"
SCHEMA_VERSION: Final[str] = "0001"      # database migration version
```

`IR_API_VERSION` is checked at YAML parse time; mismatched versions
trigger a compatibility branch (or refusal).

---

## 8. Errors (re-exported here, defined in `04-error-model.md`)

```python
# packages/core_types/src/core_types/errors.py — already shown in 04-error-model.md §1.
```

---

## 9. Connection points

| Imported by | What it imports |
|---|---|
| **Every package** | `BuilderError`, `WorkspaceId`, `UserId`, `TenantContext`, `RbacRole` |
| `compiler` | All IR types (produces them) |
| `codegen` | All IR types (consumes them) |
| `runner_core` | All IR types + `TenantContext` + `Region` |
| `authz` | `TenantContext`, `RbacRole`, `WorkspaceId`, `UserId` |
| `persistence` | All `*Id` newtypes |
| `audit` | `BuilderError.to_dict()`, all ID newtypes |

`core_types` imports nothing from the codebase except itself
(intra-package). Stdlib-only enforced via importlinter.

---

## 10. Test obligations

### Unit tests (in `packages/core_types/tests/unit/`)

| File | Asserts |
|---|---|
| `test_errors.py` | `BuilderError.to_dict()` shape; subclass attribute preservation |
| `test_ids.py` | NewType identity (instances are still `str`); type-checker rejects mixing |
| `test_tenant.py` | `TenantContext.workspace_id_safe()` produces `[a-z0-9_]+` |
| `test_ir_types.py` | Frozen dataclass equality, hashability, JSON round-trip |
| `test_ir_versions.py` | Lock against `IR_API_VERSION` constant — golden test |

### No integration tests

`core_types` has no I/O. No integration suite needed.

---

## 11. Adding a new IR node type

```
1. Add the kind to `NodeKind` StrEnum.
2. Add the frozen dataclass to `core_types/ir/nodes.py` (subclass IRNode).
3. Re-export from `core_types/ir/__init__.py` and `__init__.py` `__all__`.
4. Update the compiler's TypeCheckPhase to recognize the new kind.
5. Update every codegen backend to either support or raise UnsupportedFeatureError.
6. Add a fixture in `packages/codegen/tests/golden/fixtures/<feature>/`.
7. Update `tech-design/packages/core_types.md` (this file) §6.
```

---

## 12. Forbidden in `core_types`

- Async methods (this package has zero I/O).
- Third-party imports (`pydantic`, `httpx`, `sqlalchemy`, etc.).
- Class methods that allocate or perform validation (use a `@classmethod`
  factory at most; complex validation lives in `compiler`).
- Mutable state.

If you need any of the above, the right home is `providify_extensions`
(layer 2) or a layer-3 package.

---

## 13. JSON serialization

The IR is serialized to JSON for two purposes:
- Storage in `agent_versions.ir_snapshot` (JSONB).
- Transmission over the registry API.

The serialization helper lives in `compiler` (layer 4), not here.
`core_types` provides only the dataclasses; the `to_dict` / `from_dict`
helpers are in `compiler.serialization`. This keeps `core_types`
stdlib-only.

```python
# Used like this:
from compiler.serialization import ir_to_json, ir_from_json
blob = ir_to_json(ir_definition)              # bytes
parsed = ir_from_json(blob)                   # IRAgentDefinition
```
