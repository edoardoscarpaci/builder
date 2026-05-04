"""core_types.tenant — TenantContext and tenancy-related enums.

The ``TenantContext`` is the active tenant for one request. It is populated
by auth middleware and consumed via ``Live[TenantContext]`` downstream.

DESIGN: frozen dataclass with tuple for custom_attributes
    ✅ Hashable — can be used as a dict key or in a set.
    ✅ Thread/async safe — immutable after construction.
    ✅ ``tuple[tuple[str, str], ...]`` for custom_attributes avoids mutable
       dict defaults that don't work cleanly with ``slots=True`` frozen
       dataclasses. Callers use ``dict(ctx.custom_attributes)`` to convert.
    ❌ Slightly awkward to construct with many custom attributes — the builder
       pattern or a helper function is recommended for test fixtures.

Thread safety:  ✅ Immutable — safe to share across threads and tasks.
Async safety:   ✅ Immutable — safe to share across concurrent coroutines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from core_types.ids import UserId, WorkspaceId


class Region(StrEnum):
    """Geographic region where a workspace is pinned.

    Used for data-residency enforcement and multi-region routing.
    """

    US = "us"
    EU = "eu"


class Plan(StrEnum):
    """Subscription plan for a workspace.

    Drives feature flag evaluation and budget defaults.
    """

    FREE = "free"
    TEAM = "team"
    ENTERPRISE = "enterprise"


class RbacRole(StrEnum):
    """RBAC roles a user can hold within a workspace.

    The ``SERVICE`` role is reserved for service accounts (M2M tokens).
    Human users are assigned one of the other roles at workspace-join time.
    """

    OWNER = "owner"
    ADMIN = "admin"
    DEVELOPER = "developer"
    OPERATOR = "operator"
    AUDITOR = "auditor"
    VIEWER = "viewer"
    SERVICE = "service"


@dataclass(frozen=True, slots=True, kw_only=True)
class TenantContext:
    """Active tenant for one request.

    Populated by auth middleware (``container.set_scoped(TenantContext, ctx)``)
    and consumed via ``Live[TenantContext]`` everywhere downstream.

    Attributes:
        workspace_id: The active workspace (tenant).
        user_id: The verified caller's user id.
        region: Where the workspace is pinned — drives data-residency checks.
        plan: Subscription plan — drives feature flags and budget defaults.
        rbac_roles: Roles the caller holds in this workspace. Evaluated by
            ``AbstractAuthorizer`` at every permission check.
        is_service: True when the subject is a service account (M2M), not a
            human. Affects audit log rendering and some policy decisions.
        request_id: Correlation id (set by middleware); used in error context
            and trace propagation.
        custom_attributes: Opaque (key, value) pairs forwarded to the ABAC
            condition evaluator. Stored as a tuple of tuples because frozen
            dataclasses with ``slots=True`` require immutable defaults.

    Example::

        ctx = TenantContext(
            workspace_id=WorkspaceId("ws-01ABC"),
            user_id=UserId("usr-01DEF"),
            region=Region.EU,
            plan=Plan.TEAM,
            rbac_roles=(RbacRole.DEVELOPER,),
        )
        schema_name = ctx.workspace_id_safe()   # "ws_01abc"

    Thread safety:  ✅ Immutable frozen dataclass — safe across threads.
    Async safety:   ✅ Immutable — safe to share across concurrent coroutines.
    """

    workspace_id: WorkspaceId
    user_id: UserId
    region: Region
    plan: Plan
    rbac_roles: tuple[RbacRole, ...]
    is_service: bool = False
    request_id: str | None = None
    # Tuple of (key, value) pairs — convert with dict(ctx.custom_attributes).
    # Cannot use dict as a default here: frozen+slots dataclasses reject mutable defaults.
    custom_attributes: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    def workspace_id_safe(self) -> str:
        """Return an underscore-form workspace id suitable for Postgres schema names.

        Postgres schema names must start with a letter or underscore and contain
        only ``[a-z0-9_]``. This method lowercases the workspace id and replaces
        hyphens with underscores to satisfy that constraint.

        Returns:
            The workspace id in lowercase with hyphens replaced by underscores.
            For example, ``"ws-01ABC-xyz"`` becomes ``"ws_01abc_xyz"``.

        Edge cases:
            - Already-lowercase ids with no hyphens are returned unchanged.
            - Other non-alphanumeric characters (dots, slashes) are NOT replaced;
              workspace ids are expected to be ULID-derived strings with hyphens only.
        """
        return self.workspace_id.lower().replace("-", "_")
