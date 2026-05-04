"""core_types.ir.state — IR state schema types.

The state schema defines the shape of the mutable state object that flows
through the agent graph during execution. Each field carries a JSON Schema
type descriptor and a reducer that controls how concurrent fan-in branches
merge their contributions.

DESIGN: explicit state schema vs. implicit conventions
    ✅ All field names and types are visible at compile time — TypeCheckPhase
       can verify that nodes referencing state fields use the correct types.
    ✅ Reducers are declared per-field — FanIn nodes know how to merge without
       ad-hoc logic.
    ❌ Authors must declare every field; there is no "any dict" escape hatch in v1.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ReducerKind(StrEnum):
    """How a fan-in node or parallel branch merges contributions to a state field.

    Attributes:
        REPLACE: Last write wins (default). Suitable for most scalar fields.
        APPEND: Concatenate lists or strings. Suitable for message history.
        MERGE: Deep-merge dicts. Suitable for nested structured data.
        SUM: Add numeric values. Suitable for counters and cost accumulators.
        MAX: Keep the maximum numeric value.
        MIN: Keep the minimum numeric value.
    """

    REPLACE = "replace"
    APPEND = "append"
    MERGE = "merge"
    SUM = "sum"
    MAX = "max"
    MIN = "min"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRStateField:
    """A single field in the agent state schema.

    Attributes:
        name: Field name as used by nodes in template expressions
            (e.g., ``"messages"``).
        type_descriptor: JSON Schema string that describes the field's type
            (e.g., ``'{"type": "array", "items": {"type": "string"}}'``).
            Validated by the compiler's TypeCheckPhase.
        reducer: How this field is merged in fan-in operations.
            Defaults to ``ReducerKind.REPLACE``.
        default_value: JSON-encoded default value (e.g., ``"[]"`` for an
            empty list). ``None`` means the field has no default and must
            be provided at the entrypoint if ``required_at_entrypoint`` is True.
        required_at_entrypoint: Whether the field must be present in the
            initial state supplied to a run. The compiler validates this
            against the agent's declared input schema.

    Example::

        messages_field = IRStateField(
            name="messages",
            type_descriptor='{"type": "array"}',
            reducer=ReducerKind.APPEND,
            default_value="[]",
            required_at_entrypoint=True,
        )
    """

    name: str
    type_descriptor: str
    reducer: ReducerKind = ReducerKind.REPLACE
    default_value: str | None = None
    required_at_entrypoint: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class IRStateSchema:
    """The complete state schema for an agent.

    Attributes:
        fields: Ordered tuple of all state fields. Order determines the
            JSON serialisation order in snapshots and API responses.

    Edge cases:
        - An empty ``fields`` tuple is valid — the agent has no persistent state
          (stateless chatbot with no memory).
        - Field names must be unique; the compiler enforces this in ValidatePhase.

    Example::

        schema = IRStateSchema(
            fields=(
                IRStateField(name="messages", type_descriptor='{"type": "array"}',
                             reducer=ReducerKind.APPEND),
                IRStateField(name="user_name", type_descriptor='{"type": "string"}'),
            )
        )
    """

    fields: tuple[IRStateField, ...]
