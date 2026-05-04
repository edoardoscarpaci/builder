"""core_types.ir.edges — IR edge and port types.

Edges connect output ports of one node to input ports of another, forming
the execution graph. Ports are the typed connection points on each node.

DESIGN: explicit ports vs. implicit edge-only connections
    Explicit ports give the TypeCheckPhase a surface to validate: it can verify
    that the schema of a DATA port's output matches the schema of the downstream
    input port.
    ✅ Catches schema mismatches at compile time.
    ✅ Self-documenting — each node declares its exact interface.
    ❌ More verbose YAML for simple single-port nodes.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from core_types.ids import EdgeId, NodeId


class PortKind(StrEnum):
    """What kind of value a port carries.

    Attributes:
        CONTROL: Drives execution order only — no data payload.
            Used for sequencing nodes that don't need to pass a value.
        DATA: Carries a typed value. The ``schema`` field on the port
            contains the JSON Schema that describes the value.
    """

    CONTROL = "control"
    DATA = "data"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRPort:
    """An input or output port on a node.

    Ports are the connection points for edges. Each node declares its ports
    explicitly, and the compiler uses them to validate edge connectivity.

    Attributes:
        id: Unique identifier within the node (e.g., ``"default"``,
            ``"out_a"``, ``"in_messages"``).
        name: Human-readable label shown in the Studio visual editor.
        kind: Whether this port carries execution control or a typed data value.
        schema: JSON Schema dict for DATA ports. ``None`` for CONTROL ports.
            The compiler checks that connected DATA ports have compatible schemas.
        required: Whether this port must be connected. Unconnected required
            ports are a compile error.

    Example::

        out_port = IRPort(
            id="out",
            name="Output",
            kind=PortKind.DATA,
            schema={"type": "object"},
        )
    """

    id: str
    name: str
    kind: PortKind
    schema: dict[str, object] | None = None
    required: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class IREdge:
    """A directed edge connecting two nodes via their ports.

    Edges define the execution flow of the agent graph. Control edges drive
    sequencing; data edges carry typed values between nodes.

    Attributes:
        id: Unique identifier for this edge within the agent definition.
        from_node: The source node's id.
        from_port: The source port id on the from_node.
        to_node: The destination node's id.
        to_port: The destination port id on the to_node.
        condition: Optional expression evaluated at runtime to determine
            whether this edge is traversed. ``None`` means always traverse.
            Used by ROUTER nodes to express conditional routing via edges
            rather than embedded ``IRRouterCondition`` objects.

    Edge cases:
        - Self-loops (``from_node == to_node``) are detected and rejected by
          the compiler's CycleError check in the synchronous path.
        - ``condition`` expressions use the same ABAC expression syntax as
          ``IRRouterCondition.expression``.

    Example::

        edge = IREdge(
            id=EdgeId("edge-01"),
            from_node=NodeId("llm-node"),
            from_port="out",
            to_node=NodeId("router-node"),
            to_port="in",
        )
    """

    id: EdgeId
    from_node: NodeId
    from_port: str
    to_node: NodeId
    to_port: str
    condition: str | None = None
