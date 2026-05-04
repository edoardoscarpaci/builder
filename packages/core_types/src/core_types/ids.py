"""core_types.ids — Typed NewType identifiers for every entity in the platform.

Every entity that has a persistent identity gets its own ``NewType`` here.
This lets the type checker catch "passed a ``UserId`` where an ``AgentId``
is expected" errors that plain ``str`` would silently allow.

DESIGN: NewType over UUID/str subclass
    ✅ Zero runtime overhead — NewType is erased at runtime; the value IS a str.
    ✅ Sortable: all IDs are ULID strings (Crockford base32, 26 chars, monotonically
       sortable by creation time). The factory lives in ``providify_extensions.id_factory``
       to keep this package stdlib-only.
    ✅ Compatible with every str-accepting API (JSON, psycopg, httpx, etc.) with no casting.
    ❌ ``isinstance(x, AgentId)`` is always True if x is a str — runtime checks cannot
       distinguish NewTypes. Use the type checker.

Usage::

    from core_types.ids import AgentId, WorkspaceId
    from providify_extensions.id_factory import new_id

    agent_id = AgentId(new_id())
    workspace_id = WorkspaceId("01HXYZ...")
"""

from __future__ import annotations

from typing import NewType

# ── Entity identifiers ─────────────────────────────────────────────────────────

WorkspaceId = NewType("WorkspaceId", str)
"""Unique identifier for a workspace (tenant)."""

UserId = NewType("UserId", str)
"""Unique identifier for a user account."""

AgentId = NewType("AgentId", str)
"""Unique identifier for an agent definition (logical entity)."""

AgentVersionId = NewType("AgentVersionId", str)
"""Unique identifier for a specific published version of an agent."""

DeploymentId = NewType("DeploymentId", str)
"""Unique identifier for a deployment (mapping an agent version to an endpoint)."""

CredentialId = NewType("CredentialId", str)
"""Unique identifier for a credential record."""

McpServerId = NewType("McpServerId", str)
"""Unique identifier for a registered MCP server."""

RunId = NewType("RunId", str)
"""Unique identifier for a single agent execution run."""

CheckpointId = NewType("CheckpointId", str)
"""Unique identifier for a HITL checkpoint within a run."""

RoleId = NewType("RoleId", str)
"""Unique identifier for an RBAC role definition."""

GroupId = NewType("GroupId", str)
"""Unique identifier for a user group."""

SessionId = NewType("SessionId", str)
"""Unique identifier for an authenticated browser/API session."""

RequestId = NewType("RequestId", str)
"""Unique identifier for a single HTTP or NATS request (correlation)."""

TaskId = NewType("TaskId", str)
"""Unique identifier for an A2A task."""

# ── Graph element identifiers ──────────────────────────────────────────────────

NodeId = NewType("NodeId", str)
"""Unique identifier for a node in the agent graph IR."""

EdgeId = NewType("EdgeId", str)
"""Unique identifier for an edge in the agent graph IR."""
