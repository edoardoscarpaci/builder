# Phase 0 — Foundations

**Goal:** the monorepo is healthy, conventions enforced, and every
package + service exists as a stub that lints, types, builds, and
serves `/health`. Zero behavior; maximum scaffolding.

**Duration target:** 4 weeks. **Acceptance for the phase as a whole:**
a fresh contributor clones, runs `make bootstrap`, and reaches a green
state on every service inside 30 minutes.

> All stories in this file inherit the
> [Definition of Done](./00-conventions.md#5-definition-of-done---applies-to-every-story).
> Stories are listed in roughly the order a single contributor would
> tackle them solo; with multiple engineers, P0-001 is the only true
> serial blocker — everything after it parallelises by package.

---

## P0-001 through P0-006 — Workspace, tooling, CI

### P0-001 — Initialize uv workspace and root pyproject

**Epic:** P0 — Foundations
**Size:** S
**Labels:** infra
**Depends on:** none
**Touches:** `pyproject.toml`, `uv.lock`, `.gitignore`, `.python-version`
**References:** [arch/02-monorepo-layout.md §Top-level](../architecture/02-monorepo-layout.md), [tech-design/00-conventions.md](../tech-design/00-conventions.md)

**Goal:** `uv sync` on a fresh clone produces a valid lockfile and an empty workspace.

**Description:** Create the root `pyproject.toml` declaring
`[tool.uv.workspace]` with empty `members` (added by P0-007). Pin Python
≥ 3.12. Create `.python-version`. Set `requires-python = ">=3.12"`.
Commit a placeholder `uv.lock` produced by `uv lock`.

**Acceptance criteria:**
- [ ] `uv sync` exits 0 on a fresh clone with no warnings.
- [ ] `uv run python --version` reports 3.12.x.
- [ ] `.gitignore` excludes `__pycache__/`, `.venv/`, `*.egg-info`, `.uv/`.

**Out of scope:** any package or service code (P0-007), CI (P0-005).

---

### P0-002 — Add ruff config matching CODING_STANDARD.md

**Epic:** P0 — Foundations
**Size:** XS
**Labels:** infra
**Depends on:** P0-001
**Touches:** `ruff.toml`, `pyproject.toml [tool.ruff]`
**References:** [CODING_STANDARD.md](../CODING_STANDARD.md), [arch/02-monorepo-layout.md §Root pyproject](../architecture/02-monorepo-layout.md)

**Goal:** `make lint` runs ruff with the project's curated rule set and reports a deterministic result.

**Description:** Encode the rules in
`02-monorepo-layout.md`'s example pyproject snippet (`E,F,W,I,N,UP,B,
ASYNC,S,C4,PIE,RET,SIM,TID,TCH`) and any deltas required by
`CODING_STANDARD.md` (e.g., import ordering, banned imports). Set
`target-version = "py312"`. Add `[tool.ruff.lint.per-file-ignores]`
for `tests/*` allowing assertions and magic numbers.

**Acceptance criteria:**
- [ ] `uv run ruff check .` passes on the empty workspace.
- [ ] `uv run ruff format --check .` passes.
- [ ] At least one rule from `CODING_STANDARD.md` that is not in the
  default ruleset is enforced (e.g., banned `from x import *`).
- [ ] Per-file-ignores work: tests can use `assert`, but production
  code cannot.

**Notes:** Resist adding bespoke rules until at least one package exists
to catch real-world impact. Keep the config minimal.

---

### P0-003 — Configure mypy strict on type-pure packages

**Epic:** P0 — Foundations
**Size:** S
**Labels:** infra
**Depends on:** P0-001
**Touches:** `mypy.ini` or `pyproject.toml [tool.mypy]`
**References:** [tech-design/00-conventions.md](../tech-design/00-conventions.md)

**Goal:** mypy strict mode is enforced on the packages with the highest cross-cutting impact.

**Description:** Configure mypy globally with
`disallow_untyped_defs=True`, `warn_unused_ignores=True`,
`warn_redundant_casts=True`, `no_implicit_reexport=True`. Add
per-module-strict overrides for `core_types`, `providify_extensions`,
`authz` to use `--strict`. Other packages get permissive baseline that
will be tightened in later phases.

**Acceptance criteria:**
- [ ] `make types` exits 0 on the empty workspace.
- [ ] `core_types`, `providify_extensions`, `authz` listed under
  `[[tool.mypy.overrides]]` with `strict = true`.
- [ ] A deliberate type error in `core_types` is caught by `make types`
  (verify via a temporary commit, then revert).
- [ ] `--namespace-packages` and `--explicit-package-bases` set
  consistently with the `src/` layout.

**Out of scope:** strict-mode rollout for other packages — handled per
package in their respective stories.

---

### P0-004 — Add pre-commit hooks and Makefile targets

**Epic:** P0 — Foundations
**Size:** S
**Labels:** infra, devex
**Depends on:** P0-002, P0-003
**Touches:** `.pre-commit-config.yaml`, `Makefile`
**References:** [arch/02-monorepo-layout.md §Top-level](../architecture/02-monorepo-layout.md)

**Goal:** a contributor running `make bootstrap` ends up with working pre-commit hooks and a Makefile cheat sheet.

**Description:** Add `.pre-commit-config.yaml` running ruff (lint +
format), trailing-whitespace stripping, end-of-file fixer, large-file
guard, secret-scanner (e.g. `detect-secrets`). Provide Make targets:
`bootstrap` (uv sync + pre-commit install), `lint`, `format`, `types`,
`test`, `test-integration`, `test-e2e`, `clean`, `up` (compose),
`down`, `help` (default — print the others).

**Acceptance criteria:**
- [ ] `make help` lists every target with a one-line description.
- [ ] `make bootstrap` is idempotent (re-running causes no errors).
- [ ] Pre-commit hooks fire on `git commit -m "test"` and reject a
  trailing-whitespace edit.
- [ ] `detect-secrets` blocks a deliberately-committed fake AWS key.

---

### P0-005 — Set up CI (lint, types, unit tests on every PR)

**Epic:** P0 — Foundations
**Size:** M
**Labels:** infra
**Depends on:** P0-002, P0-003, P0-004
**Touches:** `.github/workflows/ci.yml`
**References:** [arch/02-monorepo-layout.md §Top-level](../architecture/02-monorepo-layout.md), [arch/13-roadmap.md §Phase 0](../architecture/13-roadmap.md)

**Goal:** every PR runs lint, types, unit tests in CI and reports back via PR check.

**Description:** GitHub Actions workflow with three parallel jobs:
`lint` (ruff check + format check), `types` (mypy), `unit` (pytest with
`-m "not integration and not e2e"`). All on Python 3.12. Use
`actions/setup-python` + `astral-sh/setup-uv@v3`. Cache `uv` and
`.uv/`. Triggers: pull_request to main + push to main.

**Acceptance criteria:**
- [ ] PR opens against main and CI runs all three jobs.
- [ ] CI completes in under 5 minutes on the empty workspace.
- [ ] A deliberately failing lint shows up as a red check on the PR.
- [ ] CI cache makes the second run ≥ 50 % faster than the first.

**Out of scope:** integration test job (P0-019), codegen-golden job
(handled in Phase 2).

---

### P0-006 — Add CODEOWNERS, CONTRIBUTING, and Renovate

**Epic:** P0 — Foundations
**Size:** XS
**Labels:** infra, docs
**Depends on:** P0-001
**Touches:** `.github/CODEOWNERS`, `CONTRIBUTING.md`, `renovate.json`
**References:** [arch/13-roadmap.md](../architecture/13-roadmap.md)

**Goal:** repository hygiene metadata exists from day one.

**Description:** Single CODEOWNER for now (`* @<owner>`); refine later
when team grows. CONTRIBUTING.md explains the
`feat/P{N}-{seq}-...` branch convention, PR title format, and DoD link.
Renovate config: weekly dependency updates, group all `pytest-*`
together.

**Acceptance criteria:**
- [ ] CODEOWNERS file at `.github/CODEOWNERS` is non-empty.
- [ ] `CONTRIBUTING.md` references `execution-plan/00-conventions.md`.
- [ ] `renovate.json` validates against the Renovate JSON schema.

---

## P0-007 through P0-013 — Package & service skeletons

### P0-007 — Scaffold all `packages/*` directories with empty pyproject

**Epic:** P0 — Foundations
**Size:** M
**Labels:** infra
**Depends on:** P0-001
**Touches:** `packages/*/pyproject.toml`, `packages/*/src/<pkg>/__init__.py`, `packages/*/tests/`
**References:** [arch/02-monorepo-layout.md §packages](../architecture/02-monorepo-layout.md)

**Goal:** every package listed in the monorepo layout exists as a uv workspace member with the canonical layout.

**Description:** For each package in `02-monorepo-layout.md`
(`core_types`, `providify_extensions`, `llm_gateway`, `memory`,
`mcp_client`, `mcp_server`, `a2a`, `openai_compat`, `persistence`,
`messaging`, `observability`, `budget`, `credentials`, `compiler`,
`codegen`, `runner_core`, `auth`, `authz`, `secrets_store`, `kms`,
`object_storage`, `audit`, `dataset`, `guardrails`, `hitl`, `settings`),
create:

```
packages/<name>/
├── pyproject.toml        ← name, version 0.0.0, py >= 3.12
├── src/<name>/
│   ├── __init__.py       ← empty + py.typed
│   └── py.typed
└── tests/
    ├── __init__.py
    └── test_smoke.py     ← imports the package, asserts True
```

Add each to root `pyproject.toml`'s `[tool.uv.workspace.members]`.

**Acceptance criteria:**
- [ ] `uv sync` resolves the workspace cleanly.
- [ ] `uv run pytest` collects ≥ 1 test per package and they pass.
- [ ] `uv run python -c "import <pkg>"` works for every package.
- [ ] `py.typed` marker file exists in every package (mypy publishes
  type info downstream).

**Out of scope:** any actual code in the packages — that comes per-
package in subsequent stories.

---

### P0-008 — Scaffold all `services/*` directories with /health stub

**Epic:** P0 — Foundations
**Size:** M
**Labels:** infra, backend
**Depends on:** P0-007
**Touches:** `services/*/pyproject.toml`, `services/*/src/<svc>/main.py`, `services/*/Dockerfile`
**References:** [arch/05-services/](../architecture/05-services/), [arch/12-deployment.md](../architecture/12-deployment.md)

**Goal:** every service is a runnable FastAPI process serving `/health`, `/readyz`, `/version`.

**Description:** For each service in `05-services/` (`studio-api`,
`compiler`, `codegen`, `runner`, `credential-store`, `registry`,
`hitl-gateway`, `telemetry-collector`), create a `pyproject.toml` with
`fastapi` + `uvicorn` deps, a `src/<svc>/main.py` with three endpoints
(returning hardcoded JSON), and a multi-stage `Dockerfile` based on
`python:3.12-slim`. Each service exposes `${SERVICE_PORT}` env var.

**Acceptance criteria:**
- [ ] `uv run uvicorn <svc>.main:app --port 8001` starts each service.
- [ ] `curl localhost:8001/health` returns `{"status": "ok"}`.
- [ ] `curl localhost:8001/version` returns the package version from
  `pyproject.toml`.
- [ ] `docker build -t builder/<svc>:dev services/<svc>` produces an
  image under 200 MB.
- [ ] Each Dockerfile uses a non-root user.

**Notes:** No business logic — these are stubs. Each service file is
≤ 30 lines.

---

### P0-009 — Implement core_types.ir Pydantic models

**Epic:** P0 — Foundations
**Size:** L
**Labels:** backend, types
**Depends on:** P0-007
**Touches:** `packages/core_types/src/core_types/ir/`, `packages/core_types/src/core_types/yaml_schema/`
**References:** [arch/04-domain-model.md](../architecture/04-domain-model.md), [tech-design/packages/core_types.md](../tech-design/packages/core_types.md)

**Goal:** the entire IR is expressible as frozen Pydantic models with full type-checking.

**Description:** Implement `ir/nodes.py` (`LlmNode`, `RouterNode`,
`HitlNode`, `TransformNode`, `MemoryNode`, `FanOutNode`, `FanInNode`,
`SubAgentNode`, `ToolNode`, `HttpCallNode`, `CodeExecuteNode`),
`ir/edges.py` (`Edge`, `ConditionalEdge`), `ir/graph.py` (`AgentGraph`),
`ir/ports.py`, `ir/refs.py` (`CredentialRef`, `McpToolRef`,
`MemoryRef`), `ir/version.py`. All models `frozen=True`, with
`extra='forbid'`. Implement `yaml_schema/v1alpha1.json` (the canonical
schema) and `yaml_schema/loader.py` that parses YAML → Pydantic IR.

**Acceptance criteria:**
- [ ] mypy strict passes on the full `core_types` package.
- [ ] All node types have a discriminated union via `kind: Literal[...]`.
- [ ] `loader.py` round-trips a fixture YAML through `IR → JSON → IR`
  byte-equivalently for the model dump.
- [ ] Unit tests cover: each node type loaded from YAML; invalid edge
  rejected with a typed error; missing required field rejected with
  the field path in the error message.
- [ ] `core_types.ir.version.API_VERSION` constant equals
  `"v1alpha1"`.

**Out of scope:** semantic validation (type-checking edges, scope
checks) — that's the compiler's job in P2.

---

### P0-010 — Implement providify_extensions qualifier taxonomy

**Epic:** P0 — Foundations
**Size:** M
**Labels:** backend, di
**Depends on:** P0-007
**Touches:** `packages/providify_extensions/src/providify_extensions/qualifiers.py`, `…/stereotypes.py`
**References:** [arch/03-providify-di-conventions.md §3](../architecture/03-providify-di-conventions.md), [arch/16-deployment-flexibility-and-providers.md](../architecture/16-deployment-flexibility-and-providers.md), [tech-design/packages/providify_extensions.md](../tech-design/packages/providify_extensions.md)

**Goal:** every `@Qualifier` declared in the architecture exists as an importable class, ready for use as `Annotated[T, Qualifier]`.

**Description:** Create per-vendor qualifiers (LLM:
`OpenAi`, `Anthropic`, `Bedrock`, `Ollama`; vector store: `PgVector`,
`Qdrant`; secrets: `Vault`, `EnvVar`; KMS: `LocalKMS`, `AwsKMS`,
`VaultKMS`; object storage: `MinIO`, `S3`, `Filesystem`; auth:
`OidcAuth`; authorizer: `Casbin`, `Opa`). Declare profile-scoped
qualifiers (`LocalDev`, `SelfHosted`, `Saas`). Add stereotype
combinations: `@TenantSingleton`, `@AuditedComponent`. Document each
qualifier with a one-line docstring.

**Acceptance criteria:**
- [ ] All qualifiers from `16-deployment-flexibility-and-providers.md`
  exist and are exported from `providify_extensions.qualifiers`.
- [ ] Tests assert each qualifier subclasses providify's `Qualifier`
  base.
- [ ] mypy strict passes.
- [ ] `from providify_extensions.qualifiers import *` is a no-op (no
  wildcard exports).

**Notes:** Keep this purely declarative; no provider implementations
yet. They land alongside their respective Protocol implementations.

---

### P0-011 — Implement providify_extensions interceptors and decorators

**Epic:** P0 — Foundations
**Size:** M
**Labels:** backend, di, observability
**Depends on:** P0-007, P0-010
**Touches:** `packages/providify_extensions/src/providify_extensions/interceptors/`, `…/decorators/`, `…/events/`
**References:** [arch/03-providify-di-conventions.md](../architecture/03-providify-di-conventions.md), [arch/10-observability-and-budget.md](../architecture/10-observability-and-budget.md)

**Goal:** the cross-cutting concerns (telemetry, audit, budget, transaction) exist as `@Interceptor` skeletons, ready to be wired around real providers in later phases.

**Description:** Create `BudgetInterceptor`, `TelemetryInterceptor`
(OTel), `AuditInterceptor`, `TransactionInterceptor`. Each is a
no-op skeleton that records an OTel span / log entry but doesn't yet
enforce any policy. Add `decorators/guardrail.py` skeleton.
`events/base.py` defines `BuilderEvent` base class.

**Acceptance criteria:**
- [ ] Each interceptor has a unit test verifying invocation order
  (using a fake provider that records calls).
- [ ] `TelemetryInterceptor` emits a span with the method name as the
  span name.
- [ ] `BudgetInterceptor` is a true no-op for now and is documented as
  such (`# Wiring lands in P3-019`).
- [ ] `BuilderEvent` is `frozen=True` Pydantic with `event_id`,
  `occurred_at`, `tenant_id`.

---

### P0-012 — Define abstract Protocols for swappable providers

**Epic:** P0 — Foundations
**Size:** L
**Labels:** backend, security, di
**Depends on:** P0-007
**Touches:** `packages/auth/src/auth/abc.py`, `packages/authz/src/authz/abc.py`, `packages/persistence/src/persistence/abc.py`, `packages/object_storage/src/object_storage/abc.py`, `packages/secrets_store/src/secrets_store/abc.py`, `packages/kms/src/kms/abc.py`, `packages/messaging/src/messaging/abc.py`, `packages/llm_gateway/src/llm_gateway/protocol.py`, `packages/memory/src/memory/vector/store.py`, `packages/budget/src/builder_budget/store.py`
**References:** [tech-design/packages/auth.md](../tech-design/packages/auth.md), [tech-design/packages/authz.md](../tech-design/packages/authz.md), [tech-design/packages/persistence.md](../tech-design/packages/persistence.md), [tech-design/packages/object_storage.md](../tech-design/packages/object_storage.md), [tech-design/packages/llm_gateway.md](../tech-design/packages/llm_gateway.md), [arch/16-deployment-flexibility-and-providers.md](../architecture/16-deployment-flexibility-and-providers.md)

**Goal:** every external-system Protocol named in the architecture is declared in code, so concrete implementations can land later without changing call sites.

**Description:** For each Protocol, define a `Protocol` class
(structural) plus an `AbstractXxx` ABC where helpful (giving
implementers a "fill-in-the-blanks" template). Include type-only
imports gated under `if TYPE_CHECKING`. No implementations yet —
just the surface area. Each Protocol has at least one example method
docstring describing the contract.

**Acceptance criteria:**
- [ ] mypy strict passes on every listed package.
- [ ] Each Protocol has a smoke test: a fake implementation declared in
  the test file conforms to the Protocol structurally
  (`runtime_checkable` or via a `cast`).
- [ ] A breaking signature change to one Protocol surfaces a mypy error
  at every package importing it.
- [ ] No Protocol method has an implementation body other than `...`.

**Notes:** This is the most important single story in Phase 0 — it
freezes the seams between layers. Get the signatures right *before*
filling them in. Pair-review this PR.

---

### P0-013 — Define messaging.contracts NATS message Pydantic models

**Epic:** P0 — Foundations
**Size:** M
**Labels:** backend, types
**Depends on:** P0-007
**Touches:** `packages/messaging/src/messaging/contracts/`, `packages/messaging/src/messaging/topics.py`
**References:** [arch/06-protocols/messaging.md](../architecture/06-protocols/messaging.md), [tech-design/03-data-flow.md](../tech-design/03-data-flow.md)

**Goal:** every event flowing on NATS is a typed Pydantic model with a versioned schema name.

**Description:** For each event named in `06-protocols/messaging.md`
(e.g., `AgentDeploymentRequested`, `AgentRunCompleted`,
`HitlCheckpointCreated`, `BudgetExceeded`, `AuditEvent`,
`TelemetryEnvelope`), declare a frozen Pydantic class with
`schema_name`, `schema_version`, `event_id`, `tenant_id`. Define
`Topic(StrEnum)` mapping each event class → topic name.

**Acceptance criteria:**
- [ ] Each event class is `frozen=True`, `extra='forbid'`.
- [ ] Round-trip JSON serialise/deserialise tests for every event.
- [ ] `Topic` enum has one entry per event class; mismatched mapping
  raises at import time.
- [ ] Schema-name uniqueness asserted by a test scanning all classes.

---

## P0-014 through P0-020 — Bootstrapping config, settings, profiles

### P0-014 — Implement settings package with profile loader

**Epic:** P0 — Foundations
**Size:** M
**Labels:** backend, infra
**Depends on:** P0-007
**Touches:** `packages/settings/src/settings/`, `infra/config/local-dev.toml`, `infra/config/self-hosted.toml`, `infra/config/saas.toml`
**References:** [arch/16-deployment-flexibility-and-providers.md](../architecture/16-deployment-flexibility-and-providers.md), [arch/12-deployment.md](../architecture/12-deployment.md)

**Goal:** `BUILDER_PROFILE=local-dev|self-hosted|saas` selects which TOML config the services load.

**Description:** Implement a Pydantic-Settings-based `AppSettings` class
loading from layered sources: defaults → profile TOML → env vars →
secrets-store fetch (stubbed for now). Add `infra/config/<profile>.toml`
seeded with the documented defaults. The `BUILDER_PROFILE` env var is
the only "magic" config; everything else is in the TOML.

**Acceptance criteria:**
- [ ] `AppSettings.load()` returns identical config across two
  successive calls (deterministic).
- [ ] Setting `BUILDER_PROFILE=invalid` raises a clear error citing the
  three valid values.
- [ ] Env vars override TOML values (test for at least one nested key
  via `BUILDER__<SECTION>__<KEY>` notation).
- [ ] `local-dev`, `self-hosted`, `saas` TOMLs are valid and load
  without errors.

---

### P0-015 — Implement core_types tenant context and identifiers

**Epic:** P0 — Foundations
**Size:** S
**Labels:** backend, types
**Depends on:** P0-009
**Touches:** `packages/core_types/src/core_types/tenant.py`, `…/identifiers.py`, `…/enums.py`
**References:** [arch/04-domain-model.md](../architecture/04-domain-model.md), [arch/09-security.md](../architecture/09-security.md)

**Goal:** the `TenantContext` carrier and all `NewType` identifiers are defined and used consistently.

**Description:** `TenantContext` (frozen) with `workspace_id: WorkspaceId`,
`region: Region`, `plan: Plan`, `request_id`, `correlation_id`.
`NewType`s for `AgentId`, `WorkspaceId`, `McpServerId`, `RunId`,
`UserId`, `RoleId`. `Scope`, `Region`, `Plan`, `ExecutionMode` enums.
`BuilderCoreError` base exception + 8–10 standard subclasses (per
`tech-design/04-error-model.md`).

**Acceptance criteria:**
- [ ] mypy strict passes.
- [ ] An attempt to pass a `WorkspaceId` where `AgentId` is expected
  fails type-check (assert via reveal_type fixture).
- [ ] `TenantContext` is hashable and frozen.
- [ ] `BuilderCoreError` has a `code: str` and `http_status: int` class
  attribute on each subclass; missing → import-time error.

---

### P0-016 — Wire DI Configuration entry points per package

**Epic:** P0 — Foundations
**Size:** L
**Labels:** backend, di
**Depends on:** P0-010, P0-012
**Touches:** `packages/*/src/<pkg>/di.py`
**References:** [tech-design/02-di-wiring-map.md](../tech-design/02-di-wiring-map.md), [arch/03-providify-di-conventions.md](../architecture/03-providify-di-conventions.md)

**Goal:** every package that contributes beans to the DI graph has a `di.py` with a `@Configuration` class registered via Python entry points.

**Description:** For each package owning beans (`auth`, `authz`,
`persistence`, `object_storage`, `secrets_store`, `kms`, `messaging`,
`llm_gateway`, `memory`, `budget`, `credentials`, `mcp_client`,
`observability`), create `di.py` exporting a `@Configuration` class.
Register via `pyproject.toml` `[project.entry-points."providify.configurations"]`.
Each `@Configuration` for now provides only stub beans (raise
`NotImplementedError`) — concrete bean providers land in the package's
own implementation story.

**Acceptance criteria:**
- [ ] A test in `services/studio-api` boots the providify container,
  iterates discovered configurations, and confirms ≥ 1 from each
  package listed above.
- [ ] Container boot time < 200 ms on the empty workspace.
- [ ] Entry-point registration documented in
  `tech-design/02-di-wiring-map.md` is verified by the test.

---

### P0-017 — Implement local-dev Docker Compose stack

**Epic:** P0 — Foundations
**Size:** L
**Labels:** infra, compose
**Depends on:** P0-008
**Touches:** `infra/compose/local-dev/docker-compose.yml`, `infra/compose/local-dev/.env`, `infra/compose/local-dev/<svc>/`
**References:** [arch/12-deployment.md §Local-dev](../architecture/12-deployment.md), [arch/16-deployment-flexibility-and-providers.md](../architecture/16-deployment-flexibility-and-providers.md)

**Goal:** `make up` launches Postgres, Redis, NATS, MinIO, Authelia, Mailpit, OTel-Collector, plus all 8 services in stub form.

**Description:** Compose file with one block per dependency
(persistent volumes mapped to `./data/<svc>`). Services depend on
their backing infra via `depends_on: condition: service_healthy`.
`Authelia` config seeded with `admin@local`. `Mailpit` for email
capture. OTel collector exporting to Tempo + Loki + Prometheus
(stub config; full observability wired in P0-021).

**Acceptance criteria:**
- [ ] `make up` brings every container to healthy in < 60 s on a
  warm machine.
- [ ] `curl http://localhost:<port>/health` returns 200 for every
  service.
- [ ] `make down` stops cleanly and `make clean` wipes
  `./data/`.
- [ ] Authelia UI reachable at <http://auth.local:9091> (with
  `/etc/hosts` line documented in README).

**Out of scope:** real config for Postgres schemas/migrations
(P1-019), real OIDC flow against Authelia (P1-002+).

---

### P0-018 — Add unit-test fixtures (TenantContext, fake providers)

**Epic:** P0 — Foundations
**Size:** M
**Labels:** test
**Depends on:** P0-015, P0-012
**Touches:** `packages/core_types/tests/fixtures/`, `packages/<each>/tests/conftest.py`
**References:** [arch/11-testing-strategy.md](../architecture/11-testing-strategy.md)

**Goal:** every package can write unit tests against fake implementations of every Protocol it depends on.

**Description:** In `core_types/tests/fixtures/` create
`fake_tenant_context()`, `fake_user_id()`, `fake_workspace_id()` etc.
For each Protocol from P0-012, write a `FakeXxx` in its package's
`tests/fakes.py` (in-memory ACL store, in-memory event publisher,
in-memory KV store, etc.). Conftests expose them as fixtures.

**Acceptance criteria:**
- [ ] `auth`, `authz`, `persistence`, `object_storage`,
  `secrets_store`, `kms`, `messaging`, `budget` each export at least
  one fake.
- [ ] Each fake conforms to its Protocol (mypy + runtime assertion).
- [ ] A reference test demonstrates use of one fake (e.g., the
  `FakeAclStore` in `authz/tests/test_acl_lookup.py`).

---

### P0-019 — Add integration-test infra (testcontainers Postgres + NATS)

**Epic:** P0 — Foundations
**Size:** M
**Labels:** test, infra
**Depends on:** P0-007
**Touches:** `tests/integration/conftest.py` (root), `.github/workflows/ci.yml`
**References:** [arch/11-testing-strategy.md](../architecture/11-testing-strategy.md)

**Goal:** `pytest -m integration` runs against ephemeral Postgres + NATS containers, both locally and in CI.

**Description:** Add a top-level `tests/integration/` with `conftest.py`
exposing session-scoped `pg_container` and `nats_container` fixtures
via `testcontainers`. CI gains an `integration` job that runs after
`unit`. Local-dev: integration tests can either use
`testcontainers` or the `make up` Compose stack (both work).

**Acceptance criteria:**
- [ ] `pytest -m integration` runs with no manually-started services.
- [ ] First-run pulls testcontainer images; second run reuses them
  (caching configured).
- [ ] CI integration job completes in < 8 minutes on the empty
  workspace.
- [ ] At least one smoke integration test exists (`SELECT 1` against
  postgres) to prove the fixtures wire up.

---

### P0-020 — Add observability defaults (OTel SDK, structured logs)

**Epic:** P0 — Foundations
**Size:** M
**Labels:** observability, backend
**Depends on:** P0-008, P0-011
**Touches:** `packages/observability/src/observability/`, all `services/*/src/<svc>/main.py`
**References:** [arch/10-observability-and-budget.md](../architecture/10-observability-and-budget.md), [tech-design/packages/observability.md](../tech-design/packages/observability.md) (write if missing)

**Goal:** every service starts up with an OTel tracer + structured (JSON) logger, configured once and reused.

**Description:** Implement `observability.tracer.init_tracer(service_name)`
and `observability.logging.init_json_logger()`. Each service's
`main.py` calls both at startup. The tracer respects
`OTEL_EXPORTER_OTLP_ENDPOINT`. Logs are JSON with
`trace_id`/`span_id` enrichment when a span is active.

**Acceptance criteria:**
- [ ] Booting `studio-api` emits a JSON log entry containing
  `service.name`, `level`, `timestamp`, `message`.
- [ ] Hitting `/health` produces an OTel span visible at the OTel
  collector (verified via the local Compose stack).
- [ ] Disabling the OTLP endpoint env var causes spans to be dropped
  silently (no crash).
- [ ] Trace context propagates from `studio-api` → `compiler` over
  HTTP (verified via a smoke test that calls between the two).

---

### P0-021 — Wire local-dev observability backends (Tempo, Loki, Grafana)

**Epic:** P0 — Foundations
**Size:** M
**Labels:** infra, compose, observability
**Depends on:** P0-017, P0-020
**Touches:** `infra/compose/local-dev/observability/`, `docker-compose.yml`
**References:** [arch/12-deployment.md §Local-dev observability](../architecture/12-deployment.md)

**Goal:** a developer has Grafana running on localhost with traces in Tempo and logs in Loki out of the box.

**Description:** Add Grafana, Loki, Tempo, Prometheus to the Compose
file. Provision Grafana datasources at startup
(`/etc/grafana/provisioning/datasources/`). Add one starter dashboard
("Builder — local dev overview") panelling service health + request
count + p95 latency.

**Acceptance criteria:**
- [ ] `make up` brings Grafana to healthy at <http://localhost:3000>
  (admin/admin).
- [ ] Grafana → Explore → Tempo: a recent trace from a `/health` call
  is visible.
- [ ] Grafana → Explore → Loki: structured logs from at least one
  service are visible.
- [ ] Provisioned dashboard is loaded and renders.

---

### P0-022 — Add ADR template and write ADR-0001 (this execution-plan structure)

**Epic:** P0 — Foundations
**Size:** XS
**Labels:** docs
**Depends on:** P0-001
**Touches:** `architecture/adr/README.md`, `architecture/adr/0001-execution-plan-structure.md`
**References:** [arch/15-open-questions.md](../architecture/15-open-questions.md)

**Goal:** future architectural decisions have a home and the format is established.

**Description:** Create `architecture/adr/` with a Markdown ADR
template (Status, Context, Decision, Consequences). ADR-0001
documents the rationale for splitting Phases 0–3 into detailed stories
and Phases 4+ into skeletons.

**Acceptance criteria:**
- [ ] `architecture/adr/README.md` describes the ADR format.
- [ ] `0001-execution-plan-structure.md` follows the template.
- [ ] `architecture/15-open-questions.md` cross-links to the ADR
  folder.

---

## Phase 0 acceptance gate

Phase 0 is `Done` only when:

- [ ] All 22 stories above show `Done`.
- [ ] A new contributor can `git clone … && make bootstrap && make up`
  and reach `/health` on every service inside 30 minutes (timed).
- [ ] CI green on a representative PR exercising lint, types, unit,
  integration jobs.
- [ ] mypy strict passes on `core_types`, `providify_extensions`,
  `authz`, with a baseline coverage report saved to
  `tools/baselines/mypy-coverage.txt`.
- [ ] No package has unimplemented `@Configuration`s outside of the
  stub registry — every `di.py` returns at least the bean signatures
  listed in `tech-design/02-di-wiring-map.md`.

When the gate is green, mark this file:

```
# Phase 0 — Foundations — STATUS: ✅ DONE  (closed YYYY-MM-DD)
```

…and refine [`phase-2-compiler-codegen.md`](./phase-2-compiler-codegen.md)
in detail (Phase 1 should already be detailed).
