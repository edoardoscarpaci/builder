# `persistence` — Tech Design

> **Layer 3.** SQLAlchemy + Alembic + the schema-per-tenant glue.
> The single most-load-bearing infrastructure package: every tenant
> data access goes through it.

---

## 1. Purpose

- Build the `AsyncEngine` (one per process, pooled).
- Build per-request `AsyncSession`s with **schema-aware** behavior:
  every session sets `SET LOCAL search_path = ws_<id>, public` from
  the active `TenantContext`.
- Provide `AbstractRepository[T]` and concrete repositories (one per
  domain entity).
- Provision new tenant schemas (`CREATE SCHEMA`, run tenant migrations).
- Run shared and tenant migrations on startup / new-workspace events.

The package implements **Q21-bis [DECIDED]**: schema-per-tenant + RLS
defense-in-depth.

---

## 2. File layout

```
packages/persistence/
├── pyproject.toml
├── README.md
├── alembic.ini                          ← used by both shared and tenant scopes
└── src/persistence/
    ├── __init__.py
    ├── abc.py                           ← AbstractRepository[T]
    ├── errors.py                        ← PersistenceError + subclasses
    ├── settings.py                      ← PersistenceSettings (DB URL, pool sizes)
    ├── di.py                            ← @Configuration(s)
    ├── engine.py                        ← AsyncEngineFactory (one per process)
    ├── schema_router.py                 ← TenantSchemaRouter (RequestScoped)
    ├── tenant_provisioner.py            ← creates ws_<id> schema + runs tenant migrations
    ├── session.py                       ← AsyncSessionFactory (RequestScoped session)
    ├── interceptors/
    │   ├── __init__.py
    │   └── transaction.py               ← TransactionInterceptor
    ├── migrations/
    │   ├── env.py                       ← reads scope=shared|tenant
    │   ├── script.py.mako
    │   ├── versions/
    │   │   ├── shared/
    │   │   │   ├── __init__.py
    │   │   │   └── 0001_init_shared.py
    │   │   └── tenant/
    │   │       ├── __init__.py
    │   │       └── 0001_init_tenant.py
    │   └── templates/
    │       └── tenant_schema.sql.j2
    ├── models/
    │   ├── __init__.py
    │   ├── base.py                      ← Base, SharedBase, TenantBase declarative bases
    │   ├── shared/                      ← Shared (public schema)
    │   │   ├── __init__.py
    │   │   ├── workspace.py
    │   │   ├── user.py
    │   │   ├── workspace_member.py
    │   │   ├── workspace_api_key.py
    │   │   ├── role.py
    │   │   ├── role_permission.py
    │   │   ├── group.py
    │   │   ├── group_member.py
    │   │   ├── casbin_rule.py
    │   │   ├── acl_grant.py
    │   │   ├── abac_policy.py
    │   │   ├── runner_registration.py
    │   │   └── schema_version.py
    │   └── tenant/                      ← Tenant (ws_<id> schema)
    │       ├── __init__.py
    │       ├── agent.py
    │       ├── agent_definition.py
    │       ├── agent_version.py
    │       ├── agent_deployment.py
    │       ├── codegen_artifact.py
    │       ├── credential_ref.py
    │       ├── agent_version_credential.py
    │       ├── mcp_server.py
    │       ├── mcp_tool_catalog.py
    │       ├── run.py
    │       ├── runner_task.py
    │       ├── hitl_checkpoint.py
    │       ├── budget_daily_rollup.py
    │       ├── budget_policy.py
    │       ├── memory_vector_chunk.py
    │       ├── memory_episodic.py
    │       └── audit_log.py
    └── repositories/
        ├── __init__.py
        ├── base.py                      ← AbstractRepository[T] generic base
        ├── shared/
        │   ├── workspace_repository.py
        │   ├── user_repository.py
        │   └── …
        └── tenant/
            ├── agent_repository.py
            ├── agent_version_repository.py
            ├── credential_ref_repository.py
            └── …
```

---

## 3. Public API

```python
# packages/persistence/src/persistence/__init__.py
"""persistence — schema-per-tenant SQLAlchemy + Alembic glue."""

from persistence.abc import AbstractRepository
from persistence.errors import (
    EntityNotFoundError, IntegrityViolationError, MigrationError,
    OptimisticLockError, PersistenceError, TenantContextMissing,
    TenantSchemaMissing,
)
from persistence.engine import AsyncEngineFactory
from persistence.schema_router import TenantSchemaRouter
from persistence.session import AsyncSessionFactory
from persistence.settings import PersistenceSettings
from persistence.tenant_provisioner import TenantProvisioner

# Models — re-exported by submodule, not flattened
from persistence.models import shared, tenant

# Repositories — re-exported by submodule
from persistence.repositories import shared as shared_repos
from persistence.repositories import tenant as tenant_repos

__all__ = [
    "AbstractRepository",
    "AsyncEngineFactory",
    "AsyncSessionFactory",
    "EntityNotFoundError",
    "IntegrityViolationError",
    "MigrationError",
    "OptimisticLockError",
    "PersistenceError",
    "PersistenceSettings",
    "TenantContextMissing",
    "TenantProvisioner",
    "TenantSchemaMissing",
    "TenantSchemaRouter",
    "shared",
    "shared_repos",
    "tenant",
    "tenant_repos",
]
```

---

## 4. The two declarative bases

```python
# packages/persistence/src/persistence/models/base.py
from __future__ import annotations
from sqlalchemy.orm import DeclarativeBase, MappedAsDataclass


class SharedBase(MappedAsDataclass, DeclarativeBase):
    """Base for tables that live in the `public` schema (cross-tenant)."""
    __abstract__ = True
    # No __table_args__ — defaults to the `public` schema.


class TenantBase(MappedAsDataclass, DeclarativeBase):
    """Base for tables that live in `ws_<id>` schemas (tenant-scoped).

    The schema is NOT specified in __table_args__ because the same
    table definition is reused across every workspace's schema.
    Resolution is done via ``search_path`` set per session.
    """
    __abstract__ = True
```

> **Why `MappedAsDataclass`?** SQLAlchemy 2.x supports declarative
> dataclass mapping. Our model classes get type checking + IDE
> completion + automatic `__init__` generation while still being ORM
> mapped.

---

## 5. The settings

```python
# packages/persistence/src/persistence/settings.py
from __future__ import annotations
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class PersistenceSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUILDER_DATABASE__",
        env_nested_delimiter="__",
        frozen=True,
    )
    url: str = Field(
        default="postgresql+asyncpg://builder:builder@localhost:5432/builder",
        description="SQLAlchemy async URL.",
    )
    pool_size: int = 10
    max_overflow: int = 20
    pool_timeout_seconds: float = 30.0
    pool_recycle_seconds: int = 3600
    echo: bool = False
    statement_timeout_ms: int = 30_000

    # Migration scopes — set as separate alembic config flags
    shared_migrations_path: str = "persistence:migrations/versions/shared"
    tenant_migrations_path: str = "persistence:migrations/versions/tenant"
```

---

## 6. The engine factory

```python
# packages/persistence/src/persistence/engine.py
from __future__ import annotations
import logging

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from persistence.settings import PersistenceSettings


_logger = logging.getLogger(__name__)


class AsyncEngineFactory:
    """Builds (and disposes) a single AsyncEngine for the process.

    Scope: @Singleton via DI.

    Async safety:   ✅  AsyncEngine is event-loop-scoped.
    Thread safety:  ✅  per-process; sharing across threads not supported.
    """

    def __init__(self, settings: PersistenceSettings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None

    async def engine(self) -> AsyncEngine:
        if self._engine is None:
            self._engine = create_async_engine(
                self._settings.url,
                pool_size=self._settings.pool_size,
                max_overflow=self._settings.max_overflow,
                pool_timeout=self._settings.pool_timeout_seconds,
                pool_recycle=self._settings.pool_recycle_seconds,
                echo=self._settings.echo,
                connect_args={
                    "server_settings": {
                        "statement_timeout": str(self._settings.statement_timeout_ms),
                        "application_name": "builder",
                    },
                    # Ensure asyncpg uses prepared statements safely with pgbouncer
                    "prepared_statement_cache_size": 0,
                },
            )
        return self._engine

    async def dispose(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
```

---

## 7. The schema router (the heart of multi-tenancy)

```python
# packages/persistence/src/persistence/schema_router.py
from __future__ import annotations
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core_types.tenant import TenantContext
from persistence.errors import TenantContextMissing


_SAFE_ID_RE = re.compile(r"^[a-z0-9_]+$")


class TenantSchemaRouter:
    """
    Sets ``search_path`` per session based on the active TenantContext.

    DESIGN: SET LOCAL search_path on every session begin
        ✅ Connection pool returns clean connections (no leakage).
        ✅ RLS still enforces workspace_id inside the schema.
        ❌ Every transaction starts with a roundtrip to set search_path
           (mitigated by pgbouncer transaction mode + prepared SET).

    Async safety:   ✅  Per-request scope; one instance per request.
    Thread safety:  ⚠️  Single event loop only.
    """

    def __init__(self, tenant: TenantContext) -> None:
        self._tenant = tenant

    @property
    def schema_name(self) -> str:
        """Return the workspace's tenant schema name (`ws_<safe_id>`).

        Raises:
            TenantContextMissing: tenant.workspace_id is empty.
            ValueError: workspace_id_safe contains invalid characters.
        """
        if not self._tenant.workspace_id:
            raise TenantContextMissing("No workspace_id in TenantContext.")
        safe_id = self._tenant.workspace_id_safe()
        if not _SAFE_ID_RE.match(safe_id):
            raise ValueError(f"Unsafe schema id: {safe_id!r}")
        return f"ws_{safe_id}"

    async def apply_to_session(self, session: AsyncSession) -> None:
        """Set search_path and current_workspace_id for this session."""
        schema = self.schema_name
        await session.execute(text(f'SET LOCAL search_path = "{schema}", public'))
        await session.execute(
            text("SET LOCAL app.current_workspace_id = :ws"),
            {"ws": str(self._tenant.workspace_id)},
        )
```

The router is registered as `@RequestScoped` and used by
`AsyncSessionFactory`:

```python
# packages/persistence/src/persistence/session.py
from __future__ import annotations
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from persistence.engine import AsyncEngineFactory
from persistence.schema_router import TenantSchemaRouter


class AsyncSessionFactory:
    """Creates AsyncSession instances with search_path applied."""

    def __init__(
        self,
        engine_factory: AsyncEngineFactory,
        router: TenantSchemaRouter | None,    # None for shared-only operations
    ) -> None:
        self._engine_factory = engine_factory
        self._router = router
        self._sessionmaker: async_sessionmaker[AsyncSession] | None = None

    async def _get_sessionmaker(self) -> async_sessionmaker[AsyncSession]:
        if self._sessionmaker is None:
            engine = await self._engine_factory.engine()
            self._sessionmaker = async_sessionmaker(
                engine, expire_on_commit=False, autoflush=False,
            )
        return self._sessionmaker

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield an AsyncSession with search_path set, in a transaction."""
        sessionmaker = await self._get_sessionmaker()
        async with sessionmaker() as session:
            async with session.begin():
                if self._router is not None:
                    await self._router.apply_to_session(session)
                yield session
```

`AsyncSessionFactory` is registered as `@RequestScoped` because the
router is request-scoped. For "shared-only" use cases (workspace
provisioning, cross-tenant admin queries), there's a parallel
`SharedAsyncSessionFactory` that omits the router.

---

## 8. The tenant provisioner

```python
# packages/persistence/src/persistence/tenant_provisioner.py
from __future__ import annotations
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from core_types.ids import WorkspaceId
from persistence.engine import AsyncEngineFactory


_logger = logging.getLogger(__name__)


class TenantProvisioner:
    """
    Provisions a fresh `ws_<id>` schema for a new workspace and runs
    every tenant migration into it.

    Idempotent: re-running on an existing schema is a no-op.

    Triggered on:
        - Workspace creation (studio-api emits WorkspaceCreated event;
          a sync handler calls provision()).
        - First boot (a sweeper checks every workspace has its schema).

    Async safety:   ✅
    """

    def __init__(self, engine_factory: AsyncEngineFactory) -> None:
        self._engine_factory = engine_factory

    async def provision(self, workspace_id: WorkspaceId) -> None:
        """CREATE SCHEMA ws_<id>; run all tenant migrations into it."""
        safe_id = workspace_id.lower().replace("-", "_")
        schema = f"ws_{safe_id}"
        engine = await self._engine_factory.engine()
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        # Run alembic migrations into the schema. Alembic doesn't have
        # great async support yet — fall back to sync within a thread.
        await self._run_tenant_migrations(schema)

    async def deprovision(self, workspace_id: WorkspaceId) -> None:
        """DROP SCHEMA ws_<id> CASCADE — atomic GDPR purge."""
        safe_id = workspace_id.lower().replace("-", "_")
        schema = f"ws_{safe_id}"
        engine = await self._engine_factory.engine()
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        _logger.info("workspace schema dropped", extra={"schema": schema})

    async def _run_tenant_migrations(self, schema: str) -> None:
        """Run alembic 'tenant' migrations into the given schema."""
        # See migrations/env.py for the per-schema env wiring.
        # The `version_table_schema` is set to the schema so each
        # workspace tracks its own migration version row.
        ...
```

The `migrations/env.py` reads `-x scope=shared|tenant` and
`-x schema=ws_<id>` to decide which versions directory to use and
which schema to point at:

```python
# packages/persistence/src/persistence/migrations/env.py (concept)
def run_migrations_online() -> None:
    config = context.config
    scope = context.get_x_argument(as_dictionary=True).get("scope", "shared")
    if scope == "tenant":
        schema = context.get_x_argument(as_dictionary=True)["schema"]
        config.set_main_option(
            "version_locations",
            "persistence:migrations/versions/tenant",
        )
        version_table_schema = schema
    else:
        config.set_main_option(
            "version_locations",
            "persistence:migrations/versions/shared",
        )
        version_table_schema = "public"
    ...
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=metadata_for(scope),
            version_table_schema=version_table_schema,
            include_schemas=False,
        )
        with context.begin_transaction():
            if scope == "tenant":
                connection.execute(text(f'SET search_path = "{schema}", public'))
            context.run_migrations()
```

---

## 9. The repository pattern

```python
# packages/persistence/src/persistence/repositories/base.py
from __future__ import annotations
from collections.abc import Sequence
from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core_types.errors import BuilderError
from persistence.errors import EntityNotFoundError


_T = TypeVar("_T")
_PK = TypeVar("_PK")


class AbstractRepository(Generic[_T, _PK]):
    """
    Generic CRUD on a single entity. Subclasses bind T to a concrete
    model and override entity_type.

    Bound to a session via DI (RequestScoped). The session has search_path
    already set by the TenantSchemaRouter.

    DESIGN: thin wrapper, not a full DAO
        ✅ Tests can call ORM directly when needed
        ✅ Cross-cutting concerns (audit, transactions) via interceptors
        ❌ Too thin to abstract DB engine; we're locked to SQLAlchemy
           (acceptable — see Q31 vs OPA tradeoff for similar pattern)
    """

    entity_type: type[_T]                              # set by subclass

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, pk: _PK) -> _T:
        """Return entity or raise EntityNotFoundError."""
        instance = await self._session.get(self.entity_type, pk)
        if instance is None:
            raise EntityNotFoundError(self.entity_type, pk)
        return instance

    async def get_optional(self, pk: _PK) -> _T | None:
        return await self._session.get(self.entity_type, pk)

    async def list(self, **filters: object) -> Sequence[_T]:
        stmt = select(self.entity_type).filter_by(**filters)
        return (await self._session.execute(stmt)).scalars().all()

    async def insert(self, instance: _T) -> _T:
        self._session.add(instance)
        await self._session.flush()                    # populate identity
        return instance

    async def delete(self, instance: _T) -> None:
        await self._session.delete(instance)
        await self._session.flush()
```

A concrete repository:

```python
# packages/persistence/src/persistence/repositories/tenant/agent_repository.py
from __future__ import annotations

from core_types.ids import AgentId
from persistence.models.tenant.agent import Agent
from persistence.repositories.base import AbstractRepository


class AgentRepository(AbstractRepository[Agent, AgentId]):
    """Agent CRUD; lives in tenant schema."""
    entity_type = Agent

    async def find_by_name(self, name: str) -> Agent | None:
        return (await self.list(name=name) or [None])[0]

    async def list_active(self) -> Sequence[Agent]:
        from sqlalchemy import select
        stmt = select(Agent).where(Agent.archived_at.is_(None))
        return (await self._session.execute(stmt)).scalars().all()
```

---

## 10. The transaction interceptor

```python
# packages/persistence/src/persistence/interceptors/transaction.py
from __future__ import annotations

from providify import AroundInvoke, Inject, Interceptor, InvocationContext, Live, Singleton

from persistence.session import AsyncSessionFactory
from providify_extensions.markers import has_marker


@Interceptor
@Singleton
class TransactionInterceptor:
    """Wraps repository write methods in an explicit BEGIN/COMMIT.

    The session is RequestScoped, so this interceptor can rely on the
    session existing. It ensures rollback on exception.

    Methods marked @Transactional are intercepted.
    """

    def __init__(self, sessions: Live[AsyncSessionFactory]) -> None:
        self._sessions = sessions

    @AroundInvoke
    async def around(self, ctx: InvocationContext):
        if not has_marker(ctx.method, "transactional"):
            return await ctx.proceed()
        # The session is already in a transaction (begin() inside
        # AsyncSessionFactory.session()). Just propagate exceptions.
        try:
            return await ctx.proceed()
        except Exception:
            # SQLAlchemy session.begin() handles rollback on raise
            raise
```

(A simpler design lets the session context manager handle commit/rollback;
this interceptor is mainly here as a hook for future cross-cutting
transactional behavior — e.g., outbox pattern publishing.)

---

## 11. The DI Configuration

```python
# packages/persistence/src/persistence/di.py
from __future__ import annotations

from providify import Configuration, Disposes, Inject, PostConstruct, PreDestroy, Provider, RequestScoped, Singleton
from providify.metadata import Scope

from core_types.tenant import TenantContext
from persistence.engine import AsyncEngineFactory
from persistence.interceptors.transaction import TransactionInterceptor
from persistence.schema_router import TenantSchemaRouter
from persistence.session import AsyncSessionFactory
from persistence.settings import PersistenceSettings
from persistence.tenant_provisioner import TenantProvisioner
from settings.loader import load_settings
from sqlalchemy.ext.asyncio import AsyncEngine


@Configuration
class PersistenceSettingsConfig:
    @Provider(singleton=True)
    def settings(self) -> PersistenceSettings:
        import os
        return load_settings(PersistenceSettings, profile=os.environ["BUILDER_PROFILE"])


@Configuration
class PersistenceConfig:
    """Persistence subsystem wiring."""

    def __init__(self, settings: Inject[PersistenceSettings]) -> None:
        self._settings = settings

    @Provider(singleton=True)
    def engine_factory(self) -> AsyncEngineFactory:
        return AsyncEngineFactory(self._settings)

    @Provider(singleton=True)
    def tenant_provisioner(
        self, engine_factory: Inject[AsyncEngineFactory],
    ) -> TenantProvisioner:
        return TenantProvisioner(engine_factory)

    @Provider(scope=Scope.REQUEST)
    def tenant_schema_router(
        self, tenant: Inject[TenantContext],
    ) -> TenantSchemaRouter:
        return TenantSchemaRouter(tenant)

    @Provider(scope=Scope.REQUEST)
    def session_factory(
        self,
        engine_factory: Inject[AsyncEngineFactory],
        router: Inject[TenantSchemaRouter],
    ) -> AsyncSessionFactory:
        return AsyncSessionFactory(engine_factory, router)

    # Repositories — one Provider each, all RequestScoped
    @Provider(scope=Scope.REQUEST)
    def agent_repo(
        self, session_factory: Inject[AsyncSessionFactory],
    ) -> AgentRepository:
        # session_factory.session() is an async context manager — but
        # repos take an AsyncSession. We use a small helper that
        # creates the repo lazily within the session context.
        ...

    @Disposes(AsyncEngine)
    async def dispose_engine(self, engine: AsyncEngine) -> None:
        await engine.dispose()
```

> **Note:** The repository wiring with RequestScoped sessions is
> nuanced — the session lives for the duration of the request, and the
> repo lives within that session. We use a `RepositoryProvider` helper
> that returns a context manager so consumers do:
>
> ```python
> async with self._repo_provider.acquire(AgentRepository) as agents:
>     agent = await agents.get(agent_id)
> ```
>
> This pattern is documented in `runner_core` and reused everywhere.

---

## 12. RLS policies (defense-in-depth)

Generated as part of every tenant migration:

```sql
-- packages/persistence/src/persistence/migrations/versions/tenant/0001_init_tenant.py
ALTER TABLE agents ENABLE ROW LEVEL SECURITY;

CREATE POLICY workspace_isolation ON agents
    FOR ALL
    USING (workspace_id = current_setting('app.current_workspace_id')::uuid)
    WITH CHECK (workspace_id = current_setting('app.current_workspace_id')::uuid);

-- Repeat for every tenant table.
```

The migration includes a helper Python function that loops over all
tenant tables and applies the policy uniformly.

---

## 13. Connection points

| Imported by | Uses |
|---|---|
| `authz` | `shared.RoleRepository`, `shared.AclGrantRepository` |
| `auth` | `shared.UserRepository`, `shared.WorkspaceRepository` |
| `audit` | `tenant.AuditLogRepository` (write-side) + cross-tenant index in shared |
| `budget` | `tenant.BudgetPolicyRepository`, `tenant.BudgetDailyRollupRepository` |
| `credentials` | `tenant.CredentialRefRepository` |
| `runner_core` | various tenant repositories (read-side) |
| `studio-api` | most repositories |
| `hitl-gateway` | `tenant.HitlCheckpointRepository` |
| `registry` | `shared.RunnerRegistrationRepository` |

`persistence` imports from `core_types`, `providify`,
`providify_extensions`, `observability` (instrumentation only),
`settings`. Stdlib + SQLAlchemy + Alembic + asyncpg + pydantic-settings.

---

## 14. Tests

### Unit (no DB)

| File | Asserts |
|---|---|
| `test_schema_router.py` | safe-id regex; raises on missing TenantContext; SQL emitted as expected |
| `test_settings.py` | env loading; defaults |

### Integration (PostgresContainer + pgvector)

| File | Asserts |
|---|---|
| `test_tenant_provisioning.py` | provision creates schema; idempotent; deprovision drops |
| `test_session_factory.py` | session has correct search_path; rolls back on exception |
| `test_agent_repository.py` | CRUD works; honors workspace isolation |
| `test_tenant_isolation.py` | full suite from `architecture/11-testing-strategy.md` §7.2 |
| `test_migrations_per_schema.py` | running tenant migrations into 3 schemas keeps version rows correct |

---

## 15. Operational notes

- **pgbouncer**: in front of the engine in self-hosted/saas. We use
  **transaction mode** because session mode breaks our `SET LOCAL`
  pattern (transaction mode resets settings per transaction; session
  mode binds connections to clients which is what we want for `SET`
  semantics). **Use session mode** with appropriate pool size.
- **Statement timeout**: `30 s` set via `connect_args`. Long-running
  reports run on a separate engine with longer timeout.
- **Vacuum**: standard autovacuum is fine for tenant tables; the audit
  log partition tables (per-month) are dropped manually after archive.
