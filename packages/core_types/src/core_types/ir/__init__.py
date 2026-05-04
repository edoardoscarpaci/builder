"""core_types.ir — Re-exports all IR types from the ir sub-package.

All IR types are importable from either ``core_types.ir`` (here) or directly
from ``core_types`` (the top-level ``__init__.py`` re-exports everything in
``__all__``).
"""

from __future__ import annotations

from core_types.ir.credentials import IRCredentialRef, ResolvedCredential
from core_types.ir.definition import IRAgentDefinition, IRMcpServerRef, IRSubAgentRef
from core_types.ir.edges import EdgeId, IREdge, IRPort, NodeId, PortKind
from core_types.ir.guardrails import GuardrailAction, GuardrailKind, IRGuardrail
from core_types.ir.memory import IRMemoryStore, MemoryKind
from core_types.ir.nodes import (
    IRCodeExecuteNode,
    IRFanInNode,
    IRFanOutNode,
    IRGuardrailNode,
    IRHitlNode,
    IRHttpCallNode,
    IRLlmNode,
    IRMemoryReadNode,
    IRMemoryWriteNode,
    IRNode,
    IRRouterCondition,
    IRRouterNode,
    IRSubAgentNode,
    IRSubgraphNode,
    IRToolNode,
    IRTransformNode,
    NodeKind,
)
from core_types.ir.runtime import (
    AgentTimeoutAction,
    ExecutionMode,
    FailTimeoutAction,
    IRRuntimeConfig,
    IRTimeout,
    NodeTimeoutAction,
    TimeoutAction,
)
from core_types.ir.state import IRStateField, IRStateSchema, ReducerKind
from core_types.ir.tools import IRMcpToolRef, IRTool

__all__ = [
    # Root definition
    "IRAgentDefinition",
    "IRMcpServerRef",
    "IRSubAgentRef",
    # Nodes — abstract base
    "IRNode",
    # Nodes — concrete kinds
    "IRCodeExecuteNode",
    "IRFanInNode",
    "IRFanOutNode",
    "IRGuardrailNode",
    "IRHitlNode",
    "IRHttpCallNode",
    "IRLlmNode",
    "IRMemoryReadNode",
    "IRMemoryWriteNode",
    "IRRouterCondition",
    "IRRouterNode",
    "IRSubAgentNode",
    "IRSubgraphNode",
    "IRToolNode",
    "IRTransformNode",
    # Edges and ports
    "IREdge",
    "IRPort",
    "PortKind",
    # Tools
    "IRMcpToolRef",
    "IRTool",
    # Memory stores
    "IRMemoryStore",
    "MemoryKind",
    # Guardrails
    "GuardrailAction",
    "GuardrailKind",
    "IRGuardrail",
    # Runtime config
    "AgentTimeoutAction",
    "ExecutionMode",
    "FailTimeoutAction",
    "IRRuntimeConfig",
    "IRTimeout",
    "NodeTimeoutAction",
    "TimeoutAction",
    # Credentials
    "IRCredentialRef",
    "ResolvedCredential",
    # State schema
    "IRStateField",
    "IRStateSchema",
    "ReducerKind",
    # Enums
    "NodeKind",
    # Re-exported ids (for convenience in consumers that import from core_types.ir)
    "EdgeId",
    "NodeId",
]
