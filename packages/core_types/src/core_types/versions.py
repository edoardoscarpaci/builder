"""core_types.versions — API and spec version constants for the platform.

These constants are checked at YAML parse time and at inter-service handshakes.
A mismatch triggers either a compatibility branch or an explicit refusal with
a human-readable error.

DESIGN: Final constants rather than an Enum
    ✅ Plain str comparison at runtime — no unpacking needed.
    ✅ Easy to forward-declare in YAML: ``apiVersion: builder.io/v1alpha1``.
    ❌ No exhaustive switching — all version branching must be manual if-else.
"""

from __future__ import annotations

from typing import Final

# ── Platform IR version ────────────────────────────────────────────────────────

IR_API_VERSION: Final[str] = "builder.io/v1alpha1"
"""The ``apiVersion`` field expected in all agent definition YAML files.

Checked by the compiler's ParsePhase. An unknown version triggers a
``CompileError`` with a diagnostic pointing at the version mismatch.
"""

# ── External protocol versions ─────────────────────────────────────────────────

A2A_VERSION: Final[str] = "1.0.0"
"""Agent-to-Agent (A2A) protocol version implemented by this release.

Sent in the ``X-A2A-Version`` header and in the agent card. Remote agents
that require a higher version will reject calls with a 400/422.
"""

MCP_VERSION: Final[str] = "2025-11-25"
"""MCP (Model Context Protocol) spec date string implemented by this release.

Used in Streamable HTTP handshakes with MCP servers. Format is ISO date.
"""

# ── Database schema version ────────────────────────────────────────────────────

SCHEMA_VERSION: Final[str] = "0001"
"""Current database migration version (4-digit zero-padded integer string).

Bumped whenever a new Alembic migration is added. Checked at runtime startup
to ensure the running migration set matches the code.
"""
