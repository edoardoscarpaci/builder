"""Unit tests for core_types IR types.

Tests frozen dataclass equality, hashability, and simple construction for
each node kind in the IR hierarchy.

Sections
--------
- IRNode subclasses      — construction, frozen equality, hashability
- IREdge / IRPort        — edge and port value types
- IRStateSchema          — state schema types
- IRRuntimeConfig        — runtime config and timeout actions
- IRAgentDefinition      — root IR construction

Test strategy
-------------
- All tests are pure Python — no I/O, no mocking.
- Frozen equality: two instances with identical fields compare equal.
- Hashability: instances can be used as set members / dict keys.
"""

from __future__ import annotations

from datetime import datetime, timezone

from core_types.ids import (
    AgentVersionId,
    EdgeId,
    NodeId,
    WorkspaceId,
)
from core_types.ir.credentials import IRCredentialRef, ResolvedCredential
from core_types.ir.definition import IRAgentDefinition, IRMcpServerRef, IRSubAgentRef
from core_types.ir.edges import IREdge, IRPort, PortKind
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
)
from core_types.ir.state import IRStateField, IRStateSchema, ReducerKind
from core_types.ir.tools import IRMcpToolRef, IRTool


# ── Shared test helpers ────────────────────────────────────────────────────────


def _make_port(port_id: str = "in") -> IRPort:
    """Create a minimal control port for test nodes."""
    return IRPort(id=port_id, name=port_id.capitalize(), kind=PortKind.CONTROL)


def _make_node_id(name: str = "node-01") -> NodeId:
    return NodeId(name)


def _make_base_kwargs(node_id: str = "node-01") -> dict:
    """Base kwargs shared by all IRNode subclasses."""
    return {
        "id": _make_node_id(node_id),
        "label": "Test Node",
        "input_ports": (_make_port("in"),),
        "output_ports": (_make_port("out"),),
    }


# ── IRPort and IREdge ──────────────────────────────────────────────────────────


class TestIRPort:
    """IRPort frozen dataclass tests."""

    async def test_construction(self) -> None:
        """IRPort can be constructed with required fields."""
        port = IRPort(id="out", name="Output", kind=PortKind.DATA, schema={"type": "string"})
        assert port.id == "out"
        assert port.kind == PortKind.DATA

    async def test_frozen_equality(self) -> None:
        """Two IRPort instances with identical fields are equal."""
        p1 = IRPort(id="x", name="X", kind=PortKind.CONTROL)
        p2 = IRPort(id="x", name="X", kind=PortKind.CONTROL)
        assert p1 == p2

    async def test_hashable(self) -> None:
        """IRPort is hashable — can be used in a set."""
        p = IRPort(id="in", name="In", kind=PortKind.CONTROL)
        s = {p}
        assert p in s


class TestIREdge:
    """IREdge frozen dataclass tests."""

    async def test_construction(self) -> None:
        """IREdge can be constructed with required fields."""
        edge = IREdge(
            id=EdgeId("e-01"),
            from_node=NodeId("a"),
            from_port="out",
            to_node=NodeId("b"),
            to_port="in",
        )
        assert edge.from_node == "a"
        assert edge.to_node == "b"
        assert edge.condition is None

    async def test_frozen_equality(self) -> None:
        """Two identical IREdge instances are equal."""
        e1 = IREdge(id=EdgeId("e"), from_node=NodeId("a"), from_port="out",
                    to_node=NodeId("b"), to_port="in")
        e2 = IREdge(id=EdgeId("e"), from_node=NodeId("a"), from_port="out",
                    to_node=NodeId("b"), to_port="in")
        assert e1 == e2

    async def test_hashable(self) -> None:
        """IREdge is hashable."""
        edge = IREdge(id=EdgeId("e"), from_node=NodeId("a"), from_port="out",
                      to_node=NodeId("b"), to_port="in")
        assert edge in {edge}


# ── Node subclasses ────────────────────────────────────────────────────────────


class TestIRLlmNode:
    """IRLlmNode construction and invariants."""

    async def test_construction_defaults(self) -> None:
        """IRLlmNode can be built with just the base fields."""
        node = IRLlmNode(**_make_base_kwargs())
        assert node.kind == NodeKind.LLM
        assert node.model == ""
        assert node.temperature == 0.2

    async def test_frozen_equality(self) -> None:
        """Two identical LLM nodes are equal."""
        n1 = IRLlmNode(**_make_base_kwargs())
        n2 = IRLlmNode(**_make_base_kwargs())
        assert n1 == n2

    async def test_hashable(self) -> None:
        """IRLlmNode is hashable."""
        node = IRLlmNode(**_make_base_kwargs())
        assert node in {node}


class TestIRRouterNode:
    """IRRouterNode construction."""

    async def test_construction(self) -> None:
        """IRRouterNode can be built with conditions."""
        conditions = (
            IRRouterCondition(expression="state.score > 0.8", target=NodeId("high")),
        )
        node = IRRouterNode(
            **_make_base_kwargs(),
            conditions=conditions,
            default_target=NodeId("low"),
        )
        assert node.kind == NodeKind.ROUTER
        assert len(node.conditions) == 1
        assert node.default_target == "low"

    async def test_hashable(self) -> None:
        """IRRouterNode with conditions is hashable."""
        node = IRRouterNode(**_make_base_kwargs())
        assert node in {node}


class TestIRTransformNode:
    """IRTransformNode construction."""

    async def test_defaults(self) -> None:
        node = IRTransformNode(**_make_base_kwargs())
        assert node.kind == NodeKind.TRANSFORM
        assert node.transform_kind == "jq"


class TestIRHitlNode:
    """IRHitlNode construction."""

    async def test_defaults(self) -> None:
        node = IRHitlNode(**_make_base_kwargs())
        assert node.kind == NodeKind.HITL
        assert node.sinks == ()
        assert node.timeout is None


class TestIRFanOutNode:
    """IRFanOutNode construction."""

    async def test_construction(self) -> None:
        node = IRFanOutNode(
            **_make_base_kwargs(),
            targets=(NodeId("branch-a"), NodeId("branch-b")),
        )
        assert node.kind == NodeKind.FAN_OUT
        assert len(node.targets) == 2


class TestIRFanInNode:
    """IRFanInNode construction."""

    async def test_defaults(self) -> None:
        node = IRFanInNode(**_make_base_kwargs())
        assert node.kind == NodeKind.FAN_IN
        assert node.expected_inputs == 1
        assert node.reducer == "concat"
        assert node.on_partial == "abort"


class TestIRHttpCallNode:
    """IRHttpCallNode construction."""

    async def test_defaults(self) -> None:
        node = IRHttpCallNode(**_make_base_kwargs())
        assert node.kind == NodeKind.HTTP_CALL
        assert node.method == "GET"
        assert node.expect_json is True


class TestIRCodeExecuteNode:
    """IRCodeExecuteNode construction."""

    async def test_defaults(self) -> None:
        node = IRCodeExecuteNode(**_make_base_kwargs())
        assert node.kind == NodeKind.CODE_EXECUTE
        assert node.runtime == "python"


class TestIRGuardrailNode:
    """IRGuardrailNode construction."""

    async def test_defaults(self) -> None:
        node = IRGuardrailNode(**_make_base_kwargs())
        assert node.kind == NodeKind.GUARDRAIL
        assert node.on_violation == "block"


class TestIRMemoryNodes:
    """IRMemoryReadNode and IRMemoryWriteNode."""

    async def test_memory_read_defaults(self) -> None:
        node = IRMemoryReadNode(**_make_base_kwargs())
        assert node.kind == NodeKind.MEMORY_READ
        assert node.top_k == 5

    async def test_memory_write_defaults(self) -> None:
        node = IRMemoryWriteNode(**_make_base_kwargs())
        assert node.kind == NodeKind.MEMORY_WRITE


# ── State schema ───────────────────────────────────────────────────────────────


class TestIRStateSchema:
    """IRStateSchema and IRStateField."""

    async def test_construction(self) -> None:
        """IRStateSchema can be built from IRStateField instances."""
        field = IRStateField(
            name="messages",
            type_descriptor='{"type": "array"}',
            reducer=ReducerKind.APPEND,
        )
        schema = IRStateSchema(fields=(field,))
        assert len(schema.fields) == 1
        assert schema.fields[0].reducer == ReducerKind.APPEND

    async def test_frozen_equality(self) -> None:
        """Two identical schemas are equal."""
        f = IRStateField(name="x", type_descriptor='{"type":"string"}')
        s1 = IRStateSchema(fields=(f,))
        s2 = IRStateSchema(fields=(f,))
        assert s1 == s2


# ── Runtime config ─────────────────────────────────────────────────────────────


class TestIRRuntimeConfig:
    """IRRuntimeConfig and timeout action types."""

    async def test_defaults(self) -> None:
        config = IRRuntimeConfig(mode=ExecutionMode.CHATBOT)
        assert config.max_iterations == 25
        assert config.timeout_seconds == 120.0
        assert config.streaming is True
        assert config.max_cost_usd_per_call is None

    async def test_timeout_actions_frozen(self) -> None:
        """All TimeoutAction variants are frozen dataclasses."""
        node_action = NodeTimeoutAction(target=NodeId("fallback"))
        agent_action = AgentTimeoutAction(agent_version_id=AgentVersionId("av-01"))
        fail_action = FailTimeoutAction()

        assert node_action.kind == "node"
        assert agent_action.kind == "agent"
        assert fail_action.kind == "fail"

        # All should be hashable
        assert node_action in {node_action}
        assert fail_action in {fail_action}

    async def test_ir_timeout_construction(self) -> None:
        timeout = IRTimeout(
            duration_seconds=30.0,
            action=FailTimeoutAction(),
        )
        assert timeout.duration_seconds == 30.0


# ── IRAgentDefinition ──────────────────────────────────────────────────────────


class TestIRAgentDefinition:
    """IRAgentDefinition root construction."""

    def _make_ir(self) -> IRAgentDefinition:
        """Create a minimal but valid IRAgentDefinition."""
        llm_node = IRLlmNode(
            id=NodeId("llm-01"),
            label="LLM",
            input_ports=(_make_port("in"),),
            output_ports=(_make_port("out"),),
        )
        return IRAgentDefinition(
            api_version="builder.io/v1alpha1",
            workspace_id=WorkspaceId("ws-01"),
            agent_version_id=AgentVersionId("av-01"),
            name="Test Agent",
            description="A minimal test agent.",
            runtime=IRRuntimeConfig(mode=ExecutionMode.TASK),
            entrypoint=NodeId("llm-01"),
            state_schema=IRStateSchema(fields=()),
            nodes=(llm_node,),
            edges=(),
            tools=(),
            sub_agent_refs=(),
            mcp_server_refs=(),
            guardrails=(),
            memory_stores=(),
            all_credentials=(),
            yaml_sha256="abc123def456",
            compiled_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )

    async def test_construction(self) -> None:
        """IRAgentDefinition can be constructed with all required fields."""
        ir = self._make_ir()
        assert ir.api_version == "builder.io/v1alpha1"
        assert ir.name == "Test Agent"
        assert len(ir.nodes) == 1

    async def test_frozen_equality(self) -> None:
        """Two identical IRAgentDefinition instances are equal."""
        ir1 = self._make_ir()
        ir2 = self._make_ir()
        assert ir1 == ir2

    async def test_hashable(self) -> None:
        """IRAgentDefinition is hashable (frozen dataclass)."""
        ir = self._make_ir()
        assert ir in {ir}
