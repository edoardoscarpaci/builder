"""Unit tests for core_types.versions — golden tests for version constants.

These are intentionally strict: any change to these constants will break
these tests. That is the intent — these are the canonical values that
every YAML file, inter-service handshake, and protocol negotiation depends on.

Test strategy
-------------
- Golden tests: exact string comparison against declared values.
- If a version must change, update the constant AND this test intentionally.
"""

from __future__ import annotations

from core_types.versions import A2A_VERSION, IR_API_VERSION, MCP_VERSION, SCHEMA_VERSION


class TestVersionConstants:
    """Golden tests asserting exact version constant values."""

    async def test_ir_api_version(self) -> None:
        """IR_API_VERSION is the expected builder.io YAML apiVersion."""
        assert IR_API_VERSION == "builder.io/v1alpha1"

    async def test_a2a_version(self) -> None:
        """A2A_VERSION matches the implemented A2A protocol version."""
        assert A2A_VERSION == "1.0.0"

    async def test_mcp_version(self) -> None:
        """MCP_VERSION matches the implemented MCP spec date."""
        assert MCP_VERSION == "2025-11-25"

    async def test_schema_version(self) -> None:
        """SCHEMA_VERSION is the expected zero-padded migration version."""
        assert SCHEMA_VERSION == "0001"

    async def test_all_versions_are_strings(self) -> None:
        """All version constants are str instances (not bytes or int)."""
        for value in (IR_API_VERSION, A2A_VERSION, MCP_VERSION, SCHEMA_VERSION):
            assert isinstance(value, str), f"{value!r} is not a str"
