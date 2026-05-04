# Phase 1 — Auth, Authz, and the Studio Skeleton

**Goal:** a user can complete an OIDC login through Authelia
(local-dev), be JIT-provisioned, land in a Studio shell, manage
workspaces, invite members via bootstrap tokens, and have every
permission decision flow through the layered RBAC + ABAC + ACL pipeline
with full audit logging.

**Duration target:** 6 weeks. Phase 1 is the highest-risk phase by
historic overrun probability — auth is intricate and authz is layered.
Resist scope creep.

> All stories inherit the
> [Definition of Done](./00-conventions.md#5-definition-of-done---applies-to-every-story).
> `Touches:` paths assume Phase 0's scaffolding is in place.

---

## Section A — Persistence groundwork (auth needs a DB)

### P1-001 — Implement persistence engine + tenant schema router

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** backend, db
**Depends on:** P0-014, P0-019
**Touches:** `packages/persistence/src/persistence/engine.py`, `…/schema_router.py`, `…/di.py`
**References:** [tech-design/packages/persistence.md](../tech-design/packages/persistence.md), [arch/07-data/postgres-schema.sql](../architecture/07-data/postgres-schema.sql), [arch/15-open-questions.md Q21-bis](../architecture/15-open-questions.md)

**Goal:** SQLAlchemy AsyncEngine boots from settings, and `TenantSchemaRouter` swaps `search_path` per request.

**Description:** Implement `engine.py` (async engine factory with
connection pooling tuned per service). `TenantSchemaRouter` is a
session-scoped bean that issues `SET LOCAL search_path = ws_<id>,
public` on each request after resolving the tenant from
`TenantContext`. The router also exposes `current_schema()` for
diagnostics.

**Acceptance criteria:**
- [ ] Async engine boots in < 50 ms.
- [ ] Integration test: two parallel requests with different
  `WorkspaceId` see different `search_path`s.
- [ ] Connection-pool exhaustion is logged with `pool.size` /
  `pool.in_use` attributes.
- [ ] `TenantSchemaRouter` rejects a tenant whose schema doesn't exist
  with `TenantSchemaMissingError` (typed).

---

### P1-002 — Implement Alembic migrations split (shared vs tenant)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** backend, db
**Depends on:** P1-001
**Touches:** `packages/persistence/src/persistence/alembic/`, `packages/persistence/src/persistence/tenant_provisioner.py`
**References:** [tech-design/packages/persistence.md](../tech-design/packages/persistence.md), [arch/07-data/](../architecture/07-data/)

**Goal:** `alembic upgrade head` runs the shared migration once on `public`, and `TenantProvisioner.create_workspace_schema()` runs the tenant migrations on a brand-new `ws_<uuid>` schema.

**Description:** Configure Alembic with two version directories
(`alembic/versions/shared/` and `alembic/versions/tenant/`). The
`env.py` selects which directory to run based on a `SCHEMA_KIND` env
var. `TenantProvisioner` creates the schema, runs tenant migrations
inside it, and registers the workspace in `public.workspaces`.

**Acceptance criteria:**
- [ ] `alembic upgrade head --tag shared` runs the shared migration.
- [ ] `TenantProvisioner.create_workspace_schema(ws_id)` produces a
  schema with all tenant tables, idempotent on repeat call.
- [ ] Integration test: create 3 workspaces in parallel, confirm 3
  schemas + 3 sets of tables.
- [ ] Rollback of a tenant migration is documented and tested in a
  migration-down test.

---

### P1-003 — Author shared schema migration (workspaces, users, members, roles)

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** backend, db
**Depends on:** P1-002
**Touches:** `packages/persistence/src/persistence/alembic/versions/shared/0001_init_shared.py`, `…/models/shared/`
**References:** [arch/07-data/postgres-schema.sql](../architecture/07-data/postgres-schema.sql)

**Goal:** the shared schema has `workspaces`, `users` (OIDC-only), `workspace_members`, `workspace_api_keys`, `roles`, `role_permissions`, `groups`, `casbin_rule`, `runner_registrations`, `refresh_tokens`, `bootstrap_tokens`.

**Description:** SQLAlchemy ORM models plus the Alembic migration
matching `07-data/postgres-schema.sql` exactly. Foreign keys, indexes,
check constraints, default expressions all encoded. `users` table is
OIDC-only per M3 (`idp_issuer`, `idp_subject`, no `password_hash`).

**Acceptance criteria:**
- [ ] Migration applies cleanly on an empty Postgres.
- [ ] Each table's structure matches `postgres-schema.sql`
  byte-for-byte (verified via a `pg_dump --schema-only` diff test).
- [ ] All `CHECK` constraints on `users.status` /
  `bootstrap_tokens.status` are present.
- [ ] Indexes on `(idp_issuer, idp_subject)`, `users.email`,
  `refresh_tokens.family_id` are in place.

---

### P1-004 — Author tenant schema migration (placeholder agent + credential tables)

**Epic:** P1 — Auth & Authz
**Size:** S
**Labels:** backend, db
**Depends on:** P1-002
**Touches:** `packages/persistence/src/persistence/alembic/versions/tenant/0001_init_tenant.py`, `…/models/tenant/`
**References:** [arch/07-data/postgres-schema.sql](../architecture/07-data/postgres-schema.sql)

**Goal:** every workspace schema gets `agent_definitions`, `agent_versions`, `credentials`, `audit_log`, `mcp_servers`, `runs` (placeholder columns OK — schema shape matters more than columns at this point).

**Description:** The tenant migration creates tables that *exist* but
may have stub columns (`id`, `workspace_id`, `created_at`, plus 1–2
placeholder columns). Real columns land in their respective phase
stories. The point is: provisioning a workspace creates a full
tenant-side surface, even if it's mostly empty.

**Acceptance criteria:**
- [ ] Provisioning a new workspace creates all tenant tables.
- [ ] All tenant tables include `workspace_id uuid NOT NULL` (defense
  in depth even though schema-per-tenant should make this impossible).
- [ ] `audit_log` is partitioned by `created_at` with a default policy
  (e.g., monthly partitions).

---

### P1-005 — Wire Postgres RLS as defense-in-depth on tenant tables

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** backend, db, security
**Depends on:** P1-004
**Touches:** `packages/persistence/src/persistence/alembic/versions/tenant/0002_rls.py`
**References:** [arch/09-security.md §RLS](../architecture/09-security.md), [arch/15-open-questions.md Q21-bis](../architecture/15-open-questions.md)

**Goal:** even if `search_path` is wrong, RLS policies prevent cross-tenant data leakage.

**Description:** Enable RLS on `agent_definitions`, `credentials`,
`audit_log`, `runs`. Policies use `current_setting('app.workspace_id')`
which the schema router sets at request entry. Bypass requires a
service role only the `tenant_provisioner` and Alembic use.

**Acceptance criteria:**
- [ ] Test: connect as the application role with workspace A, query
  workspace B's data → zero rows.
- [ ] Test: setting `app.workspace_id` to a non-existent UUID → zero
  rows on every RLS-enabled table.
- [ ] Test: bypassing the schema router (raw SQL on `public.users`
  while masquerading as another tenant) → access still denied at
  application layer.

---

## Section B — OIDC authentication (M3)

### P1-006 — Implement AuthSettings + OIDC discovery

**Epic:** P1 — Auth & Authz
**Size:** S
**Labels:** auth, backend
**Depends on:** P0-014
**Touches:** `packages/auth/src/auth/settings.py`, `…/oidc/discovery.py`
**References:** [tech-design/packages/auth.md](../tech-design/packages/auth.md), [arch/09-security.md §2](../architecture/09-security.md)

**Goal:** the platform fetches and caches the OIDC issuer's `.well-known/openid-configuration` document.

**Description:** `AuthSettings` (Pydantic) carries
`oidc_issuer_url`, `oidc_client_id`, `oidc_client_secret_ref`,
`oidc_scopes`, `oidc_redirect_uri`. `OidcDiscovery.fetch()` pulls
metadata, validates the JWKS URL, caches for 1h. Discovery failure
raises `OidcDiscoveryFailed` with the issuer URL in the message.

**Acceptance criteria:**
- [ ] Integration test against an Authelia container fetches metadata.
- [ ] Cache refresh forced by `discovery.invalidate()`.
- [ ] Network error during discovery raises `OidcDiscoveryFailed`,
  not a generic exception.
- [ ] JWKS keys are accessible via `discovery.public_keys()`.

---

### P1-007 — Implement OidcAuthProvider.begin_login (PKCE)

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** auth, backend
**Depends on:** P1-006
**Touches:** `packages/auth/src/auth/oidc/provider.py`, `…/oidc/pkce.py`, `…/oidc/state.py`
**References:** [tech-design/packages/auth.md](../tech-design/packages/auth.md), [arch/09-security.md §2.4](../architecture/09-security.md)

**Goal:** issuing `begin_login()` returns a redirect URL with `code_challenge`, `state`, `nonce` set.

**Description:** Implement the Auth-Code+PKCE flow's first leg.
Generate `code_verifier` (43-char random), derive `code_challenge`
(S256). Store `(state, verifier, nonce, intended_workspace?,
bootstrap_token?)` in a short-TTL Redis bucket (5 min). Encode `state`
to include the bootstrap-token if one was passed (signed JWT).

**Acceptance criteria:**
- [ ] `begin_login()` returns a redirect URL whose `code_challenge`
  hashes to the stored `verifier`.
- [ ] `state` is cryptographically random and one-time-use.
- [ ] State is stored in Redis with a 300s TTL.
- [ ] Bootstrap-token piggyback works: `begin_login(bootstrap=tok)`
  encodes it into `state`.

---

### P1-008 — Implement OidcAuthProvider.complete_login

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** auth, backend, security
**Depends on:** P1-007
**Touches:** `packages/auth/src/auth/oidc/provider.py`, `…/oidc/id_token.py`
**References:** [tech-design/packages/auth.md](../tech-design/packages/auth.md), [tech-design/04-error-model.md](../tech-design/04-error-model.md)

**Goal:** the IdP callback exchanges `code` for `id_token`, verifies it, and produces an `AuthenticatedSubject`.

**Description:** Validate `state` (one-time, matches stored nonce).
POST to `token_endpoint` with `code`, `code_verifier`, `client_id/secret`.
Verify the `id_token` JWT against discovery JWKS, check `iss`, `aud`,
`exp`, `iat`, `nonce`. Extract `sub`, `email`, `email_verified`,
`name`, `picture`. Return an `AuthenticatedSubject` (no platform JWT
yet — that's P1-010).

**Acceptance criteria:**
- [ ] Replay attack on `state` raises `OidcStateMismatch`.
- [ ] Tampered `nonce` raises `OidcNonceMismatch`.
- [ ] `id_token` with wrong `aud` raises `IdTokenInvalidError`.
- [ ] `email_verified=false` raises a typed error (configurable per
  policy).
- [ ] Integration test against Authelia completes the full flow end-
  to-end.

---

### P1-009 — Implement JIT user provisioning

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** auth, backend, db
**Depends on:** P1-003, P1-008
**Touches:** `packages/auth/src/auth/jit_provisioner.py`
**References:** [tech-design/packages/auth.md](../tech-design/packages/auth.md), [arch/09-security.md §2.5](../architecture/09-security.md)

**Goal:** first OIDC login for a `(idp_issuer, idp_subject)` tuple inserts a row in `users`; subsequent logins update `last_login_at`.

**Description:** `JitProvisioner.provision(authn_subject)` upserts on
`(idp_issuer, idp_subject)`. Email collisions (different `sub`, same
`email`) are explicit errors (`UserEmailCollision`). Status `suspended`
prevents login. New user → fires `UserProvisionedEvent` on the bus.

**Acceptance criteria:**
- [ ] First login creates the row; second login updates it (no
  duplicate).
- [ ] Email collision across different `sub` → 409 with typed error.
- [ ] Suspended user → 403 with `UserSuspended` error.
- [ ] `UserProvisionedEvent` published on first-login.

---

### P1-010 — Implement JwtSigner with kid rotation

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** auth, backend, security
**Depends on:** P0-016
**Touches:** `packages/auth/src/auth/jwt/signer.py`, `…/jwt/keystore.py`
**References:** [tech-design/packages/auth.md §JwtSigner](../tech-design/packages/auth.md), [arch/09-security.md §2.4](../architecture/09-security.md)

**Goal:** the platform issues short-lived (15 min) JWTs signed with a rotating EdDSA key, decoupled from the OIDC tokens.

**Description:** `JwtSigner.sign(subject, claims)` mints a JWT with
`iss=builder`, `aud=builder-api`, `kid=current`. Keys live in the
KMS provider (P0-012's `kms.abc`). Rotation is automatic at 24h. Old
`kid`s remain valid for 1h after rotation. `JwtVerifier.verify(token)`
returns the subject or raises a typed error.

**Acceptance criteria:**
- [ ] A signed token round-trips through verify.
- [ ] After forced rotation, tokens signed with old key still verify
  for 1h.
- [ ] Tokens signed with revoked key (>1h post-rotation) fail verify.
- [ ] Verifier accepts only `EdDSA`; `none`, `HS256`, etc. raise.
- [ ] JWKS endpoint (`/.well-known/jwks.json`) exposes both current
  and previous keys during rotation grace window.

---

### P1-011 — Implement refresh-token rotation with reuse detection

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** auth, backend, security, db
**Depends on:** P1-003, P1-010
**Touches:** `packages/auth/src/auth/refresh_tokens.py`
**References:** [tech-design/packages/auth.md §refresh tokens](../tech-design/packages/auth.md), [arch/09-security.md §2.6](../architecture/09-security.md)

**Goal:** issuing a new pair of (access_token, refresh_token) rotates the refresh family; re-use of a rotated refresh token revokes the entire family.

**Description:** Each refresh token is `(family_id, generation)`. On
exchange, the current generation is consumed and `generation+1` is
issued. A request with a `generation < current` triggers
`RefreshTokenReuse`, which marks the entire `family_id` revoked and
fires a `RefreshTokenFamilyRevoked` event (the user is forced to log
in again across all sessions in that family).

**Acceptance criteria:**
- [ ] Normal rotation: token N invalid after token N+1 issued.
- [ ] Reuse of token N after N+1 issued → entire family revoked.
- [ ] Family revoke is atomic (no race where one token survives).
- [ ] Event published on revocation.
- [ ] Test: 1000 concurrent rotations on the same family — at most
  one survives.

---

### P1-012 — Implement API-key verification (`sk_live_…`)

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** auth, backend, security
**Depends on:** P1-003, P1-010
**Touches:** `packages/auth/src/auth/api_keys.py`
**References:** [tech-design/packages/auth.md §API keys](../tech-design/packages/auth.md)

**Goal:** API keys can be issued, verified, rotated, and revoked.

**Description:** `ApiKey.create(workspace_id, scopes, label)` returns
the plaintext `sk_live_<base32>` once + stores `argon2id(hash)`.
`ApiKey.verify(key)` is constant-time hash check; on success returns
the workspace + scopes. Revocation marks `revoked_at`. Lookup uses
the first 12 chars as an index to avoid full-table scan.

**Acceptance criteria:**
- [ ] Issue → verify round-trip works.
- [ ] Verify with wrong key returns `ApiKeyInvalid` (not generic).
- [ ] Revoked key fails verify.
- [ ] Verify p99 ≤ 5ms with 100k keys (load test).
- [ ] Plaintext key never persisted; only the hash + first-12 index.

---

### P1-013 — Implement BootstrapManager

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** auth, backend, security
**Depends on:** P1-007, P1-009
**Touches:** `packages/auth/src/auth/bootstrap.py`
**References:** [tech-design/packages/auth.md §Bootstrap](../tech-design/packages/auth.md), [arch/15-open-questions.md Q52](../architecture/15-open-questions.md)

**Goal:** an admin can mint a single-use, time-boxed bootstrap token that, when consumed alongside an OIDC login, makes the resulting user the first owner of a workspace.

**Description:** `BootstrapManager.mint(email, role, ttl=15min)` →
returns a `bootstrap_token` (signed JWT, single-use, ttl-bounded).
The token's `email` claim must match the OIDC `email_verified=true`
claim. On `complete_login()`, if a bootstrap token is in `state` and
the email matches, the user is added to the workspace with the role.
On mismatch → `BootstrapEmailMismatch`. On replay → `BootstrapAlreadyConsumed`.

**Acceptance criteria:**
- [ ] Mint → consume happy path: user gets workspace ownership.
- [ ] Token expired → `BootstrapTokenExpired`.
- [ ] Token consumed twice → second attempt `BootstrapAlreadyConsumed`.
- [ ] Email in token ≠ email in id_token → `BootstrapEmailMismatch`.
- [ ] Token signed with revoked kid → `BootstrapTokenInvalid`.

---

### P1-014 — Implement `builder bootstrap-owner` CLI command

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** backend, devex
**Depends on:** P1-013
**Touches:** `tools/builder-cli/src/builder_cli/commands/bootstrap_owner.py`
**References:** [arch/12-deployment.md §First-run UX](../architecture/12-deployment.md), [arch/13-roadmap.md Phase 1 Acceptance](../architecture/13-roadmap.md)

**Goal:** an operator running `builder bootstrap-owner --email me@local` gets a one-time URL that, when opened, completes OIDC and grants workspace ownership.

**Description:** The CLI hits a privileged endpoint
(`POST /api/v1/internal/bootstrap`) authenticated by a long-lived
local-machine secret (read from `~/.builder/admin-token` provisioned
by Compose). The endpoint mints the bootstrap token and prints the
full URL: `https://<host>/auth/login?bootstrap=<jwt>`.

**Acceptance criteria:**
- [ ] CLI installable via `uv pip install -e tools/builder-cli`.
- [ ] `builder bootstrap-owner --help` prints clear usage.
- [ ] Running it against the local-dev stack returns a clickable URL.
- [ ] Opening the URL completes OIDC and lands the user in the
  workspace as owner.
- [ ] Without `~/.builder/admin-token`, CLI exits with a clear error.

---

### P1-015 — Implement OIDC suspension propagation

**Epic:** P1 — Auth & Authz
**Size:** S
**Labels:** auth, backend
**Depends on:** P1-009
**Touches:** `packages/auth/src/auth/suspension_check.py`
**References:** [arch/09-security.md §2.7](../architecture/09-security.md), [tech-design/packages/auth.md](../tech-design/packages/auth.md)

**Goal:** if the IdP marks a user disabled, the platform follows within `last_idp_check_ttl` (default 1h).

**Description:** On every `JwtVerifier.verify()`, if `now -
user.last_idp_check_at > ttl`, asynchronously fetch the IdP's
`/userinfo` endpoint and update `last_idp_check_at`. If the IdP
returns 401/403, mark `users.status = 'suspended'` and revoke all
refresh tokens for the user. Subsequent JWT verify fails with
`UserSuspended`.

**Acceptance criteria:**
- [ ] User active in IdP → JWT verify succeeds.
- [ ] User disabled in IdP → within 1h, JWT verify fails on the
  platform side.
- [ ] Refresh tokens are revoked on suspension.
- [ ] Async check does not block the request critical path.

---

### P1-016 — Configure Authelia in local-dev compose

**Epic:** P1 — Auth & Authz
**Size:** S
**Labels:** compose, infra, auth
**Depends on:** P0-017
**Touches:** `infra/compose/local-dev/authelia/configuration.yml`, `…/users_database.yml`
**References:** [arch/12-deployment.md §local-dev compose](../architecture/12-deployment.md)

**Goal:** Authelia in compose comes pre-configured with OIDC enabled and a single seeded user `admin@local / admin`.

**Description:** Authelia config enables the OIDC provider with the
platform's `client_id`/`client_secret` from `.env`. PKCE required.
Issuer URL = `https://auth.local:9091`. One pre-seeded user. JWT
signing key seeded for reproducibility (dev only).

**Acceptance criteria:**
- [ ] `make up` → Authelia healthy.
- [ ] `<https://auth.local:9091/.well-known/openid-configuration>`
  returns valid metadata.
- [ ] `admin@local` can log in via Authelia UI.
- [ ] Documented in README: TLS cert (self-signed) and host-file
  setup.

---

## Section C — Authorization (RBAC + ABAC + ACL)

### P1-017 — Implement Authorizer Casbin core (RBAC)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** authz, backend
**Depends on:** P1-003, P0-012
**Touches:** `packages/authz/src/authz/casbin_authorizer.py`, `…/model.conf`, `…/repo.py`
**References:** [tech-design/packages/authz.md](../tech-design/packages/authz.md), [arch/09-security.md §3](../architecture/09-security.md)

**Goal:** `authorize(subject, action, resource)` consults Casbin policies stored in `casbin_rule` and returns Allow / Deny / NotApplicable.

**Description:** Use Casbin's `AsyncEnforcer` with a Postgres adapter
(custom — no third-party dep). Policy model supports `role`-based +
`resource`-typed permissions. Built-in roles seeded on workspace
creation: `Owner`, `Admin`, `Developer`, `Viewer`. Each has a
documented permission set.

**Acceptance criteria:**
- [ ] `authorize(owner, deploy, agent)` returns `Allow`.
- [ ] `authorize(viewer, deploy, agent)` returns `Deny`.
- [ ] Adding a role at runtime is reflected within 5s without restart.
- [ ] p99 authorize latency < 5ms with 10k policies.
- [ ] Built-in roles seeded automatically on workspace creation.

---

### P1-018 — Implement ABAC condition evaluator + built-in policy library

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** authz, backend
**Depends on:** P1-017
**Touches:** `packages/authz/src/authz/abac/`
**References:** [tech-design/packages/authz.md §ABAC](../tech-design/packages/authz.md), [arch/09-security.md §3](../architecture/09-security.md)

**Goal:** policies expressed as conditions (e.g., `subject.mfa_recent && resource.tenant == subject.tenant`) compose with RBAC results via deny-overrides.

**Description:** Policy DSL is a strict subset of CEL or a small
custom expression evaluator (no eval-of-strings). Built-in library:
`enforce-workspace-isolation`, `export-requires-mfa`,
`production-deploy-business-hours-only`, `prod-credential-write-blocked`.
Each is a registered policy with metadata and a `precondition` filter.

**Acceptance criteria:**
- [ ] `enforce-workspace-isolation` blocks cross-workspace access for
  every resource type (test matrix).
- [ ] `export-requires-mfa` blocks export when `subject.mfa_recent ==
  false`.
- [ ] Policy DSL rejects unsafe expressions at parse time (no
  attribute access outside whitelist).
- [ ] Adding a custom policy via API works end-to-end.

---

### P1-019 — Implement ACL store (grant/revoke + lookup precedence)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** authz, backend, db
**Depends on:** P1-003, P1-017
**Touches:** `packages/authz/src/authz/acl/`
**References:** [tech-design/packages/authz.md §ACL](../tech-design/packages/authz.md), [arch/09-security.md §3 ACL precedence](../architecture/09-security.md)

**Goal:** ACL grants on individual resources override role-based defaults, with explicit precedence: deny > user-direct > group-direct > role-default.

**Description:** ACL entries: `(resource_type, resource_id,
subject_type [user/group/role], subject_id, permission [allow/deny])`.
`Authorizer.authorize()` consults ACL *first*; if a deny matches → final
deny. If an allow matches → check ABAC; if ABAC passes → final allow.
If no ACL entry → fall through to RBAC. Lookup uses a 2-level cache
(workspace-scoped, request-scoped).

**Acceptance criteria:**
- [ ] Direct deny ACL on a resource overrides admin role allow.
- [ ] User-direct allow takes precedence over group-direct deny.
- [ ] Cache hit ratio > 95 % on a representative trace.
- [ ] Grant/revoke API mutations invalidate the cache atomically.

---

### P1-020 — Wire authorizer into FastAPI middleware

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** authz, backend
**Depends on:** P1-019
**Touches:** `packages/authz/src/authz/middleware.py`, `services/studio-api/src/studio_api/main.py`
**References:** [tech-design/packages/authz.md §middleware](../tech-design/packages/authz.md), [arch/09-security.md](../architecture/09-security.md)

**Goal:** decorating an endpoint with `@require_permission("agent:deploy")` enforces the layered authz stack and audit-logs every decision.

**Description:** The decorator extracts the resource (path-param or
body-extractor), looks up `TenantContext` from middleware, calls
`Authorizer.authorize()`, and either proceeds or raises `403 Forbidden`.
Every decision (allow + deny) flows to `audit_log`.

**Acceptance criteria:**
- [ ] Test: anonymous user on `@require_permission` endpoint → 401.
- [ ] Test: authenticated viewer on owner-only endpoint → 403 with
  policy id in error body.
- [ ] Allow decision logged to `audit_log` with permission, resource,
  decision, policy_id.
- [ ] Decorator can be stacked (`@require_permission("a")
  @require_permission("b")`) — both checked.

---

## Section D — Studio API + Frontend shell

### P1-021 — Implement /api/v1/auth/* endpoints (login, callback, refresh, logout)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** auth, backend, studio
**Depends on:** P1-008, P1-010, P1-011
**Touches:** `services/studio-api/src/studio_api/routes/auth.py`
**References:** [tech-design/services/studio-api.md](../tech-design/services/studio-api.md) (write if missing), [tech-design/packages/auth.md](../tech-design/packages/auth.md)

**Goal:** the Studio frontend has a stable, documented auth surface.

**Description:** Endpoints: `GET /auth/login` (redirect to IdP),
`GET /auth/callback` (handles IdP callback), `POST /auth/refresh`
(exchange refresh for new pair), `POST /auth/logout` (revoke refresh
family + IdP single-logout). All emit OpenAPI schemas.

**Acceptance criteria:**
- [ ] OpenAPI spec includes all 4 endpoints with request/response
  shapes.
- [ ] E2E happy path: login → callback → refresh → logout works.
- [ ] Logout revokes the entire refresh family.
- [ ] Cookies are `Secure`, `HttpOnly`, `SameSite=Lax`.

---

### P1-022 — Implement /api/v1/workspaces endpoints (CRUD + member management)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** authz, backend, studio
**Depends on:** P1-002, P1-013, P1-020
**Touches:** `services/studio-api/src/studio_api/routes/workspaces.py`
**References:** [tech-design/services/studio-api.md](../tech-design/services/studio-api.md)

**Goal:** owners can create, list, update workspaces and invite/remove members.

**Description:** Endpoints: `POST /workspaces` (creates schema +
seeds roles + makes caller `Owner`), `GET /workspaces`,
`PATCH /workspaces/:id`, `DELETE /workspaces/:id` (soft-delete),
`POST /workspaces/:id/invite` (mints bootstrap token + emails it),
`DELETE /workspaces/:id/members/:user_id`.

**Acceptance criteria:**
- [ ] Creating a workspace runs the tenant migration in the new
  schema.
- [ ] Inviting a member sends an email (via Mailpit in local-dev) with
  the bootstrap URL.
- [ ] Removing a member revokes their refresh tokens.
- [ ] Listing workspaces respects ABAC (cross-workspace isolation).

---

### P1-023 — Implement /api/v1/roles + /api/v1/acl + /api/v1/policies endpoints

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** authz, backend, studio
**Depends on:** P1-019, P1-020, P1-022
**Touches:** `services/studio-api/src/studio_api/routes/{roles,acl,policies}.py`
**References:** [tech-design/services/studio-api.md](../tech-design/services/studio-api.md), [tech-design/packages/authz.md](../tech-design/packages/authz.md)

**Goal:** workspace admins can CRUD roles, grant/revoke ACL, and add custom ABAC policies via the API.

**Description:** Standard CRUD on each. Role assignments cascade via
Casbin's `g` policies. ACL CRUD is per-resource. ABAC policy CRUD
includes a "preview against current request" endpoint that returns
allow/deny + matched policy id.

**Acceptance criteria:**
- [ ] All CRUD endpoints documented in OpenAPI.
- [ ] Adding a role assignment is reflected in the next request's
  authz decision (no caching delay > 5s).
- [ ] Custom ABAC policy with invalid expression rejected at create
  time with line/column.
- [ ] All mutation endpoints write audit log entries.

---

### P1-024 — Studio shell: project setup (React + Vite + tsconfig + Tailwind)

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** frontend, infra
**Depends on:** P0-001
**Touches:** `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/tailwind.config.ts`
**References:** [arch/08-frontend/](../architecture/08-frontend/), [arch/02-monorepo-layout.md §frontend](../architecture/02-monorepo-layout.md)

**Goal:** `pnpm dev` (or `bun dev`) starts a Vite dev server with hot reload, TypeScript strict, and Tailwind configured.

**Description:** Pin Node, declare dependencies (`react`, `react-dom`,
`react-router`, `@tanstack/react-query`, `zod`, `axios` or `fetch`).
Tailwind v4 with the design tokens from
`08-frontend/design-system.md`. ESLint + Prettier wired.

**Acceptance criteria:**
- [ ] `pnpm dev` runs with no errors.
- [ ] TypeScript strict mode is on; a deliberate error fails
  type-check.
- [ ] Tailwind utility (e.g., `bg-brand-500`) renders correctly in a
  smoke component.
- [ ] CI step lints + type-checks + builds the frontend.

---

### P1-025 — Studio shell: login page + auth context

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** frontend, auth
**Depends on:** P1-021, P1-024
**Touches:** `frontend/src/pages/Login.tsx`, `frontend/src/auth/AuthProvider.tsx`, `…/auth/api.ts`
**References:** [arch/08-frontend/](../architecture/08-frontend/)

**Goal:** the user lands on `/login`, clicks "Sign in", completes OIDC, returns to `/` authenticated.

**Description:** `AuthProvider` React context manages the platform JWT
(stored in HttpOnly cookie) + a parsed `user` object. Login button
redirects to `/auth/login`. Refresh-token rotation handled
silently in a `useEffect` watcher with exponential backoff on
failure. Bootstrap-token query param is forwarded to the login
endpoint.

**Acceptance criteria:**
- [ ] Unauthed user on `/` is redirected to `/login`.
- [ ] Successful OIDC roundtrip lands on `/`.
- [ ] Refresh runs ~5min before access-token expiry without user
  awareness.
- [ ] Logout clears state + cookies and redirects to `/login`.

---

### P1-026 — Studio shell: workspace selector + member management UI

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** frontend, authz, studio
**Depends on:** P1-022, P1-025
**Touches:** `frontend/src/pages/Workspaces/`, `frontend/src/pages/Members/`
**References:** [arch/08-frontend/](../architecture/08-frontend/)

**Goal:** the user can create a workspace, switch between workspaces, view members, invite a new member, and remove a member.

**Description:** Workspace switcher in top nav. Members table with
role chip and "Remove" action. Invite modal: email + role picker →
calls `/workspaces/:id/invite` and shows the bootstrap URL on success.
Confirmation dialogs for destructive actions.

**Acceptance criteria:**
- [ ] Creating a workspace via UI succeeds and the user is redirected
  to it.
- [ ] Inviting a member surfaces a copyable URL.
- [ ] Member removal requires confirmation.
- [ ] Workspace switcher updates active workspace in the URL +
  context.

---

### P1-027 — Studio shell: role editor UI

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** frontend, authz, studio
**Depends on:** P1-023, P1-026
**Touches:** `frontend/src/pages/Roles/`
**References:** [arch/08-frontend/](../architecture/08-frontend/)

**Goal:** an admin can browse built-in + custom roles, see permissions per role, add a custom role with selected permissions.

**Description:** Roles list view; click into a role to see its
permissions matrix. "Add role" form with a multi-select of permissions
grouped by resource type. Edit and delete (custom roles only) wired.

**Acceptance criteria:**
- [ ] Built-in roles are displayed read-only with a badge.
- [ ] Adding a custom role with no permissions is rejected.
- [ ] Editing a role refreshes the permissions matrix optimistically.
- [ ] Deleting a role still in use shows a warning (cascade
  prevention).

---

## Section E — Audit, telemetry, and end-to-end glue

### P1-028 — Implement audit_log writer (every authz decision + state change)

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** observability, backend, security
**Depends on:** P1-004, P1-020
**Touches:** `packages/audit/src/audit/writer.py`, `packages/audit/src/audit/di.py`
**References:** [arch/09-security.md §4](../architecture/09-security.md), [arch/10-observability-and-budget.md](../architecture/10-observability-and-budget.md)

**Goal:** every permission check and every mutation produces an `audit_log` row, async, with no critical-path overhead.

**Description:** `AuditWriter.write(event)` enqueues to a NATS topic;
the audit consumer flushes batches into Postgres. Schema includes
`actor_id`, `action`, `resource_type`, `resource_id`, `decision`,
`policy_id`, `request_id`, `ip`, `user_agent`. Hash-chained for
tamper detection.

**Acceptance criteria:**
- [ ] An authz decision produces a row within 1s.
- [ ] Critical path overhead < 1ms per decision.
- [ ] Tamper test: editing a row breaks the chain on the next verify.
- [ ] Audit consumer survives Postgres downtime via NATS replay.

---

### P1-029 — Wire OTel spans on all auth + authz boundaries

**Epic:** P1 — Auth & Authz
**Size:** S
**Labels:** observability, backend
**Depends on:** P0-020, P1-008, P1-017
**Touches:** `packages/auth/`, `packages/authz/`
**References:** [arch/10-observability-and-budget.md](../architecture/10-observability-and-budget.md)

**Goal:** every external IdP call, JWT verify, authz decision is wrapped in an OTel span.

**Description:** Use providify `@TelemetryInterceptor` declaratively
where possible. Add explicit spans for the OIDC token-exchange call
(remote latency = critical SRE signal).

**Acceptance criteria:**
- [ ] A login flow produces a trace with spans for: discovery,
  begin_login, callback, token_exchange, jwks_verify, jit_provision.
- [ ] Authz decision span includes `authz.decision`, `authz.policy_id`
  attributes.
- [ ] Failed verify spans set `status=ERROR` with the exception type.

---

## Section F — End-to-end test gate

### P1-030 — E2E test: bootstrap-owner CLI → OIDC → workspace owner

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** e2e, test
**Depends on:** P1-014, P1-016, P1-022, P1-025
**Touches:** `tests/e2e/test_bootstrap_owner.py`
**References:** [arch/13-roadmap.md Phase 1 acceptance](../architecture/13-roadmap.md)

**Goal:** the end-to-end first-owner flow works against the local-dev stack with no manual steps.

**Description:** Test orchestrates: `make up` (already running);
`builder bootstrap-owner --email me@local`; opens the URL via
`playwright`; completes Authelia login; asserts user is workspace
owner via API; logs out.

**Acceptance criteria:**
- [ ] Test runs in CI under `make test-e2e` in < 90 s.
- [ ] Test is hermetic — no leftover state in Postgres after run.
- [ ] Test re-runs cleanly on a single machine (idempotent setup).

---

### P1-031 — E2E test: invite-member flow with email pickup

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** e2e, test
**Depends on:** P1-026, P1-030
**Touches:** `tests/e2e/test_invite_member.py`
**References:** [arch/13-roadmap.md Phase 1 acceptance](../architecture/13-roadmap.md)

**Goal:** the invite flow works from owner UI → email → member OIDC → workspace member.

**Description:** Owner clicks "Invite" → fills form. Test polls
Mailpit's API for the email. Extracts URL. New browser context
(fresh user) opens URL → OIDC → asserts member is in workspace.

**Acceptance criteria:**
- [ ] Test runs in < 2 min.
- [ ] Mailpit poll has a 30s timeout with retries.
- [ ] Member's role matches the role chosen during invite.

---

### P1-032 — E2E test: refresh-token reuse-detection revokes family

**Epic:** P1 — Auth & Authz
**Size:** S
**Labels:** e2e, test, security
**Depends on:** P1-011, P1-021
**Touches:** `tests/e2e/test_refresh_reuse.py`
**References:** [arch/13-roadmap.md Phase 1 acceptance](../architecture/13-roadmap.md)

**Goal:** the security control around refresh-token reuse is verified end-to-end.

**Description:** Login → save refresh1 → call `/auth/refresh` → save
refresh2 → call `/auth/refresh` with refresh1 (reuse) → expect 401 →
attempt refresh2 → also 401 (family revoked). Audit log shows
`RefreshTokenFamilyRevoked` event.

**Acceptance criteria:**
- [ ] Reuse triggers family revocation atomically.
- [ ] Audit log entry exists with the user id + family id.

---

### P1-033 — E2E test: cross-workspace isolation via API + RLS

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** e2e, test, security
**Depends on:** P1-005, P1-018, P1-022
**Touches:** `tests/e2e/test_cross_tenant_isolation.py`
**References:** [arch/09-security.md](../architecture/09-security.md), [arch/13-roadmap.md](../architecture/13-roadmap.md)

**Goal:** even with a forged JWT claim or a misrouted query, no data leaks across workspaces.

**Description:** Two workspaces (A, B). User of A attempts to
GET workspace B's resources via:
1. Plain API call (expect 403).
2. Forged `workspace_id` in path with valid JWT (expect 403 — ABAC blocks).
3. Direct SQL bypassing the schema router (expect 0 rows — RLS blocks).

**Acceptance criteria:**
- [ ] All three scenarios fail cleanly with no data leakage.
- [ ] Each failure produces the expected typed error code.

---

### P1-034 — E2E test: Keycloak variant (Helm, not compose)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** e2e, test, helm, auth
**Depends on:** P1-008, P1-016
**Touches:** `tests/e2e/helm/test_keycloak_variant.py`
**References:** [arch/12-deployment.md §Helm](../architecture/12-deployment.md), [arch/15-open-questions.md Q51](../architecture/15-open-questions.md)

**Goal:** swapping the OIDC backend to Keycloak in the Helm chart preserves identical platform behavior.

**Description:** Spin up a kind cluster, install the Helm chart with
`auth.backend=keycloak`, run the same login + invite flow as P1-030,
P1-031.

**Acceptance criteria:**
- [ ] Helm install completes in < 5 min on CI.
- [ ] All P1-030, P1-031 assertions pass against Keycloak.
- [ ] Test cleans up the cluster (or uses a per-test namespace).

---

### P1-035 — E2E test: Dex variant (Helm)

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** e2e, test, helm, auth
**Depends on:** P1-034
**Touches:** `tests/e2e/helm/test_dex_variant.py`
**References:** [arch/12-deployment.md §Helm](../architecture/12-deployment.md), [arch/15-open-questions.md Q51](../architecture/15-open-questions.md)

**Goal:** the Dex backend works identically.

**Description:** Same as P1-034 but `auth.backend=dex`.

**Acceptance criteria:**
- [ ] Helm install completes.
- [ ] All P1-030 + P1-031 assertions pass against Dex.

---

### P1-036 — E2E test: authz matrix from testing-strategy doc

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** e2e, test, authz, security
**Depends on:** P1-019, P1-020
**Touches:** `tests/e2e/test_authz_matrix.py`
**References:** [arch/11-testing-strategy.md §7.1](../architecture/11-testing-strategy.md)

**Goal:** the explicit authz matrix in `11-testing-strategy.md §7.1` is fully covered.

**Description:** Generate test cases from a YAML matrix
(`tests/e2e/fixtures/authz-matrix.yaml`) covering rows: subject role
× action × resource × expected outcome. Each row is one parametrised
test.

**Acceptance criteria:**
- [ ] Matrix has ≥ 60 rows (covers Owner, Admin, Developer, Viewer ×
  10+ actions × 3 resource types).
- [ ] All rows pass.
- [ ] A failing row reports the matrix coordinate clearly.

---

## Section G — Helm scaffolding (Phase 1 prerequisite for P1-034/P1-035)

### P1-037 — Author base Helm chart with subcharts (Postgres, Redis, NATS)

**Epic:** P1 — Auth & Authz
**Size:** L
**Labels:** helm, infra
**Depends on:** P0-008
**Touches:** `infra/helm/builder/Chart.yaml`, `…/values.yaml`, `…/templates/`
**References:** [arch/12-deployment.md §Helm](../architecture/12-deployment.md)

**Goal:** `helm install builder ./infra/helm/builder` deploys all 8 services + Postgres + Redis + NATS to a kind cluster.

**Description:** Umbrella chart depending on Bitnami `postgresql`,
`redis`, and a NATS chart. One Deployment + Service per platform
service. Profile-aware values: default `auth.backend=authelia`
with subchart variants documented but not yet wired (those are
P1-038, P1-039).

**Acceptance criteria:**
- [ ] `helm template` produces valid Kubernetes YAML.
- [ ] `helm install` on kind succeeds and all pods reach Ready.
- [ ] `kubectl exec` into studio-api → `/health` returns 200.
- [ ] Chart `Chart.yaml` versions match `pyproject.toml` versions.

---

### P1-038 — Helm chart: Authelia / Keycloak / Dex variants

**Epic:** P1 — Auth & Authz
**Size:** M
**Labels:** helm, auth
**Depends on:** P1-037
**Touches:** `infra/helm/builder/templates/auth/`
**References:** [arch/12-deployment.md](../architecture/12-deployment.md), [arch/15-open-questions.md Q51](../architecture/15-open-questions.md)

**Goal:** setting `auth.backend = authelia | keycloak | dex` in values selects the right OIDC IdP subchart and config.

**Description:** Three sub-template branches; only the selected
backend is deployed. Each branch wires its own
`oidc_issuer_url` into the `studio-api` config.

**Acceptance criteria:**
- [ ] `auth.backend=authelia` → only Authelia pods.
- [ ] `auth.backend=keycloak` → only Keycloak pods.
- [ ] `auth.backend=dex` → only Dex pods.
- [ ] Lint (`helm lint`) green for all three values combinations.

---

## Phase 1 acceptance gate

Phase 1 is `Done` only when:

- [ ] All 38 stories above show `Done`.
- [ ] E2E test suite (P1-030 .. P1-036) green in CI.
- [ ] Helm variants (P1-034, P1-035) green in CI.
- [ ] Authz matrix (P1-036) ≥ 60 rows, 100 % pass.
- [ ] Operator runbook for "first-time install" exists in
  `docs/runbooks/first-install.md` and is followed by a non-engineer
  successfully (timed dogfood).
- [ ] Independent security review of the auth + authz packages
  (internal, not third-party — that's Phase 9) signed off.

When green, mark this file `STATUS: ✅ DONE` and refine
[`phase-3-runner-protocols.md`](./phase-3-runner-protocols.md) (Phase 2 should already be detailed).
