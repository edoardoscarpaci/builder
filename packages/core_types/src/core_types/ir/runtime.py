"""core_types.ir.runtime — Runtime configuration and timeout types.

The runtime configuration controls how the agent executor behaves: what
execution mode to use, iteration and cost limits, timeouts, and what to
do when a timeout is hit.

DESIGN: tagged union for TimeoutAction
    Using a ``Union[NodeTimeoutAction, AgentTimeoutAction, FailTimeoutAction]``
    with a ``kind: str`` discriminator rather than an Enum + payload lets each
    variant carry its own fields without a common supertype needing to be
    aware of them. Pattern-match on ``action.kind`` in the runner.
    ✅ Extensible — new action variants don't require adding nullable fields to
       a shared class.
    ❌ No static exhaustiveness check without a mypy plugin.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Union

from core_types.ids import AgentVersionId, NodeId


# ── Timeout actions (tagged union) ─────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeTimeoutAction:
    """On timeout: redirect execution to another node.

    The runner aborts the currently executing node and sends control to
    ``target``. This is useful for "too slow — use a fallback" patterns.

    Attributes:
        kind: Discriminator string — always ``"node"``.
        target: The ``NodeId`` of the node to transfer control to.
    """

    kind: str = "node"
    target: NodeId


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentTimeoutAction:
    """On timeout: invoke a fallback agent version.

    The runner aborts the current run and immediately starts a new run
    against ``agent_version_id``. Useful for "degrade to a faster, cheaper
    model" patterns.

    Attributes:
        kind: Discriminator string — always ``"agent"``.
        agent_version_id: The fallback agent version to invoke.
    """

    kind: str = "agent"
    agent_version_id: AgentVersionId


@dataclass(frozen=True, slots=True, kw_only=True)
class FailTimeoutAction:
    """On timeout: raise ``ExecutionTimeoutError`` immediately.

    The default action. Propagates to the API caller as a 504 Gateway Timeout.

    Attributes:
        kind: Discriminator string — always ``"fail"``.
    """

    kind: str = "fail"


# Tagged union — discriminate on ``.kind``
TimeoutAction = Union[NodeTimeoutAction, AgentTimeoutAction, FailTimeoutAction]
"""Union of all possible timeout action types.

Discriminate on ``.kind`` (``"node"`` | ``"agent"`` | ``"fail"``) at run time:

    match action.kind:
        case "node":    redirect to action.target
        case "agent":   invoke action.agent_version_id
        case "fail":    raise ExecutionTimeoutError
"""


# ── Timeout configuration ─────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class IRTimeout:
    """Timeout configuration with an associated action.

    Attributes:
        duration_seconds: How long to wait before triggering the action.
            Fractional seconds are supported.
        action: What to do when the timeout fires. Defaults to
            ``FailTimeoutAction`` (raises ``ExecutionTimeoutError``).

    Example::

        # Redirect to a "sorry, too slow" node after 30 s
        timeout = IRTimeout(
            duration_seconds=30.0,
            action=NodeTimeoutAction(target=NodeId("fallback-node")),
        )
    """

    duration_seconds: float
    action: TimeoutAction


# ── Execution mode ─────────────────────────────────────────────────────────────


class ExecutionMode(StrEnum):
    """How the agent executor manages the run lifecycle.

    Attributes:
        CHATBOT: Interactive, multi-turn conversation. The run stays "open"
            between user messages and can accumulate history.
        TASK: Single-shot task execution. The run completes (success or error)
            in one invocation and does not expect further user input.
    """

    CHATBOT = "chatbot"
    TASK = "task"


# ── Runtime configuration ─────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class IRRuntimeConfig:
    """Runtime execution parameters for an agent.

    Attributes:
        mode: Execution mode — ``CHATBOT`` or ``TASK``.
        max_iterations: Maximum number of graph execution steps before the
            runner raises ``ExecutionTimeoutError``. Prevents infinite loops.
            Defaults to 25.
        timeout_seconds: Wall-clock timeout for a single run. Defaults to 120.0 s.
        streaming: Whether to stream partial output tokens back to the caller.
            Requires the caller to accept ``text/event-stream``. Defaults to True.
        max_cost_usd_per_call: Optional per-call cost ceiling in USD. When set,
            the budget interceptor rejects LLM calls that would exceed it.
            ``None`` means no per-call limit (workspace-level policy still applies).

    Example::

        config = IRRuntimeConfig(
            mode=ExecutionMode.CHATBOT,
            max_iterations=50,
            timeout_seconds=60.0,
            streaming=True,
            max_cost_usd_per_call=0.10,
        )
    """

    mode: ExecutionMode
    max_iterations: int = 25
    timeout_seconds: float = 120.0
    streaming: bool = True
    max_cost_usd_per_call: float | None = None
