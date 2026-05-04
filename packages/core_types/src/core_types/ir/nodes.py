"""core_types.ir.nodes — IR node type hierarchy.

Nodes are the execution units of an agent graph. Each node kind is a frozen
dataclass subclassing ``IRNode``. The runner dispatches on ``node.kind`` to
select the appropriate executor.

DESIGN: frozen dataclass hierarchy with ABC
    ✅ ``IRNode`` is abstract — the runner can never instantiate a bare node by
       accident. Concrete subclasses carry all execution-relevant fields.
    ✅ ``frozen=True, slots=True, kw_only=True`` on every class: hashable,
       memory-efficient, and impossible to mutate after construction.
    ✅ ``from __future__ import annotations`` + TYPE_CHECKING guard for the
       recursive ``IRSubgraphNode.inner: IRAgentDefinition`` reference avoids
       a circular import at runtime — ``ir.definition`` imports ``ir.nodes``,
       so we cannot import ``ir.definition`` back at module level.
    ❌ ``isinstance`` checks on abstract ABC subclasses require the full MRO
       to be intact — do not bypass ``__init_subclass__`` or use ``__new__`` tricks.

Thread safety:  ✅ All node instances are immutable frozen dataclasses.
Async safety:   ✅ Immutable — safe to share across concurrent coroutines.
"""

from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from core_types.ids import AgentVersionId, NodeId
from core_types.ir.credentials import IRCredentialRef
from core_types.ir.edges import IRPort
from core_types.ir.runtime import IRTimeout

if TYPE_CHECKING:
    # Imported only for the type checker — avoids the circular import:
    # ir.definition → ir.nodes → ir.definition (would be circular at runtime).
    # With ``from __future__ import annotations``, the annotation is a string
    # at runtime and the circular reference is never evaluated.
    from core_types.ir.definition import IRAgentDefinition


# ── Node kind enum ─────────────────────────────────────────────────────────────


class NodeKind(StrEnum):
    """Discriminator for the node type hierarchy.

    Each member corresponds to exactly one frozen dataclass subclass of
    ``IRNode``. The runner uses ``node.kind`` to dispatch to the right executor.
    """

    LLM = "llm"
    ROUTER = "router"
    TRANSFORM = "transform"
    HITL = "hitl"
    MEMORY_READ = "memory_read"
    MEMORY_WRITE = "memory_write"
    FAN_OUT = "fan_out"
    FAN_IN = "fan_in"
    SUBGRAPH = "subgraph"
    SUBAGENT = "subagent"
    TOOL = "tool"
    HTTP_CALL = "http_call"
    CODE_EXECUTE = "code_execute"
    GUARDRAIL = "guardrail"


# ── Abstract base ──────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class IRNode(ABC):
    """Abstract base for all IR nodes.

    Every concrete node kind is a frozen dataclass subclass. The runner
    dispatches on ``node.kind`` to select the appropriate executor strategy.

    Attributes:
        id: Unique identifier within the agent definition.
        label: Short display name shown in the Studio visual editor.
        description: Optional long-form description for documentation.
        kind: Node kind discriminator. Set by each concrete subclass as a
            field default — do NOT override when constructing.
        input_ports: All input ports. Edges connect to these.
        output_ports: All output ports. Edges originate from these.

    Thread safety:  ✅ Immutable frozen dataclass.
    Async safety:   ✅ Immutable — safe across concurrent coroutines.
    """

    id: NodeId
    label: str
    description: str = ""
    kind: NodeKind
    input_ports: tuple[IRPort, ...]
    output_ports: tuple[IRPort, ...]


# ── Router helper ──────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class IRRouterCondition:
    """A single conditional branch in a router node.

    Conditions are evaluated in declaration order. The first matching
    condition wins; the ``default_target`` is used if none match.

    Attributes:
        expression: ABAC-style boolean expression evaluated against the
            current agent state (e.g., ``"state.score > 0.8"``).
        target: The node to transfer control to if this condition is true.
    """

    expression: str
    target: NodeId


# ── Concrete node types ────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class IRLlmNode(IRNode):
    """An LLM inference node.

    Invokes an LLM provider to generate a completion or continuation.
    Tools and MCP tools can be attached to enable tool-calling flows.

    Attributes:
        kind: Always ``NodeKind.LLM``.
        model: Model identifier (e.g., ``"gpt-4o"``, ``"claude-opus-4-7"``).
        credential_ref: Reference to the API credential for this LLM vendor.
            ``None`` means use the workspace default for the model's vendor.
        system_prompt: System prompt template (may contain Jinja2 expressions
            over the state). Empty string means no system prompt.
        temperature: Sampling temperature (0.0–2.0). Defaults to 0.2.
        max_tokens: Maximum completion tokens. ``None`` means provider default.
        top_p: Nucleus sampling parameter. ``None`` means provider default.
        response_format: Output format hint (``"json_object"`` | ``"text"``).
            ``None`` means provider default.
        tool_refs: Ids of ``IRTool`` entries on this agent the node may call.
        mcp_tool_refs: Ids of MCP tools available to this node.
    """

    kind: NodeKind = NodeKind.LLM
    model: str = ""
    credential_ref: IRCredentialRef | None = None
    system_prompt: str = ""
    temperature: float = 0.2
    max_tokens: int | None = None
    top_p: float | None = None
    response_format: str | None = None
    tool_refs: tuple[str, ...] = field(default_factory=tuple)
    mcp_tool_refs: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class IRRouterNode(IRNode):
    """A conditional router node.

    Evaluates conditions in order and routes execution to the first matching
    target. Falls back to ``default_target`` if no condition matches.

    Attributes:
        kind: Always ``NodeKind.ROUTER``.
        conditions: Ordered tuple of conditions. Evaluated left-to-right.
        default_target: Node to route to when no condition matches. ``None``
            means the run fails with an unhandled routing error.
    """

    kind: NodeKind = NodeKind.ROUTER
    conditions: tuple[IRRouterCondition, ...] = field(default_factory=tuple)
    default_target: NodeId | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IRTransformNode(IRNode):
    """A data transformation node.

    Applies a deterministic transformation to the agent state or a data
    value using the specified transform language.

    Attributes:
        kind: Always ``NodeKind.TRANSFORM``.
        transform_kind: The transform language:
            ``"jq"`` | ``"jmespath"`` | ``"python_lambda"`` | ``"json_schema_validate"``.
        expression: The transform expression in the chosen language.
    """

    kind: NodeKind = NodeKind.TRANSFORM
    transform_kind: str = "jq"
    expression: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class IRHitlNode(IRNode):
    """A human-in-the-loop checkpoint node.

    Pauses execution and sends a notification to one or more human reviewers.
    Execution resumes when a human submits a decision via the HITL gateway.

    Attributes:
        kind: Always ``NodeKind.HITL``.
        message_template: Jinja2 template rendered with the current state to
            produce the notification message shown to reviewers.
        assigned_role: RBAC role whose members can respond (e.g., ``"admin"``).
            ``None`` means any authenticated user in the workspace.
        assigned_user_id: If set, only this specific user can respond.
        assigned_group_id: If set, only members of this group can respond.
        timeout: Timeout configuration. If the deadline passes without a
            decision, the action is triggered (default: fail the run).
        sinks: Notification channels to send the HITL message to
            (e.g., ``("ws", "email", "slack")``).
    """

    kind: NodeKind = NodeKind.HITL
    message_template: str = ""
    assigned_role: str | None = None
    assigned_user_id: str | None = None
    assigned_group_id: str | None = None
    timeout: IRTimeout | None = None
    sinks: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMemoryReadNode(IRNode):
    """A memory read node.

    Reads from a registered memory store and injects the results into the
    agent state. The operation kind determines how the query is executed.

    Attributes:
        kind: Always ``NodeKind.MEMORY_READ``.
        store_id: References an ``IRMemoryStore.id`` in the agent definition.
        operation: How to query the store: ``"vector"`` | ``"kv"`` | ``"episodic"``.
        namespace_template: Jinja2 template for the namespace within the store.
        top_k: Number of results to retrieve for vector similarity searches.
    """

    kind: NodeKind = NodeKind.MEMORY_READ
    store_id: str = ""
    operation: str = "vector"
    namespace_template: str = ""
    top_k: int = 5


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMemoryWriteNode(IRNode):
    """A memory write node.

    Writes content to a registered memory store. The content is derived from
    the agent state via the ``content_template``.

    Attributes:
        kind: Always ``NodeKind.MEMORY_WRITE``.
        store_id: References an ``IRMemoryStore.id`` in the agent definition.
        operation: How to write to the store: ``"vector"`` | ``"kv"`` | ``"episodic"``.
        namespace_template: Jinja2 template for the namespace within the store.
        content_template: Jinja2 template that produces the content to store.
    """

    kind: NodeKind = NodeKind.MEMORY_WRITE
    store_id: str = ""
    operation: str = "vector"
    namespace_template: str = ""
    content_template: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class IRFanOutNode(IRNode):
    """A parallel fan-out node.

    Spawns parallel execution branches targeting multiple downstream nodes.
    A corresponding ``IRFanInNode`` collects results when all branches complete.

    Attributes:
        kind: Always ``NodeKind.FAN_OUT``.
        targets: NodeIds of all parallel branches.
        concurrency_limit: Maximum branches running simultaneously.
            ``None`` means run all branches fully concurrently.
    """

    kind: NodeKind = NodeKind.FAN_OUT
    targets: tuple[NodeId, ...] = field(default_factory=tuple)
    concurrency_limit: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IRFanInNode(IRNode):
    """A parallel fan-in (join) node.

    Collects results from parallel branches spawned by an ``IRFanOutNode``
    and merges them into the state using the configured reducer.

    Attributes:
        kind: Always ``NodeKind.FAN_IN``.
        expected_inputs: How many parallel branches feed into this node.
            Must match the number of branches in the corresponding FanOut.
        reducer: How to merge branch results:
            ``"concat"`` | ``"first_winner"`` | ``"merge_dict"``.
        timeout_seconds: Maximum time to wait for all branches. ``None``
            means wait indefinitely (bounded by the run-level timeout).
        on_partial: What to do if ``timeout_seconds`` elapses with some branches
            still running: ``"abort"`` (default) | ``"proceed_with_partial"``.
    """

    kind: NodeKind = NodeKind.FAN_IN
    expected_inputs: int = 1
    reducer: str = "concat"
    timeout_seconds: float | None = None
    on_partial: str = "abort"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRSubgraphNode(IRNode):
    """A nested subgraph node.

    Embeds a complete agent definition as a subgraph within the parent graph.
    The inner graph runs in its own state scope and reports results back via
    its output ports.

    DESIGN: recursive IR embedding
        ✅ Enables reusable agent sub-routines as first-class graph elements.
        ❌ Serialised IR size grows with nesting depth. The compiler enforces
           a maximum nesting depth to prevent unbounded growth.

    Attributes:
        kind: Always ``NodeKind.SUBGRAPH``.
        inner: The complete ``IRAgentDefinition`` for the nested agent.
            Uses a TYPE_CHECKING guard to avoid the circular import
            (ir.definition → ir.nodes → ir.definition).
    """

    kind: NodeKind = NodeKind.SUBGRAPH
    # TYPE_CHECKING guard avoids the circular import at runtime.
    # With from __future__ import annotations, this annotation is a string
    # and never evaluated at class definition time.
    inner: IRAgentDefinition  # type: ignore[name-defined]


@dataclass(frozen=True, slots=True, kw_only=True)
class IRSubAgentNode(IRNode):
    """A sub-agent invocation node.

    Delegates execution to another registered agent. Can use the internal
    in-process protocol or the A2A network protocol.

    Attributes:
        kind: Always ``NodeKind.SUBAGENT``.
        sub_agent_ref: Reference to the sub-agent:
            ``"agent:<id>"`` for internal, ``"external:<url>"`` for A2A.
        protocol: Dispatch protocol: ``"internal"`` | ``"a2a"``.
    """

    kind: NodeKind = NodeKind.SUBAGENT
    sub_agent_ref: str = ""
    protocol: str = "internal"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRToolNode(IRNode):
    """A direct tool invocation node.

    Explicitly invokes a registered tool outside of an LLM tool-calling flow.
    Useful for deterministic tool calls that don't require LLM reasoning.

    Attributes:
        kind: Always ``NodeKind.TOOL``.
        tool_id: References an ``IRTool.id`` defined in the agent definition.
    """

    kind: NodeKind = NodeKind.TOOL
    tool_id: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class IRHttpCallNode(IRNode):
    """A direct HTTP call node.

    Makes a templated HTTP request to an external API. The response is placed
    into the agent state.

    Attributes:
        kind: Always ``NodeKind.HTTP_CALL``.
        method: HTTP method (``"GET"`` | ``"POST"`` | ``"PUT"`` | ``"DELETE"`` etc.).
        url_template: Jinja2 URL template rendered with the current state.
        headers_template: Tuple of (header-name, value-template) pairs.
        body_template: Jinja2 template for the request body. ``None`` for
            bodyless requests (GET, DELETE).
        credential_ref: Optional credential for authenticated APIs. ``None``
            means no authentication.
        expect_json: If True, the runner parses the response as JSON and
            injects the parsed object into state. If False, the raw response
            body (as a string) is injected.
    """

    kind: NodeKind = NodeKind.HTTP_CALL
    method: str = "GET"
    url_template: str = ""
    headers_template: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    body_template: str | None = None
    credential_ref: IRCredentialRef | None = None
    expect_json: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class IRCodeExecuteNode(IRNode):
    """A sandboxed code execution node.

    Executes a snippet of Python code with access to a subset of the agent
    state. v1 stub — codegen raises ``CodeExecuteUnsupportedError``.

    Attributes:
        kind: Always ``NodeKind.CODE_EXECUTE``.
        runtime: Execution runtime (``"python"`` only in v1).
        source: The source code to execute.
        inputs: State field names to pass into the code snippet as variables.
        outputs: State field names to set from the code snippet's return value.
    """

    kind: NodeKind = NodeKind.CODE_EXECUTE
    runtime: str = "python"
    source: str = ""
    inputs: tuple[str, ...] = field(default_factory=tuple)
    outputs: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class IRGuardrailNode(IRNode):
    """A standalone guardrail node in the execution graph.

    Unlike decorator-applied guardrails (in ``IRAgentDefinition.guardrails``),
    this node is an explicit step in the graph and receives its input via ports.

    Attributes:
        kind: Always ``NodeKind.GUARDRAIL``.
        guard_kind: The guardrail check kind string
            (e.g., ``"content_filter"``, ``"pii"``, ``"input_length"``).
        config: Key-value configuration pairs for the guardrail implementation.
        on_violation: What to do when the check fails:
            ``"block"`` (default) | ``"redact"`` | ``"warn"``.
    """

    kind: NodeKind = NodeKind.GUARDRAIL
    guard_kind: str = ""
    config: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    on_violation: str = "block"
