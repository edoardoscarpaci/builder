"""core_types — Type foundation for the builder platform.

Layer 1 (foundation). Imported by every package. Stdlib-only — no third-party
dependencies. Provides the types that flow through the entire system.

Public API:
    Errors        : BuilderError, CorruptArtifactError
    Identifiers   : WorkspaceId, UserId, AgentId, AgentVersionId, …
    Tenancy       : TenantContext, Region, Plan, RbacRole
    Pagination    : Pagination, Cursor
    Versions      : IR_API_VERSION, A2A_VERSION, MCP_VERSION, SCHEMA_VERSION
    IR types      : IRAgentDefinition + every IR node / edge / port / tool / etc.

DESIGN: stdlib-only
    ✅ Importable by any package without transitive dependency constraints.
    ✅ Zero risk of version conflicts across the monorepo's many third-party deps.
    ❌ No Pydantic validation, no async helpers, no ULID factory. Those belong in
       Layer 2+ packages (``providify_extensions``, ``compiler``, etc.).
"""

from __future__ import annotations

# ── Errors ─────────────────────────────────────────────────────────────────────
from core_types.errors import BuilderError, CorruptArtifactError

# ── Identifiers ────────────────────────────────────────────────────────────────
from core_types.ids import (
    AgentId,
    AgentVersionId,
    CheckpointId,
    CredentialId,
    DeploymentId,
    EdgeId,
    GroupId,
    McpServerId,
    NodeId,
    RequestId,
    RoleId,
    RunId,
    SessionId,
    TaskId,
    UserId,
    WorkspaceId,
)

# ── IR types ───────────────────────────────────────────────────────────────────
from core_types.ir import (
    AgentTimeoutAction,
    ExecutionMode,
    FailTimeoutAction,
    GuardrailAction,
    GuardrailKind,
    IRAgentDefinition,
    IRCodeExecuteNode,
    IRCredentialRef,
    IREdge,
    IRFanInNode,
    IRFanOutNode,
    IRGuardrail,
    IRGuardrailNode,
    IRHitlNode,
    IRHttpCallNode,
    IRLlmNode,
    IRMcpToolRef,
    IRMemoryReadNode,
    IRMemoryStore,
    IRMemoryWriteNode,
    IRNode,
    IRPort,
    IRRouterCondition,
    IRRouterNode,
    IRRuntimeConfig,
    IRStateField,
    IRStateSchema,
    IRSubAgentNode,
    IRSubgraphNode,
    IRTimeout,
    IRTool,
    IRToolNode,
    IRTransformNode,
    MemoryKind,
    NodeKind,
    NodeTimeoutAction,
    PortKind,
    ReducerKind,
    ResolvedCredential,
    TimeoutAction,
)

# ── Pagination ─────────────────────────────────────────────────────────────────
from core_types.pagination import Cursor, Pagination

# ── Tenancy ────────────────────────────────────────────────────────────────────
from core_types.tenant import Plan, RbacRole, Region, TenantContext

# ── Versions ───────────────────────────────────────────────────────────────────
from core_types.versions import A2A_VERSION, IR_API_VERSION, MCP_VERSION, SCHEMA_VERSION

__all__ = [
    # ── Errors ────────────────────────────────────────────────────────────────
    "BuilderError",
    "CorruptArtifactError",
    # ── Identifiers ───────────────────────────────────────────────────────────
    "AgentId",
    "AgentVersionId",
    "CheckpointId",
    "CredentialId",
    "DeploymentId",
    "EdgeId",
    "GroupId",
    "McpServerId",
    "NodeId",
    "RequestId",
    "RoleId",
    "RunId",
    "SessionId",
    "TaskId",
    "UserId",
    "WorkspaceId",
    # ── IR root ───────────────────────────────────────────────────────────────
    "IRAgentDefinition",
    # ── IR node types ─────────────────────────────────────────────────────────
    "IRCodeExecuteNode",
    "IREdge",
    "IRFanInNode",
    "IRFanOutNode",
    "IRGuardrailNode",
    "IRHitlNode",
    "IRHttpCallNode",
    "IRLlmNode",
    "IRMemoryReadNode",
    "IRMemoryWriteNode",
    "IRNode",
    "IRPort",
    "IRRouterCondition",
    "IRRouterNode",
    "IRSubgraphNode",
    "IRSubAgentNode",
    "IRToolNode",
    "IRTransformNode",
    # ── IR support types ──────────────────────────────────────────────────────
    "IRCredentialRef",
    "IRGuardrail",
    "IRMcpToolRef",
    "IRMemoryStore",
    "IRRuntimeConfig",
    "IRStateField",
    "IRStateSchema",
    "IRTimeout",
    "IRTool",
    "ResolvedCredential",
    # ── IR enums ──────────────────────────────────────────────────────────────
    "ExecutionMode",
    "GuardrailAction",
    "GuardrailKind",
    "MemoryKind",
    "NodeKind",
    "PortKind",
    "ReducerKind",
    # ── Timeout actions (tagged union) ────────────────────────────────────────
    "AgentTimeoutAction",
    "FailTimeoutAction",
    "NodeTimeoutAction",
    "TimeoutAction",
    # ── Pagination ────────────────────────────────────────────────────────────
    "Cursor",
    "Pagination",
    # ── Tenancy ───────────────────────────────────────────────────────────────
    "Plan",
    "RbacRole",
    "Region",
    "TenantContext",
    # ── Versions ──────────────────────────────────────────────────────────────
    "A2A_VERSION",
    "IR_API_VERSION",
    "MCP_VERSION",
    "SCHEMA_VERSION",
]
