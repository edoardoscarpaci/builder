"""core_types.ir.guardrails — Guardrail configuration types for the IR.

Guardrails are safety checks applied to agent inputs and/or outputs. Each
guardrail has a kind (what it checks), an action (what to do on violation),
and optional configuration key-value pairs.

DESIGN: tuple of (str, str) for config rather than dict
    Frozen dataclasses with ``slots=True`` cannot have mutable dict defaults.
    A tuple of (key, value) pairs is immutable, hashable, and easy to convert:
    ``dict(guardrail.config)``. This pattern is used consistently throughout
    the IR for any key-value configuration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class GuardrailKind(StrEnum):
    """The type of check this guardrail performs.

    Attributes:
        CONTENT_FILTER: Blocks or flags content matching harm categories.
        PII: Detects or redacts personally identifiable information.
        INPUT_LENGTH: Enforces a maximum token count on inputs.
        OUTPUT_LENGTH: Enforces a maximum token count on outputs.
        TOPIC_FILTER: Blocks inputs/outputs about off-topic subjects.
        CUSTOM: A custom guardrail with implementation in a registered plugin.
    """

    CONTENT_FILTER = "content_filter"
    PII = "pii"
    INPUT_LENGTH = "input_length"
    OUTPUT_LENGTH = "output_length"
    TOPIC_FILTER = "topic_filter"
    CUSTOM = "custom"


class GuardrailAction(StrEnum):
    """What to do when a guardrail violation is detected.

    Attributes:
        BLOCK: Reject the message entirely and raise ``GuardrailViolation``.
        REDACT: Remove or mask the offending content and continue.
        WARN: Log the violation and continue without modifying content.
    """

    BLOCK = "block"
    REDACT = "redact"
    WARN = "warn"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRGuardrail:
    """A guardrail configuration applied to the agent.

    Can be applied as a decorator to the entire agent (via
    ``IRAgentDefinition.guardrails``) or as an explicit ``IRGuardrailNode``
    in the execution graph.

    Attributes:
        id: Unique id within the agent definition (e.g., ``"no-pii"``).
        kind: What this guardrail checks.
        action: What to do when the check fails.
        config: Key-value pairs for guardrail-specific configuration
            (e.g., ``(("categories", "hate,violence"),)`` for content filters).
            Use ``dict(guardrail.config)`` to convert to a dict.
        applies_to: Which direction to check: ``"input"`` (user messages),
            ``"output"`` (LLM responses), or ``"both"`` (default).

    Example::

        guardrail = IRGuardrail(
            id="no-pii",
            kind=GuardrailKind.PII,
            action=GuardrailAction.REDACT,
            config=(("entities", "EMAIL,PHONE"),),
            applies_to="both",
        )
    """

    id: str
    kind: GuardrailKind
    action: GuardrailAction
    # Immutable key-value pairs; convert with dict(guardrail.config)
    config: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    applies_to: str = "both"
