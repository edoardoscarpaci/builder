# `authz` — Tech Design

> **Layer 4.** Implements the layered RBAC + ABAC + ACL model from
> `architecture/09-security.md`. Every authz check in the platform
> goes through `AbstractAuthorizer`. Backed by Casbin in v1; the
> Protocol surface preserves the option to swap to OPA / Cedar.

---

## 1. Purpose

- Single authz Protocol (`AbstractAuthorizer`) used by API endpoints,
  agent runtime, service-to-service calls.
- Casbin-backed implementation that combines RBAC + ABAC + ACL with
  deny-overrides composition.
- Workspace-scoped Casbin enforcer cache (LRU).
- ACL store, ABAC evaluator, and Casbin watcher (NATS-backed).
- FastAPI `@require()` decorator that turns endpoints into
  authz-gated routes.
- Simulate / explain endpoints that drive the Studio UI.

---

## 2. File layout

```
packages/authz/
├── pyproject.toml
├── README.md
├── src/authz/
│   ├── __init__.py
│   ├── abc.py                          ← AbstractAuthorizer, AbstractAclStore, AbstractRoleSeeder
│   ├── errors.py                       ← AuthzError + subclasses
│   ├── types.py                        ← AuthzSubject, AuthzResource, AuthzDecision, ExplainTrace, AclGrant
│   ├── catalog.py                      ← ResourceType, AgentAction, CredentialAction, … (StrEnums)
│   ├── settings.py                     ← AuthzSettings
│   ├── di.py                           ← @Configuration: AuthzConfig
│   ├── seed.py                         ← CasbinSeeder (built-in roles + permissions)
│   ├── decision.py                     ← Decision composition (deny-overrides)
│   ├── fastapi/
│   │   ├── __init__.py
│   │   ├── deps.py                     ← current_subject(), get_authorizer()
│   │   └── require.py                  ← @require() decorator
│   ├── abac/
│   │   ├── __init__.py
│   │   ├── context.py                  ← AbacContext frozen dataclass
│   │   ├── evaluator.py                ← AbacEvaluator (simpleeval-backed)
│   │   ├── predicates.py               ← built-in predicates: same_workspace, mfa, in_group, …
│   │   └── builtin.py                  ← BUILTIN_POLICIES list
│   ├── casbin/
│   │   ├── __init__.py
│   │   ├── model.conf                  ← PERM model file
│   │   ├── adapter.py                  ← SqlalchemyAdapter (workspace-scoped)
│   │   ├── enforcer_factory.py         ← per-workspace enforcer LRU
│   │   ├── nats_watcher.py             ← NatsCasbinWatcher
│   │   └── matchers.py                 ← evalCondition function registered with Casbin
│   ├── impl/
│   │   ├── __init__.py
│   │   ├── casbin_authorizer.py        ← CasbinAuthorizer
│   │   ├── sql_acl_store.py            ← SqlAclStore
│   │   └── role_seeder.py              ← SqlRoleSeeder
│   └── py.typed
└── tests/
    ├── unit/
    │   ├── test_decision_composition.py
    │   ├── test_abac_predicates.py
    │   └── test_acl_precedence.py
    ├── integration/
    │   ├── test_casbin_authorizer.py
    │   ├── test_role_seed.py
    │   ├── test_workspace_isolation_abac.py
    │   └── test_simulate_endpoint.py
    └── contract/
        └── test_authorizer_contract.py
```

---

## 3. Public API

```python
# packages/authz/src/authz/__init__.py
"""authz — Layered RBAC + ABAC + ACL authorization."""

from authz.abc import (
    AbstractAclStore,
    AbstractAuthorizer,
    AbstractRoleSeeder,
)
from authz.catalog import (
    AclAction, AgentAction, AuditAction, CredentialAction,
    PolicyAction, ResourceType, RoleAction, WorkspaceAction,
)
from authz.errors import (
    AbacConditionEvalError, AclGrantConflict, AuthorizationDenied,
    AuthzError, CasbinEnforcerLoadError, PolicySimulateError,
)
from authz.fastapi.deps import current_subject, get_authorizer
from authz.fastapi.require import require
from authz.types import (
    AbacPolicy, AclGrant, AclSubjectKind, AuthzDecision, AuthzResource,
    AuthzSubject, ExplainTrace, ExplainTraceStep,
)

__all__ = [
    "AbacConditionEvalError", "AbacPolicy",
    "AbstractAclStore", "AbstractAuthorizer", "AbstractRoleSeeder",
    "AclAction", "AclGrant", "AclGrantConflict", "AclSubjectKind",
    "AgentAction", "AuditAction", "AuthorizationDenied",
    "AuthzDecision", "AuthzError", "AuthzResource", "AuthzSubject",
    "CasbinEnforcerLoadError", "CredentialAction", "ExplainTrace",
    "ExplainTraceStep", "PolicyAction", "PolicySimulateError",
    "ResourceType", "RoleAction", "WorkspaceAction",
    "current_subject", "get_authorizer", "require",
]
```

---

## 4. Value objects

```python
# packages/authz/src/authz/types.py
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from core_types.ids import UserId, WorkspaceId
from core_types.tenant import RbacRole, Region


class AclSubjectKind(StrEnum):
    USER    = "user"
    SERVICE = "service"
    ROLE    = "role"
    GROUP   = "group"


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthzSubject:
    """The party making the request, with all attributes ABAC needs."""
    user_id: str                                    # 'user:01J...' or 'service:<name>'
    workspace_id: WorkspaceId
    roles: tuple[RbacRole, ...]
    auth_method: str                                # 'local' | 'oidc' | 'workos' | 'api_key'
    mfa_satisfied: bool
    region: Region
    groups: tuple[str, ...] = field(default_factory=tuple)
    extra_claims: tuple[tuple[str, str], ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthzResource:
    """The thing being acted upon."""
    type: str                                       # 'agent' | 'credential' | …
    id: str | None                                  # specific id, or None for type-level
    workspace_id: WorkspaceId | None
    owner_id: str | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)
    attributes: tuple[tuple[str, str], ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthzDecision:
    """The outcome of one check."""
    allowed: bool
    reason: str
    matched_rule_ids: tuple[int, ...]
    elapsed_ms: float
    source: str                                     # 'acl' | 'rbac+abac' | 'cache'


@dataclass(frozen=True, slots=True, kw_only=True)
class ExplainTraceStep:
    layer: str                                      # 'acl' | 'rbac' | 'abac'
    rule_id: int | None
    description: str
    matched: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ExplainTrace:
    """Full reasoning trail for the Simulate / Why? UI."""
    decision: AuthzDecision
    steps: tuple[ExplainTraceStep, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class AclGrant:
    id: int
    workspace_id: WorkspaceId
    subject_kind: AclSubjectKind
    subject_id: str
    resource_type: str
    resource_id: str
    action: str
    effect: str                                     # 'allow' | 'deny'
    reason: str
    expires_at: datetime | None
    created_by: UserId
    created_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class AbacPolicy:
    id: str
    workspace_id: WorkspaceId | None                # None = global builtin
    name: str
    description: str
    resource_type: str
    action_pattern: str
    effect: str                                     # 'allow' | 'deny'
    condition: str                                  # expression text
    enabled: bool = True
```

---

## 5. The authorizer Protocol

```python
# packages/authz/src/authz/abc.py
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from typing import Any

from authz.types import (
    AbacPolicy, AclGrant, AclSubjectKind, AuthzDecision,
    AuthzResource, AuthzSubject, ExplainTrace,
)
from core_types.ids import UserId, WorkspaceId


class AbstractAuthorizer(ABC):
    """Single entry point for every authz check.

    Thread safety:  ✅
    Async safety:   ✅  All methods are coroutines.

    DESIGN: one Protocol covers RBAC + ABAC + ACL
        ✅ Caller never branches on which model produced the answer.
        ✅ Swap engine (Casbin → OPA → Cedar) without touching callers.
    """

    @abstractmethod
    async def check(
        self,
        subject: AuthzSubject,
        resource: AuthzResource,
        action: str,
        *,
        environment: dict[str, Any] | None = None,
    ) -> AuthzDecision:
        """Return a decision; never raises on a deny."""

    @abstractmethod
    async def filter(
        self,
        subject: AuthzSubject,
        resource_type: str,
        action: str,
        ids: Sequence[str],
    ) -> list[str]:
        """Return the subset of `ids` the subject is allowed to perform `action` on.

        Used by list endpoints to scope results to visible items.
        """

    @abstractmethod
    async def explain(
        self,
        subject: AuthzSubject,
        resource: AuthzResource,
        action: str,
    ) -> ExplainTrace:
        """Detailed trace: ACL precedence, RBAC chain, ABAC predicates."""

    @abstractmethod
    async def invalidate_cache(
        self, *, workspace_id: WorkspaceId | None = None,
    ) -> None:
        """Drop cached enforcers; used by the NATS watcher on policy changes."""


class AbstractAclStore(ABC):
    """ACL grant CRUD."""

    @abstractmethod
    async def grant(
        self, *,
        workspace_id: WorkspaceId,
        subject_kind: AclSubjectKind,
        subject_id: str,
        resource_type: str,
        resource_id: str,
        action: str,
        effect: str,
        reason: str,
        created_by: UserId,
        expires_at: datetime | None = None,
    ) -> AclGrant: ...

    @abstractmethod
    async def revoke(self, grant_id: int) -> None: ...

    @abstractmethod
    async def lookup(
        self, *,
        workspace_id: WorkspaceId,
        subject_id: str,
        resource_type: str,
        resource_id: str,
        action: str,
    ) -> AclGrant | None:
        """Highest-precedence match wins; explicit deny wins ties."""

    @abstractmethod
    def list_for_subject(
        self, *, workspace_id: WorkspaceId, subject_id: str,
    ) -> AsyncIterator[AclGrant]: ...

    @abstractmethod
    def list_for_resource(
        self, *, workspace_id: WorkspaceId, resource_type: str, resource_id: str,
    ) -> AsyncIterator[AclGrant]: ...


class AbstractRoleSeeder(ABC):
    """Seeds built-in roles and permissions on workspace creation."""

    @abstractmethod
    async def seed_default_roles(
        self, *, workspace_id: WorkspaceId, owner_id: UserId,
    ) -> None: ...
```

---

## 6. Decision composition

The deny-overrides composition is its own function so it can be unit-
tested in isolation:

```python
# packages/authz/src/authz/decision.py
from __future__ import annotations

from authz.types import AuthzDecision


def compose(
    acl_decision: AuthzDecision | None,
    rbac_abac_decision: AuthzDecision | None,
) -> AuthzDecision:
    """
    Compose ACL + (RBAC ∧ ABAC) decisions per the model in
    `architecture/09-security.md` §3.

    ALLOW = (RBAC permits AND ABAC permits) OR (ACL grants directly)
    DENY  = (RBAC denies) OR (ABAC explicitly denies) OR (ACL explicitly denies)
    Explicit DENY beats any ALLOW.
    """
    # ACL deny wins absolutely
    if acl_decision is not None and not acl_decision.allowed:
        return acl_decision
    # ACL allow skips ABAC (by user's M2 confirmation)
    if acl_decision is not None and acl_decision.allowed:
        return acl_decision
    # No ACL match → fall through to RBAC+ABAC
    if rbac_abac_decision is not None:
        return rbac_abac_decision
    # No rules matched at all → default deny
    return AuthzDecision(
        allowed=False, reason="no rules matched (default deny)",
        matched_rule_ids=(), elapsed_ms=0.0, source="default",
    )
```

---

## 7. Casbin model

```ini
# packages/authz/src/authz/casbin/model.conf
[request_definition]
r = sub, obj, act, ctx

[policy_definition]
p = sub, obj, act, eft, cond
# sub  : 'role:<name>' | 'user:<id>' | 'service:<name>'
# obj  : 'agent:*' | 'agent:01J...' | …
# act  : 'agent:read' etc.
# eft  : 'allow' | 'deny'
# cond : optional ABAC condition expression

[role_definition]
g = _, _      # user → role
g2 = _, _     # role → role (hierarchy)

[policy_effect]
# Deny-overrides: any deny wins; otherwise allow if any allow.
e = !some(where (p.eft == "deny")) && some(where (p.eft == "allow"))

[matchers]
m = (g(r.sub, p.sub) || keyMatch(r.sub, p.sub)) \
    && keyMatch(r.obj, p.obj) \
    && keyMatch(r.act, p.act) \
    && evalCondition(p.cond, r.ctx)
```

`evalCondition` is registered as a Casbin function in
`authz/casbin/matchers.py`:

```python
# packages/authz/src/authz/casbin/matchers.py
def register_matchers(enforcer, abac_evaluator):
    enforcer.add_function("evalCondition", abac_evaluator.evaluate_for_casbin)
    enforcer.add_function("keyMatch", _key_match)
    enforcer.add_function("regexMatch", _regex_match)
```

---

## 8. The CasbinAuthorizer

```python
# packages/authz/src/authz/impl/casbin_authorizer.py
from __future__ import annotations
import logging
import time

from authz.abc import AbstractAclStore, AbstractAuthorizer
from authz.abac.evaluator import AbacEvaluator
from authz.casbin.enforcer_factory import EnforcerFactory
from authz.decision import compose
from authz.errors import CasbinEnforcerLoadError
from authz.types import (
    AuthzDecision, AuthzResource, AuthzSubject, ExplainTrace, ExplainTraceStep,
)
from audit.abc import AbstractAuditSink
from providify_extensions.events.authz import AuthzCheckPerformed

_logger = logging.getLogger(__name__)


class CasbinAuthorizer(AbstractAuthorizer):
    """Casbin-backed implementation of AbstractAuthorizer.

    DESIGN: per-workspace enforcer cache (LRU)
        ✅ Each workspace's enforcer holds only its own rules.
        ✅ Cache invalidation via NATS watcher (authz.policy.changed).
        ❌ Cold workspace pays a fetch+build cost on first request.

    DESIGN: per-request memoization
        ✅ Multiple checks within a single request hit the in-memory cache.
        ❌ A grant-then-check race within one request could miss; acceptable
           because grants always emit invalidation events.
    """

    def __init__(
        self,
        acl: AbstractAclStore,
        enforcer_factory: EnforcerFactory,
        abac: AbacEvaluator,
        audit: AbstractAuditSink,
    ) -> None:
        self._acl = acl
        self._factory = enforcer_factory
        self._abac = abac
        self._audit = audit

    async def check(self, subject, resource, action, *, environment=None):
        start = time.perf_counter()

        # 1) Per-request cache (provided by AuthzContext, RequestScoped)
        # Inject the cache via DI; keep this method simple.

        # 2) ACL
        acl_decision: AuthzDecision | None = None
        if resource.id is not None:
            grant = await self._acl.lookup(
                workspace_id=subject.workspace_id,
                subject_id=subject.user_id,
                resource_type=resource.type,
                resource_id=resource.id,
                action=action,
            )
            if grant is not None:
                acl_decision = AuthzDecision(
                    allowed=grant.effect == "allow",
                    reason=f"ACL rule {grant.id}: {grant.effect} ({grant.reason})",
                    matched_rule_ids=(grant.id,),
                    elapsed_ms=0.0, source="acl",
                )

        # 3) RBAC + ABAC via Casbin
        rbac_abac_decision: AuthzDecision | None = None
        if acl_decision is None or acl_decision.allowed:
            # We still evaluate RBAC+ABAC if no ACL match (or ACL allow,
            # which we DON'T re-check with ABAC per Q31/M2 decision).
            if acl_decision is None:
                enforcer = await self._factory.get(subject.workspace_id)
                ctx = self._build_ctx(subject, resource, environment)
                allowed = await enforcer.enforce(
                    f"user:{subject.user_id}",
                    f"{resource.type}:{resource.id or '*'}",
                    action,
                    ctx,
                )
                # NOTE: matched_rule_ids requires our adapter's
                #   get_matched_policy_ids() (custom hook on Casbin internals).
                matched = await enforcer.get_matched_policy_ids()
                rbac_abac_decision = AuthzDecision(
                    allowed=allowed,
                    reason="rbac+abac" if allowed else "rbac/abac denied",
                    matched_rule_ids=tuple(matched),
                    elapsed_ms=0.0, source="rbac+abac",
                )

        decision = compose(acl_decision, rbac_abac_decision)
        elapsed = (time.perf_counter() - start) * 1000
        decision = AuthzDecision(**{**decision.__dict__, "elapsed_ms": elapsed})

        # 4) Audit (sampled — see Q42)
        await self._emit_audit(subject, resource, action, decision)

        return decision

    async def filter(self, subject, resource_type, action, ids):
        # Naive impl: O(N) check; could be optimized with batch query later.
        out: list[str] = []
        for i in ids:
            decision = await self.check(
                subject,
                AuthzResource(type=resource_type, id=i,
                              workspace_id=subject.workspace_id),
                action,
            )
            if decision.allowed:
                out.append(i)
        return out

    async def explain(self, subject, resource, action) -> ExplainTrace:
        steps: list[ExplainTraceStep] = []
        # 1. ACL trace
        if resource.id is not None:
            grant = await self._acl.lookup(
                workspace_id=subject.workspace_id,
                subject_id=subject.user_id,
                resource_type=resource.type,
                resource_id=resource.id,
                action=action,
            )
            steps.append(ExplainTraceStep(
                layer="acl",
                rule_id=grant.id if grant else None,
                description=(f"ACL grant {grant.id}: {grant.effect}"
                             if grant else "no ACL match"),
                matched=grant is not None,
            ))
        # 2. RBAC trace via enforcer
        enforcer = await self._factory.get(subject.workspace_id)
        # … walk rules, evaluate condition for each, record steps
        # … (see authz/impl/casbin_explain.py for full impl)
        decision = await self.check(subject, resource, action)
        return ExplainTrace(decision=decision, steps=tuple(steps))

    async def invalidate_cache(self, *, workspace_id=None):
        await self._factory.invalidate(workspace_id)

    # Helpers
    def _build_ctx(self, subject, resource, environment):
        return {
            "subject_id": subject.user_id,
            "subject_workspace": subject.workspace_id,
            "subject_roles": list(subject.roles),
            "subject_auth_method": subject.auth_method,
            "subject_mfa": subject.mfa_satisfied,
            "subject_region": subject.region,
            "subject_groups": list(subject.groups),
            "resource_id": resource.id,
            "resource_workspace": resource.workspace_id,
            "resource_owner": resource.owner_id,
            "resource_tags": list(resource.tags),
            "resource_attributes": dict(resource.attributes),
            "now": environment.get("now") if environment else None,
            "request_ip": environment.get("ip") if environment else None,
        }

    async def _emit_audit(self, subject, resource, action, decision):
        from random import random
        sample = decision.allowed and random() > 0.05      # 5% allow sampling per Q42
        if not sample:
            await self._audit.emit(AuthzCheckPerformed(
                correlation_id=subject.user_id,
                workspace_id=subject.workspace_id,
                subject_id=subject.user_id,
                resource_type=resource.type,
                resource_id=resource.id or "*",
                action=action,
                allowed=decision.allowed,
                reason=decision.reason,
                matched_rule_ids=list(decision.matched_rule_ids),
                source=decision.source,
            ))
```

---

## 9. The enforcer factory (per-workspace LRU)

```python
# packages/authz/src/authz/casbin/enforcer_factory.py
from __future__ import annotations
import asyncio

import casbin
from cachetools import LRUCache

from authz.abac.evaluator import AbacEvaluator
from authz.casbin.adapter import WorkspaceScopedSqlAlchemyAdapter
from authz.errors import CasbinEnforcerLoadError
from authz.casbin.matchers import register_matchers
from core_types.ids import WorkspaceId
from persistence.engine import AsyncEngineFactory


class EnforcerFactory:
    """Builds and caches per-workspace Casbin enforcers (LRU 1024)."""

    def __init__(
        self,
        engine_factory: AsyncEngineFactory,
        abac: AbacEvaluator,
        model_path: str,
        max_size: int = 1024,
    ) -> None:
        self._engine_factory = engine_factory
        self._abac = abac
        self._model_path = model_path
        self._cache: LRUCache[WorkspaceId, casbin.AsyncEnforcer] = LRUCache(maxsize=max_size)
        self._locks: dict[WorkspaceId, asyncio.Lock] = {}
        self._meta: asyncio.Lock | None = None

    async def get(self, workspace_id: WorkspaceId) -> casbin.AsyncEnforcer:
        cached = self._cache.get(workspace_id)
        if cached is not None:
            return cached
        lock = await self._key_lock(workspace_id)
        async with lock:
            cached = self._cache.get(workspace_id)
            if cached is not None:
                return cached
            enforcer = await self._build(workspace_id)
            self._cache[workspace_id] = enforcer
            return enforcer

    async def _build(self, workspace_id) -> casbin.AsyncEnforcer:
        engine = await self._engine_factory.engine()
        adapter = WorkspaceScopedSqlAlchemyAdapter(engine, workspace_id=workspace_id)
        try:
            enforcer = casbin.AsyncEnforcer(self._model_path, adapter)
            register_matchers(enforcer, self._abac)
            return enforcer
        except Exception as e:
            raise CasbinEnforcerLoadError(str(e)) from e

    async def invalidate(self, workspace_id: WorkspaceId | None) -> None:
        if workspace_id is None:
            self._cache.clear()
        else:
            self._cache.pop(workspace_id, None)

    async def _key_lock(self, ws_id) -> asyncio.Lock:
        if self._meta is None:
            self._meta = asyncio.Lock()
        async with self._meta:
            if ws_id not in self._locks:
                self._locks[ws_id] = asyncio.Lock()
            return self._locks[ws_id]
```

---

## 10. The NATS watcher

```python
# packages/authz/src/authz/casbin/nats_watcher.py
from __future__ import annotations
from collections.abc import Callable

from messaging.abc import AbstractEventSubscriber
from messaging.topics import Topic


class NatsCasbinWatcher:
    """Subscribes to authz.policy.changed and triggers cache invalidation.

    Wired in AuthzConfig.@PostConstruct: create the subscription with
    a callback that calls EnforcerFactory.invalidate.
    """

    def __init__(self, subscriber: AbstractEventSubscriber) -> None:
        self._subscriber = subscriber
        self._callback: Callable[[], None] | None = None

    async def start(self, callback: Callable[[], None]) -> None:
        self._callback = callback
        await self._subscriber.subscribe(
            Topic.AUTHZ_POLICY_CHANGED, self._on_message,
        )

    async def _on_message(self, _payload: bytes) -> None:
        if self._callback is not None:
            self._callback()
```

---

## 11. ABAC evaluator

```python
# packages/authz/src/authz/abac/evaluator.py
from __future__ import annotations
from typing import Any

import simpleeval

from authz.abac.context import AbacContext
from authz.abac.predicates import BUILTIN_PREDICATES
from authz.errors import AbacConditionEvalError


class AbacEvaluator:
    """Evaluates condition expressions against an AbacContext.

    Uses simpleeval for safe expression evaluation. Predicates are
    pre-registered functions; raw attribute access is fenced.
    """

    def __init__(self) -> None:
        self._evaluator = simpleeval.SimpleEval(
            functions=BUILTIN_PREDICATES,
            names={},
        )

    async def evaluate(self, condition: str, ctx: AbacContext) -> bool:
        if not condition:
            return True
        self._evaluator.names = self._ctx_to_names(ctx)
        try:
            result = self._evaluator.eval(condition)
        except Exception as e:
            raise AbacConditionEvalError(str(e)) from e
        return bool(result)

    def evaluate_for_casbin(self, condition: str, ctx: dict[str, Any]) -> bool:
        """Sync wrapper used by Casbin's matcher function."""
        if not condition:
            return True
        self._evaluator.names = ctx
        return bool(self._evaluator.eval(condition))

    @staticmethod
    def _ctx_to_names(ctx: AbacContext) -> dict[str, Any]:
        return {
            "subject_id": ctx.subject_id,
            "subject_workspace": ctx.subject_workspace,
            "subject_roles": list(ctx.subject_roles),
            "subject_auth_method": ctx.subject_auth_method,
            "subject_mfa": ctx.subject_mfa,
            "subject_region": ctx.subject_region,
            "subject_groups": list(ctx.subject_groups),
            "resource_id": ctx.resource_id,
            "resource_workspace": ctx.resource_workspace,
            "resource_owner": ctx.resource_owner,
            "resource_tags": list(ctx.resource_tags),
            "resource_attributes": dict(ctx.resource_attributes),
            "now": ctx.now,
            "request_ip": ctx.request_ip,
        }
```

```python
# packages/authz/src/authz/abac/predicates.py
from __future__ import annotations
from datetime import datetime, time
from typing import Callable


def same_workspace(ctx) -> bool:
    return ctx.get("subject_workspace") == ctx.get("resource_workspace")


def is_owner(ctx) -> bool:
    return ctx.get("subject_id") == ctx.get("resource_owner")


def mfa(ctx) -> bool:
    return bool(ctx.get("subject_mfa"))


def in_group(ctx, name: str) -> bool:
    return name in (ctx.get("subject_groups") or [])


def tagged(ctx, tag: str) -> bool:
    return tag in (ctx.get("resource_tags") or [])


def auth_method_in(ctx, *methods: str) -> bool:
    return ctx.get("subject_auth_method") in methods


def during_business_hours(ctx, tz: str = "UTC") -> bool:
    now: datetime = ctx.get("now") or datetime.utcnow()
    return time(9, 0) <= now.time() <= time(18, 0) and now.weekday() < 5


def region_matches(ctx) -> bool:
    res_region = (ctx.get("resource_attributes") or {}).get("region")
    return ctx.get("subject_region") == res_region if res_region else True


def not_expired(ctx, field: str = "valid_until") -> bool:
    valid: datetime | None = (ctx.get("resource_attributes") or {}).get(field)
    if valid is None:
        return True
    return ctx.get("now", datetime.utcnow()) < valid


BUILTIN_PREDICATES: dict[str, Callable] = {
    "same_workspace":         same_workspace,
    "is_owner":               is_owner,
    "mfa":                    mfa,
    "in_group":               in_group,
    "tagged":                 tagged,
    "auth_method_in":         auth_method_in,
    "during_business_hours":  during_business_hours,
    "region_matches":         region_matches,
    "not_expired":            not_expired,
}
```

The built-in policy library (workspace isolation, MFA-required-for-export,
EU residency, etc.) lives in `authz/abac/builtin.py` and is seeded once
at startup into `abac_policies` with `workspace_id IS NULL`.

---

## 12. The FastAPI integration

```python
# packages/authz/src/authz/fastapi/require.py
from __future__ import annotations
from collections.abc import Callable
from functools import wraps
from typing import Any

from fastapi import HTTPException, Request

from authz.abc import AbstractAuthorizer
from authz.types import AuthzResource, AuthzSubject


def require(
    action: str, *, resource_type: str, resource_id_from: str | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator: gate a FastAPI route on an authz check.

    Usage::
        @router.get("/agents/{agent_id}")
        @require("agent:read", resource_type="agent", resource_id_from="agent_id")
        async def get_agent(
            agent_id: str, request: Request,
            subject: AuthzSubject = Depends(current_subject),
            service: AgentService = Depends(get_agent_service),
        ):
            return await service.get(agent_id)
    """
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            request: Request = kwargs["request"]
            subject: AuthzSubject = kwargs["subject"]
            container = request.app.state.container
            authorizer: AbstractAuthorizer = container.get(AbstractAuthorizer)
            resource_id = (kwargs.get(resource_id_from)
                           if resource_id_from else None)
            resource = AuthzResource(
                type=resource_type, id=resource_id,
                workspace_id=subject.workspace_id,
            )
            decision = await authorizer.check(
                subject, resource, action,
                environment={"ip": request.client.host if request.client else None},
            )
            if not decision.allowed:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error": "AuthorizationDenied",
                        "reason": decision.reason,
                        "matched_rules": list(decision.matched_rule_ids),
                    },
                )
            return await fn(*args, **kwargs)
        return wrapper
    return decorator
```

```python
# packages/authz/src/authz/fastapi/deps.py
from fastapi import Depends, Request
from authz.types import AuthzSubject
from authz.abc import AbstractAuthorizer


async def current_subject(request: Request) -> AuthzSubject:
    """Extracts AuthzSubject from request.state.subject (set by auth middleware)."""
    return request.state.subject


def get_authorizer(request: Request) -> AbstractAuthorizer:
    return request.app.state.container.get(AbstractAuthorizer)
```

---

## 13. The DI Configuration

```python
# packages/authz/src/authz/di.py
from providify import Configuration, Inject, PostConstruct, Provider, Singleton

from audit.abc import AbstractAuditSink
from authz.abac.evaluator import AbacEvaluator
from authz.abc import AbstractAclStore, AbstractAuthorizer, AbstractRoleSeeder
from authz.casbin.enforcer_factory import EnforcerFactory
from authz.casbin.nats_watcher import NatsCasbinWatcher
from authz.impl.casbin_authorizer import CasbinAuthorizer
from authz.impl.role_seeder import SqlRoleSeeder
from authz.impl.sql_acl_store import SqlAclStore
from messaging.abc import AbstractEventSubscriber
from persistence.engine import AsyncEngineFactory


@Configuration
class AuthzConfig:
    def __init__(
        self,
        engine: Inject[AsyncEngineFactory],
        subscriber: Inject[AbstractEventSubscriber],
        audit: Inject[AbstractAuditSink],
    ) -> None:
        self._engine = engine
        self._sub = subscriber
        self._audit = audit

    @Provider(singleton=True)
    def abac_evaluator(self) -> AbacEvaluator:
        return AbacEvaluator()

    @Provider(singleton=True)
    def enforcer_factory(self, abac: Inject[AbacEvaluator]) -> EnforcerFactory:
        return EnforcerFactory(self._engine, abac, model_path="authz/casbin/model.conf")

    @Provider(singleton=True)
    def acl_store(self) -> AbstractAclStore:
        return SqlAclStore(self._engine)

    @Provider(singleton=True)
    def authorizer(
        self,
        factory: Inject[EnforcerFactory],
        abac: Inject[AbacEvaluator],
        acl: Inject[AbstractAclStore],
    ) -> AbstractAuthorizer:
        return CasbinAuthorizer(acl, factory, abac, self._audit)

    @Provider(singleton=True)
    def role_seeder(self) -> AbstractRoleSeeder:
        return SqlRoleSeeder(self._engine)

    @Provider(singleton=True)
    def nats_watcher(self) -> NatsCasbinWatcher:
        return NatsCasbinWatcher(self._sub)

    @PostConstruct
    async def start_watcher(
        self,
        watcher: Inject[NatsCasbinWatcher],
        factory: Inject[EnforcerFactory],
    ) -> None:
        async def on_change():
            await factory.invalidate(workspace_id=None)
        await watcher.start(on_change)
```

---

## 14. Connection points

| Imported by | Uses |
|---|---|
| `studio-api` (every route) | `@require()`, `current_subject` |
| `runner` (mediated calls) | `AbstractAuthorizer.check` |
| `audit` | (subscribes to `AuthzCheckPerformed` events) |
| `hitl-gateway` | `AbstractAuthorizer.check` (gate approvals) |

`authz` imports from: `core_types`, `providify_extensions`, `audit`,
`messaging`, `persistence`. Plus `casbin` and `simpleeval` (third-party).

---

## 15. Tests

| File | Asserts |
|---|---|
| `unit/test_decision_composition.py` | `compose()` correctly favors deny |
| `unit/test_abac_predicates.py` | every built-in predicate; edge cases |
| `unit/test_acl_precedence.py` | ACL deny > RBAC allow; ACL allow skips ABAC |
| `integration/test_casbin_authorizer.py` | full check pipeline against Postgres |
| `integration/test_role_seed.py` | seeding produces exact 7 built-in roles + permissions |
| `integration/test_workspace_isolation_abac.py` | cross-workspace check denied |
| `integration/test_simulate_endpoint.py` | explain trace contents |
| `contract/test_authorizer_contract.py` | parametrized over CasbinAuthorizer + future OPA impl |

The authz test matrix (per `architecture/11-testing-strategy.md` §7.1)
is parametrized from a CSV of (role × resource × action × ABAC inputs)
expecting allow/deny.

---

## 16. Performance budget

- `check()` p99 ≤ 5 ms (cache hit).
- Cold workspace enforcer build ≤ 200 ms.
- Cache size 1024 workspaces; cold eviction is rare in practice.
- `filter()` is O(N); caller batches when possible.

---

## 17. Adding a new resource type or action

```
1. Add to authz/catalog.py StrEnum.
2. Update the seed in authz/seed.py with default permissions per built-in role.
3. Update the role_permissions migration if shipping new defaults.
4. Update tech-design/packages/authz.md (this file).
5. UI: catalog is fetched via /api/v1/authz/catalog so the role grid auto-updates.
```
