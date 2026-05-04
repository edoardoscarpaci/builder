"""core_types.ir.definition — The root IRAgentDefinition type.

``IRAgentDefinition`` is the canonical in-memory representation of an agent.
It is produced by the compiler from a validated YAML file and consumed by:
  - The codegen backend (translates it to a LangGraph/CrewAI project).
  - The runner (loads the generated project and wires the state graph).
  - The registry API (serves it to remote agents via the agent card).
  - The persistence layer (serialises it as JSONB in ``agent_versions.ir_snapshot``).

All credential references are fully resolved before this type is constructed.

DESIGN: fully resolved at construction time
    ✅ All credential refs are replaced with ``ResolvedCredential`` (vault path
       only — not the actual secret). The runner fetches secrets at run time.
    ✅ All sub-agent and tool references are resolved, or the compiler has raised
       a ``CompileError``. No unresolved references survive to the final IR.
    ✅ State schema is explicit — no convention-over-configuration.
    ❌ Larger in-memory representation than a lazy-resolved approach. Acceptable
       given that IRs are only loaded once per agent version per runner process.

Thread safety:  ✅ Immutable frozen dataclass.
Async safety:   ✅ Immutable — safe across concurrent coroutines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from core_types.ids import AgentVersionId, NodeId, WorkspaceId
from core_types.ir.credentials import ResolvedCredential
from core_types.ir.edges import IREdge
from core_types.ir.guardrails import IRGuardrail
from core_types.ir.memory import IRMemoryStore
from core_types.ir.nodes import IRNode
from core_types.ir.runtime import IRRuntimeConfig
from core_types.ir.state import IRStateSchema
from core_types.ir.tools import IRTool


@dataclass(frozen=True, slots=True, kw_only=True)
class IRSubAgentRef:
    """Reference to a sub-agent (internal or external).

    Used in ``IRAgentDefinition.sub_agent_refs`` to declare the sub-agents
    this agent may invoke. The runner resolves these to agent loaders at
    warm-up time.

    Attributes:
        ref: Reference string — ``"agent:<agent_version_id>"`` for internal
            agents, ``"external:<url>"`` for A2A-protocol agents.
        protocol: Dispatch protocol: ``"internal"`` (in-process runner call)
            or ``"a2a"`` (A2A network protocol).
    """

    ref: str
    protocol: str = "internal"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMcpServerRef:
    """Reference to an MCP server used by the agent.

    Used in ``IRAgentDefinition.mcp_server_refs``. The MCP client fetches
    tool catalogs from each listed server at agent load time.

    Attributes:
        server_id: The registered MCP server id (references the workspace's
            server registry).
        display_name: Human-readable label for Studio display.
    """

    server_id: str
    display_name: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class IRAgentDefinition:
    """The canonical IR. Produced by the compiler from validated YAML.

    This is the single source of truth for how an agent version will behave.
    Every field is fully resolved and validated by the compiler before this
    object is constructed.

    Attributes:
        api_version: The IR schema version (e.g., ``"builder.io/v1alpha1"``).
            Checked by the runner at load time to ensure compatibility.
        workspace_id: The workspace this agent version belongs to.
        agent_version_id: The unique identifier for this specific version.
        name: Human-readable agent name.
        description: Agent description (shown in Studio and the agent card).
        runtime: Execution parameters (mode, timeout, cost limits).
        entrypoint: The ``NodeId`` of the first node to execute in a run.
        state_schema: The complete state schema for this agent.
        nodes: All nodes in the execution graph. Order is not significant;
            the executor traverses via edges.
        edges: All directed edges in the execution graph.
        tools: All inline tool definitions available to LLM nodes.
        sub_agent_refs: All sub-agents this agent may invoke.
        mcp_server_refs: All MCP servers this agent uses.
        guardrails: Agent-level guardrails applied as decorators.
        memory_stores: All memory stores this agent reads/writes.
        all_credentials: Deduplicated union of all resolved credentials used
            by any node in the graph. The runner pre-fetches these at load time.
        yaml_sha256: SHA-256 hex digest of the source YAML. Used to detect
            stale IR snapshots and trigger recompilation.
        compiled_at: UTC timestamp of when the compiler produced this IR.

    Example::

        ir = IRAgentDefinition(
            api_version="builder.io/v1alpha1",
            workspace_id=WorkspaceId("ws-01ABC"),
            agent_version_id=AgentVersionId("av-01DEF"),
            name="My Agent",
            description="A simple echo agent.",
            runtime=IRRuntimeConfig(mode=ExecutionMode.CHATBOT),
            entrypoint=NodeId("llm-node"),
            state_schema=IRStateSchema(fields=()),
            nodes=(llm_node,),
            edges=(),
            tools=(),
            sub_agent_refs=(),
            mcp_server_refs=(),
            guardrails=(),
            memory_stores=(),
            all_credentials=(),
            yaml_sha256="abc123...",
            compiled_at=datetime.now(timezone.utc),
        )
    """

    api_version: str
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
    # Deduplicated union of all credentials referenced by any node.
    # Pre-fetched at agent load time to avoid per-node vault round trips.
    all_credentials: tuple[ResolvedCredential, ...]
    yaml_sha256: str
    compiled_at: datetime
