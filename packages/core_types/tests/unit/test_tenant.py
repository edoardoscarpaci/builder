"""Unit tests for core_types.tenant.

Tests TenantContext construction, workspace_id_safe() transformation,
and immutability (frozen dataclass).

Sections
--------
- TenantContext construction — valid construction with all fields
- workspace_id_safe()       — lowercase and hyphen→underscore transformation
- Frozen/hashable           — frozen dataclass invariants

Test strategy
-------------
- Pure Python — no mocking, no I/O.
"""

from __future__ import annotations

import pytest

from core_types.ids import UserId, WorkspaceId
from core_types.tenant import Plan, RbacRole, Region, TenantContext


def _make_ctx(
    workspace_id: str = "ws-01ABCDEF",
    user_id: str = "usr-01ABCDEF",
    region: Region = Region.US,
    plan: Plan = Plan.TEAM,
    rbac_roles: tuple[RbacRole, ...] = (RbacRole.DEVELOPER,),
) -> TenantContext:
    """Helper to create a TenantContext with sensible defaults."""
    return TenantContext(
        workspace_id=WorkspaceId(workspace_id),
        user_id=UserId(user_id),
        region=region,
        plan=plan,
        rbac_roles=rbac_roles,
    )


class TestTenantContextConstruction:
    """TenantContext can be constructed and has correct field values."""

    async def test_basic_construction(self) -> None:
        """TenantContext can be created with required fields only."""
        ctx = _make_ctx()
        assert ctx.workspace_id == "ws-01ABCDEF"
        assert ctx.user_id == "usr-01ABCDEF"
        assert ctx.region == Region.US
        assert ctx.plan == Plan.TEAM
        assert ctx.rbac_roles == (RbacRole.DEVELOPER,)

    async def test_defaults(self) -> None:
        """Optional fields default correctly."""
        ctx = _make_ctx()
        assert ctx.is_service is False
        assert ctx.request_id is None
        assert ctx.custom_attributes == ()

    async def test_service_context(self) -> None:
        """Service contexts can be constructed with is_service=True."""
        ctx = TenantContext(
            workspace_id=WorkspaceId("ws-svc"),
            user_id=UserId("svc-01"),
            region=Region.EU,
            plan=Plan.ENTERPRISE,
            rbac_roles=(RbacRole.SERVICE,),
            is_service=True,
            request_id="req-xyz",
        )
        assert ctx.is_service is True
        assert ctx.request_id == "req-xyz"

    async def test_custom_attributes_tuple(self) -> None:
        """custom_attributes is stored as a tuple of (k, v) pairs."""
        ctx = TenantContext(
            workspace_id=WorkspaceId("ws-01"),
            user_id=UserId("usr-01"),
            region=Region.US,
            plan=Plan.FREE,
            rbac_roles=(),
            custom_attributes=(("department", "engineering"), ("tier", "gold")),
        )
        assert dict(ctx.custom_attributes) == {"department": "engineering", "tier": "gold"}


class TestWorkspaceIdSafe:
    """workspace_id_safe() produces Postgres-safe schema name fragments."""

    async def test_hyphens_replaced_with_underscores(self) -> None:
        """Hyphens are replaced with underscores."""
        ctx = _make_ctx(workspace_id="ws-01ABC-xyz")
        assert ctx.workspace_id_safe() == "ws_01abc_xyz"

    async def test_lowercased(self) -> None:
        """Result is fully lowercase."""
        ctx = _make_ctx(workspace_id="WS-UPPER")
        result = ctx.workspace_id_safe()
        assert result == result.lower()

    async def test_no_hyphens_in_result(self) -> None:
        """Result contains no hyphens."""
        ctx = _make_ctx(workspace_id="ws-01-a2-b3")
        result = ctx.workspace_id_safe()
        assert "-" not in result

    async def test_already_safe_unchanged(self) -> None:
        """IDs that are already safe pass through unchanged."""
        ctx = _make_ctx(workspace_id="ws_abc123")
        assert ctx.workspace_id_safe() == "ws_abc123"

    async def test_matches_postgres_schema_pattern(self) -> None:
        """Result matches [a-z0-9_]+ pattern (safe for Postgres schema names)."""
        import re

        ctx = _make_ctx(workspace_id="ws-01ABCDEF-XYZ-789")
        result = ctx.workspace_id_safe()
        assert re.match(r"^[a-z0-9_]+$", result), f"{result!r} is not Postgres-safe"


class TestTenantContextFrozen:
    """TenantContext is a frozen dataclass — immutability and hashability."""

    async def test_frozen_raises_on_mutation(self) -> None:
        """Attempting to mutate a frozen field raises FrozenInstanceError."""
        ctx = _make_ctx()
        with pytest.raises(Exception):  # FrozenInstanceError is a subclass of AttributeError
            ctx.workspace_id = WorkspaceId("new-ws")  # type: ignore[misc]

    async def test_hashable(self) -> None:
        """TenantContext instances can be used as dict keys (hashable)."""
        ctx = _make_ctx()
        d = {ctx: "value"}
        assert d[ctx] == "value"

    async def test_equal_instances_have_same_hash(self) -> None:
        """Two identical TenantContext instances have the same hash."""
        ctx1 = _make_ctx()
        ctx2 = _make_ctx()
        assert ctx1 == ctx2
        assert hash(ctx1) == hash(ctx2)
