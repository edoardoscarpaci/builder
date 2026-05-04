"""core_types.ir.memory — Memory store reference types.

Memory stores represent external memory backends (vector, key-value, episodic)
that an agent can read from and write to during a run. This module defines
the reference type that appears in the IR — the actual client is provided
by the ``memory`` package and resolved by the runner.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class MemoryKind(StrEnum):
    """Kind of memory store backend.

    Attributes:
        VECTOR: Dense vector similarity search (e.g., pgvector, Qdrant).
        KV: Key-value store for structured or unstructured data.
        EPISODIC: Time-ordered episodic memory for long-term context retrieval.
    """

    VECTOR = "vector"
    KV = "kv"
    EPISODIC = "episodic"


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMemoryStore:
    """Reference to a memory store used by the agent.

    Appears in ``IRAgentDefinition.memory_stores`` and is referenced by
    ``IRMemoryReadNode.store_id`` and ``IRMemoryWriteNode.store_id``.

    Attributes:
        id: Unique id within the agent definition (e.g., ``"long-term"``).
            Referenced by memory read/write nodes.
        kind: The type of memory backend to use.
        namespace: Namespace prefix for isolating this agent's data within
            the shared backend (e.g., ``"ws_abc123/agent_xyz"``).
        embedding_model: Model id used to embed content before storage.
            Required when ``kind == MemoryKind.VECTOR``; ``None`` for KV/episodic.
            The runner fetches the embedder via the memory package.

    Edge cases:
        - ``embedding_model`` is required for VECTOR stores. The compiler
          raises a diagnostic if it is ``None`` and the kind is VECTOR.
        - Multiple stores of the same kind are allowed (e.g., short-term and
          long-term vector stores). They are distinguished by ``id``.

    Example::

        store = IRMemoryStore(
            id="long-term",
            kind=MemoryKind.VECTOR,
            namespace="ws_abc/agent_xyz",
            embedding_model="text-embedding-3-small",
        )
    """

    id: str
    kind: MemoryKind
    namespace: str
    embedding_model: str | None = None
