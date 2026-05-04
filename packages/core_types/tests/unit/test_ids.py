"""Unit tests for core_types.ids.

Tests NewType identity: all id types are plain str at runtime, and their
string equality holds. Also verifies that all expected newtypes are present.

Sections
--------
- NewType identity  — NewType instances are str at runtime
- String equality   — WorkspaceId("abc") == "abc" holds
- All newtypes exported

Test strategy
-------------
- Pure Python — NewType is erased at runtime, so tests are string-equality
  checks. Type-checker tests (mixing WorkspaceId with AgentId) are not
  possible at pytest runtime — they live in mypy strict mode.
"""

from __future__ import annotations

from core_types.ids import (
    AgentId,
    AgentVersionId,
    CheckpointId,
    CredentialId,
    DeploymentId,
    EdgeId,
    GroupId,
    McpServerId,
    NodeId,
    RequestId,
    RoleId,
    RunId,
    SessionId,
    TaskId,
    UserId,
    WorkspaceId,
)


class TestNewTypeIdentity:
    """NewType values are str instances at runtime — type erasure confirmed."""

    async def test_workspace_id_is_str(self) -> None:
        """WorkspaceId("abc") is a plain str at runtime."""
        wid = WorkspaceId("ws-01ABC")
        assert isinstance(wid, str)

    async def test_agent_id_is_str(self) -> None:
        assert isinstance(AgentId("ag-01"), str)

    async def test_agent_version_id_is_str(self) -> None:
        assert isinstance(AgentVersionId("av-01"), str)

    async def test_node_id_is_str(self) -> None:
        assert isinstance(NodeId("nd-01"), str)

    async def test_edge_id_is_str(self) -> None:
        assert isinstance(EdgeId("ed-01"), str)

    async def test_run_id_is_str(self) -> None:
        assert isinstance(RunId("run-01"), str)


class TestStringEquality:
    """NewType instances compare equal to their underlying str values."""

    async def test_workspace_id_equals_underlying_str(self) -> None:
        wid = WorkspaceId("abc")
        assert wid == "abc"

    async def test_user_id_equals_underlying_str(self) -> None:
        uid = UserId("u-123")
        assert uid == "u-123"

    async def test_agent_id_equals_underlying_str(self) -> None:
        aid = AgentId("a-456")
        assert aid == "a-456"

    async def test_checkpoint_id_equals_underlying_str(self) -> None:
        cid = CheckpointId("cp-789")
        assert cid == "cp-789"

    async def test_node_id_equals_underlying_str(self) -> None:
        nid = NodeId("node-001")
        assert nid == "node-001"


class TestAllNewTypesPresent:
    """All expected NewType identifiers can be imported and constructed."""

    async def test_all_constructible(self) -> None:
        """All 16 id NewTypes can be constructed from a plain string."""
        constructors = [
            WorkspaceId, UserId, AgentId, AgentVersionId, DeploymentId,
            CredentialId, McpServerId, RunId, CheckpointId, RoleId,
            GroupId, SessionId, RequestId, TaskId, NodeId, EdgeId,
        ]
        for ctor in constructors:
            val = ctor("test-value")
            assert val == "test-value", f"{ctor.__name__} should equal its underlying str"
