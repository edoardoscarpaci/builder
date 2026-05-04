# 09 — Security: Authentication, Authorization (RBAC + ABAC + ACL), and Multi-Tenancy

> **Scope.** This is the deepest single document in the architecture set
> because security is non-orthogonal — auth, authz, tenancy, audit, and
> network all interlock. Reads in three layers:
>
> 1. **Authentication** — *who* is the request from?
> 2. **Authorization (the layered model: RBAC + ABAC + ACL)** — *what* can
>    they do?
> 3. **Multi-tenancy isolation** — *how* do we keep tenants from each other?
>
> Plus: the management UI for permissions, audit hooks, and threat model.

---

## Table of Contents

1. [Threat model and security goals](#1-threat-model-and-security-goals)
2. [Authentication](#2-authentication)
3. [The layered authorization model: RBAC + ABAC + ACL](#3-the-layered-authorization-model-rbac--abac--acl)
4. [Casbin as the policy engine](#4-casbin-as-the-policy-engine)
5. [The authorization Protocol and runtime flow](#5-the-authorization-protocol-and-runtime-flow)
6. [Domain model](#6-domain-model)
7. [Resource taxonomy and action verbs](#7-resource-taxonomy-and-action-verbs)
8. [The default role + permission matrix](#8-the-default-role--permission-matrix)
9. [ABAC policy library](#9-abac-policy-library)
10. [ACL grants — direct overrides](#10-acl-grants--direct-overrides)
11. [Authorization at the API layer](#11-authorization-at-the-api-layer)
12. [Authorization at the agent-runtime layer](#12-authorization-at-the-agent-runtime-layer)
13. [Multi-tenancy isolation strategy](#13-multi-tenancy-isolation-strategy)
14. [Audit trail](#14-audit-trail)
15. [Studio UI for managing permissions](#15-studio-ui-for-managing-permissions)
16. [Secrets, encryption, network](#16-secrets-encryption-network)
17. [Open questions](#17-open-questions)

---

## 1. Threat Model and Security Goals

### 1.1 Trust boundaries

```
┌─────────────────────────────────────────────────────────────┐
│  EXTERNAL                                                    │
│  - End users (browser)                                       │
│  - External agents (A2A clients)                             │
│  - MCP clients calling /v1/chat/completions                  │
└──────────────────────┬──────────────────────────────────────┘
                       │ TLS, AuthN required
┌──────────────────────▼──────────────────────────────────────┐
│  EDGE (API Gateway / ingress)                                │
│  - Rate limit, JWT verify, route                             │
└──────────────────────┬──────────────────────────────────────┘
                       │ Internal mTLS
┌──────────────────────▼──────────────────────────────────────┐
│  CONTROL PLANE                                               │
│  - studio-api, compiler, codegen, registry, hitl-gateway,   │
│    credential-store                                          │
└──────────────────────┬──────────────────────────────────────┘
                       │ Internal mTLS, scoped tokens
┌──────────────────────▼──────────────────────────────────────┐
│  EXECUTION PLANE                                             │
│  - runner pods (multi-tenant; bulkhead per agent)            │
└──────────────────────┬──────────────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────────────┐
│  DATA PLANE                                                  │
│  - Postgres, Redis, NATS, Object Store, Secret Store         │
└─────────────────────────────────────────────────────────────┘
```

### 1.2 Adversaries we defend against

| # | Adversary | Goal | Primary defenses |
|---|---|---|---|
| A1 | Tenant T1 user | Read tenant T2's data | RBAC + ABAC same-workspace check + RLS |
| A2 | Tenant T1 user | Exfiltrate T1 secret to their browser | Bootstrap endpoint never returns plaintext to client; KMS-wrapped exports only |
| A3 | Compromised LLM | Returns prompt-injection that escalates privileges | Tool/agent call gating: agents only call tools whitelisted in their definition; HITL gates for risky tools |
| A4 | Insider with low role | Self-grants admin via API | Authz middleware always derives from token claims, never trusts request body |
| A5 | Supply-chain on a generated agent | Exported code phones home | Generated code has no telemetry by default; opt-in only |
| A6 | Replay of a stolen JWT | Impersonate a user | Short-lived (15 min) access tokens + refresh-token rotation + per-IP binding flag for high-trust orgs |
| A7 | Stolen runner-internal token | Use it to call studio-api | Service tokens are aud-scoped; studio-api validates `aud=studio-api` |

### 1.3 Security goals (CIA + non-repudiation)

- **Confidentiality** — secrets never returned to the browser; tenant data
  isolated at storage, network, and execution levels.
- **Integrity** — agent definitions are content-hashed; published versions
  are immutable; audit log is append-only.
- **Availability** — DDoS at edge; per-tenant quotas; bulkheads in runners.
- **Non-repudiation** — every state-changing action recorded in audit log
  with subject, action, resource, decision, and reason.

---

## 2. Authentication — OIDC-only (M3)

> **Mandate M3 [CONFIRMED rev 4]:** Authentication is **delegated to an
> external OIDC IdP**. The platform does not store passwords, TOTP
> secrets, or run any local sign-up flow. Every install requires a
> working OIDC issuer (Authelia ships in compose; Helm offers Keycloak
> / Dex; SaaS Phase 8 plugs in WorkOS / Clerk). The `users` table is a
> JIT identity cache.

### 2.1 The single AuthN Protocol

```python
# packages/auth/src/auth/abc.py
from __future__ import annotations
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass

from core_types.ids import UserId, WorkspaceId


@dataclass(frozen=True)
class AuthenticatedSubject:
    """The verified identity behind a request — populated after AuthN.

    Note: there is no `password_hash` or local-credential equivalent.
    Identity comes from OIDC; we keep just enough to drive authz.
    """
    user_id: UserId                    # platform-internal ULID (JIT-mapped from OIDC sub)
    workspace_id: WorkspaceId          # current active workspace
    email: str
    display_name: str
    auth_method: str                   # 'oidc' | 'service' | 'api_key'
    idp_issuer: str                    # OIDC issuer URL (canonical)
    idp_subject: str                   # OIDC `sub` claim
    issued_at: int                     # unix epoch
    expires_at: int                    # access token expiry
    mfa_satisfied: bool                # derived from OIDC `amr` / `acr` claims
    auth_time: int                     # OIDC `auth_time` claim
    raw_claims: Mapping[str, object]   # all OIDC claims for ABAC


class AbstractAuthProvider(ABC):
    """
    Provides AuthN flows on top of an OIDC IdP. Verifies our own
    platform-issued access tokens (which we mint after OIDC succeeds).

    Note: we deliberately do NOT verify OIDC tokens directly inside
    requests. OIDC tokens are validated at the callback exchange; we
    then issue our own short-lived JWT (`aud=studio-api` or `aud=runner`)
    that is verified on subsequent requests. This avoids a JWKS round-
    trip on every request and decouples our access-token TTL from the
    IdP's.

    Thread safety:  ✅
    Async safety:   ✅  All methods are coroutines.
    """

    @abstractmethod
    async def begin_login(self, *, redirect_uri: str, state: str) -> str:
        """Return the OIDC authorization URL to redirect the browser to.

        Includes PKCE challenge, `state`, `nonce`, and the configured
        scopes (`openid email profile groups`).
        """

    @abstractmethod
    async def complete_login(
        self, *, code: str, state: str, code_verifier: str,
    ) -> AuthenticatedSubject:
        """Exchange the OIDC code for tokens; verify ID token; JIT-map to
        a platform user; mint our own access + refresh tokens.

        Side effects:
            - Verifies ID token signature (JWKS-cached).
            - Validates `nonce`, `aud`, `iss`.
            - JIT-creates `users` row if (idp_issuer, idp_subject) is new.
            - Calls `BootstrapManager.try_consume(email)` to attach a
              pending bootstrap token if present (first-owner flow).
            - Inserts a `refresh_tokens` row.

        Raises:
            TokenInvalidError, IdpUnavailable, OidcDiscoveryFailed.
        """

    @abstractmethod
    async def verify_token(self, token: str) -> AuthenticatedSubject:
        """Verify our own platform-issued access token.

        Does NOT call the IdP. Reads the local JWKS for the platform's
        signer and decodes the JWT. Used on every API request.
        """

    @abstractmethod
    async def refresh_token(
        self, refresh_token: str,
    ) -> tuple[str, str, AuthenticatedSubject]:
        """Rotate refresh token and issue a new access token.

        Side effects:
            - Re-checks `users.status` (deny if 'suspended').
            - Re-checks IdP `userinfo` if last check >5 min ago.
            - Marks the old refresh-token row as `rotated_at = now`.
            - Inserts a new refresh-token row in the same family.

        Raises:
            RefreshTokenReuseDetected: this token was already rotated.
            UserSuspended.
        """

    @abstractmethod
    async def logout(self, subject: AuthenticatedSubject) -> str:
        """Revoke server-side state and return the IdP's RP-initiated
        logout URL (the browser is redirected there).

        Per Q59: clears refresh-token family, then redirects to
        `idp_issuer/end_session_endpoint?id_token_hint=<...>&post_logout_redirect_uri=<...>`.
        """

    @abstractmethod
    async def verify_api_key(self, key: str) -> AuthenticatedSubject:
        """Verify a platform-issued API key (sk_live_...). Bypasses OIDC."""

    @abstractmethod
    async def verify_service_token(self, token: str) -> AuthenticatedSubject:
        """Verify a platform-issued service-to-service JWT (aud=internal)."""
```

### 2.2 Backing IdPs (concrete OIDC servers)

The single `OidcAuthProvider` implementation works against any
spec-compliant OIDC issuer. The choice of which IdP runs in front of it
is a **deployment configuration**, not a code-level provider.

| IdP | Profile default | Where it ships | v1? |
|---|---|---|---|
| **Authelia** | local-dev, self-hosted (default) | `infra/compose/local-dev/` + Helm `auth.backend: authelia` | ✅ |
| **Keycloak** | self-hosted (alternate) | Helm `auth.backend: keycloak` | ✅ |
| **Dex** | self-hosted (federation) | Helm `auth.backend: dex` | ✅ |
| **Auth0** | self-hosted (cloud option) | configure issuer URL | ✅ via OIDC |
| **Okta** | self-hosted (cloud option) | configure issuer URL | ✅ via OIDC |
| **Google Workspace** | self-hosted (small org) | configure issuer URL | ✅ via OIDC |
| **WorkOS** | saas | Phase 8 SaaS launch | post-v1 |
| **Clerk** | saas (alternate) | Phase 8 SaaS launch | post-v1 |

> **The provider qualifier `LocalAuth` is removed from
> `providify_extensions.qualifiers`.** Self-hosters who used to mean
> "no SSO, just username/password" now run Authelia in single-factor
> mode — Authelia supports plain user-database auth without external
> federation, so the UX is equivalent.

### 2.3 First-owner bootstrap (Q52)

A fresh install has no users in the IdP yet. Two parallel paths to
unblock onboarding:

#### 2.3.1 Pre-seeded IdP user (default in compose)

`infra/compose/local-dev/authelia/users_database.yml` ships with:

```yaml
users:
  admin@local:
    displayname: "Local Admin"
    password: "$argon2id$..."        # printed at first boot
    email: admin@local
    groups: []                       # roles are platform-managed (Q53)
```

The compose `studio-api` container's first-boot script:
1. Detects empty `public.users` table.
2. Creates a workspace `local-dev` owned by the OIDC user with email
   `admin@local`.
3. Prints the URL + dev password to stdout.

The user clicks the URL, signs in via Authelia (which already knows
`admin@local`), and lands as the workspace owner.

#### 2.3.2 `builder bootstrap-owner` CLI

For Helm installs and any case where pre-seeding isn't feasible:

```bash
$ kubectl exec deploy/studio-api -- builder bootstrap-owner \
    --workspace-name "Acme Corp" \
    --owner-email alice@acme.example.com
```

This:
1. Creates a `workspaces` row and a `bootstrap_tokens` row keyed by
   email.
2. Prints (or emails, if SMTP configured) a one-time link:
   `https://platform.example.com/login?bootstrap=<token>`.
3. The link triggers the OIDC login flow with a `state` parameter that
   includes the bootstrap token.
4. On callback (`auth.complete_login`), `BootstrapManager.try_consume(email)`
   matches the token to the OIDC sub, JIT-creates the `users` row, and
   inserts a `workspace_memberships` row with role `owner`.

The bootstrap token is single-use, expires in 24h, and is audited.

### 2.4 Token shapes

#### 2.4.1 Platform access JWT (post-OIDC)

```json
{
  "iss": "builder",
  "sub": "user_01J9X8K7M6P3Z9NTBVCY8QHGAS",
  "aud": ["studio-api", "runner"],
  "iat": 1714670400,
  "exp": 1714671300,
  "jti": "tk_01J9X8K7...",
  "wsp": "ws_01J7E2H3...",
  "wsp_role": "developer",
  "auth_method": "oidc",
  "idp_issuer": "https://auth.acme.example/",
  "idp_subject": "abc-123-def-456",
  "auth_time": 1714669800,
  "amr": ["pwd", "mfa"],
  "scopes": ["agent:read", "agent:write"]
}
```

#### 2.4.2 Service-to-service JWT (Q55)

```json
{
  "iss": "builder",
  "sub": "service:runner-7d8f3a",
  "aud": ["internal"],
  "iat": 1714670400,
  "exp": 1714670700,
  "scopes": ["registry:read", "credential:bootstrap"]
}
```

Service tokens are platform-minted (no IdP). Used by runner →
studio-api, hitl-gateway → studio-api. The signing key rotates on a
schedule.

#### 2.4.3 API keys (Q56)

```
sk_live_<base62 32 chars>
```

User mints in Studio, copies once. The platform stores `sha256(key)` in
`workspace_api_keys.key_hash`. Verified directly (no JWT). Workspaces
configure rate limits and scope sets per key.

### 2.5 The `users` table is a JIT identity cache

The schema (per `07-data/postgres-schema.sql`) drops `password_hash`
and `totp_secret`. New shape:

```sql
CREATE TABLE users (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    idp_issuer      text NOT NULL,                  -- e.g. 'https://auth.acme.example/'
    idp_subject     text NOT NULL,                  -- OIDC `sub` claim
    email           text NOT NULL UNIQUE,
    email_verified  boolean NOT NULL DEFAULT false, -- from OIDC `email_verified`
    display_name    text,
    avatar_url      text,
    status          text NOT NULL DEFAULT 'active', -- 'active' | 'suspended' | 'removed'
    last_login_at   timestamptz,
    last_idp_check_at timestamptz,                  -- last userinfo call
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (idp_issuer, idp_subject)
);
```

JIT-creation policy:
- First successful OIDC callback for a given `(idp_issuer, idp_subject)`
  creates the row.
- Subsequent logins UPDATE `email`, `display_name`, `last_login_at`.
- Suspending a user sets `status = 'suspended'`; access tokens are
  rejected on next request (NOT deleted — the row preserves audit
  history).

### 2.6 Refresh-token rotation

```sql
CREATE TABLE refresh_tokens (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id),
    family_id       uuid NOT NULL,                  -- groups all rotations of one login
    token_hash      text UNIQUE NOT NULL,           -- sha256
    issued_at       timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL,
    rotated_at      timestamptz,                    -- non-NULL when superseded
    revoked         boolean NOT NULL DEFAULT false,
    user_agent      text,
    ip_address      inet,
    UNIQUE (family_id, token_hash)
);
```

Rules:
- A successful login inserts row `(family_id=new, rotated_at=NULL)`.
- A successful refresh inserts a new row with the same `family_id` and
  marks the old row's `rotated_at`.
- An attempted refresh of an **already rotated** token raises
  `RefreshTokenReuseDetected`, marks the entire family as `revoked`,
  and forces the user to log in again. This is the standard reuse-
  detection pattern for SPA refresh-token rotation.

### 2.7 Suspension propagation (Q57 / Q58)

- **Platform-side:** `users.status = 'suspended'`. Every refresh and
  every fresh login checks this; suspended users are rejected with
  `UserSuspended`. Existing access tokens (15 min TTL) are NOT
  immediately invalidated — the user is locked out at the next refresh.
- **IdP-side:** every refresh also calls OIDC `userinfo`. If the IdP
  returns 401, we set `users.status = 'suspended'` ourselves and emit
  an audit event. This catches IdP-side disablements with at most one
  refresh-cycle delay.

For real-time suspension propagation, SCIM webhooks land in v1.1 (Q58
deferred).

`LocalAuthProvider` is the most important because it must work standalone:

```python
# packages/auth/src/auth/impl/local.py
class LocalAuthProvider(AbstractAuthProvider):
    """
    Default AuthN for local-dev and air-gapped profiles.

    DESIGN: tokens
        ✅ Access JWT (15 min, RS256, kid-rotated): aud=studio, sub=user_id
        ✅ Refresh token (30 d): opaque random + DB row, rotated on use,
           reuse detection invalidates the family
        ❌ No SSO — users must be created in the platform
        Alternative considered: only cookie-based sessions — rejected
        because runner pods need bearer tokens for inter-service calls.

    DESIGN: MFA
        ✅ TOTP enrollment is mandatory for users with workspace.admin role
        ✅ Backup codes (single-use) stored bcrypt-hashed
        ❌ No WebAuthn in v1 (added in v1.1)
    """

    def __init__(
        self,
        users: Inject[UserRepository],
        sessions: Inject[SessionRepository],
        kms: Inject[AbstractKmsSigner],   # signs JWTs
        password_hasher: Inject[PasswordHasher],
        rate_limiter: Inject[AbstractRateLimiter],
    ) -> None: ...
```

### 2.3 Token shapes

The JWT issued for end-user requests:

```json
{
  "iss": "builder",
  "sub": "user_01J9X8K7...",
  "aud": ["studio-api", "runner"],
  "iat": 1714670400,
  "exp": 1714671300,
  "jti": "tk_01J9X8K7M6...",
  "wsp": "ws_01J7E2H3...",
  "wsp_role": "developer",
  "mfa": true,
  "scopes": ["agent:read", "agent:write", "credential:read"],
  "auth_method": "local",
  "auth_provider": "local"
}
```

The token carries:
- `wsp` — the **active** workspace (a user can belong to many; the active
  one is selected at login or via a `POST /api/v1/auth/switch-workspace`).
- `wsp_role` — the user's RBAC role inside this workspace. Used as a fast
  path before consulting Casbin.
- `scopes` — pre-computed permissions baked into the token at issue time.
  Used as a coarse filter; Casbin still has the final say.
- `auth_method` / `auth_provider` — feed ABAC policies (e.g., "deny export
  of credentials unless mfa=true").

### 2.4 Service-to-service tokens

Inter-service calls use short-lived (5 min) JWTs signed by a separate KID
under `aud=runner`, `sub=service:runner-7d8f...`, with `roles=["service"]`.
The studio-api maintains a `service_accounts` table; tokens are minted via
`POST /internal/auth/service-token` and rotated on a schedule.

Workload identity is preferred where the platform supports it
(Kubernetes ServiceAccount tokens projected into pods, then exchanged for
platform tokens via a small `auth-exchange` endpoint).

### 2.5 API keys for external clients

Workspaces can mint **API keys** for external programmatic access:

```
sk_live_<base62 32 chars>     # the user copies this once; we store sha256
```

API keys carry their own scope set and bind to a single workspace.
Revoke = soft-delete row; ` AbstractAuthProvider.verify_token` re-checks
the row on every call (cached 30s in Redis).

---

## 3. The Layered Authorization Model: RBAC + ABAC + ACL

> **The user explicitly asked for ACL + RBAC + ABAC support. These are not
> alternatives — they layer.**

### 3.1 Why all three

| Model | Strength | Weakness |
|---|---|---|
| **RBAC** (role-based) | Easy to reason about, easy to audit, fast | Coarse; the "role explosion" problem when many edge cases arise |
| **ABAC** (attribute-based) | Fine-grained ("only same workspace", "only during business hours") | Hard to debug; policy code can be opaque |
| **ACL** (per-resource direct grants) | Surgical exceptions ("user X gets read on agent Y") | Doesn't scale; gets messy fast |

In real platforms you need all three because each handles a different
shape of permission. We compose them with explicit precedence:

```
  ┌────────────────────────────────────────────────────────────┐
  │ ALLOW = (RBAC permits) AND (ABAC permits)                  │
  │                       OR (ACL grants directly)             │
  │                                                            │
  │ DENY  = (RBAC denies)                                      │
  │        OR (ABAC explicitly denies, e.g. "exports off-hours")│
  │        OR (ACL explicitly denies)                          │
  │                                                            │
  │ Explicit DENY beats any ALLOW.                             │
  └────────────────────────────────────────────────────────────┘
```

`DESIGN: deny-overrides composition`
✅ Surgical revocation always wins (security-positive default)
✅ Mirrors AWS IAM, Cedar, OPA recommendations
❌ Surprise-prone for users — UI must show "what denied this" clearly

### 3.2 Mental model

| Layer | What it answers | Example |
|---|---|---|
| **RBAC** | "Does this user's role allow this action on this resource type?" | `developer` can `agent:write` |
| **ABAC** | "Given current attributes, is this still allowed?" | "Only if `resource.workspace_id == subject.workspace_id`" |
| **ACL** | "Is there a specific grant or revocation on *this* resource?" | "User U has explicit `agent:read` on agent A regardless of role" |

### 3.3 Decision flow

```mermaid
flowchart TD
  REQ[Request] --> SUBJ[Build subject from JWT]
  SUBJ --> RES[Identify resource]
  RES --> ACL{ACL row says<br/>DENY?}
  ACL -- yes --> D[DENY]
  ACL -- no --> ACL2{ACL row says<br/>GRANT?}
  ACL2 -- yes --> A[ALLOW]
  ACL2 -- no --> RBAC{RBAC role<br/>permits?}
  RBAC -- no --> D
  RBAC -- yes --> ABAC{ABAC policies<br/>permit?}
  ABAC -- no --> D
  ABAC -- yes --> A
```

---

## 4. Casbin as the Policy Engine

### 4.1 Why Casbin

The user's "ACL + RBAC + ABAC" requirement is a textbook fit for **Casbin**:
- Single library (`casbin` on PyPI), Python-native, zero infra.
- Declarative model file describes whether the engine acts as RBAC, ABAC,
  ACL, or any combination — Casbin calls this the **PERM meta-model**
  (Policy, Effect, Request, Matchers).
- Storage adapter pluggable: `casbin-sqlalchemy-adapter` writes policy
  rows to the same Postgres we already run.
- Role hierarchy support (built-in `g` grouping rule).
- Watcher support (Redis pub/sub) so multiple service instances reload
  policies in sync after edits.

Alternatives considered:
- **OPA / Rego** — separate process, separate language. Overkill for v1;
  may revisit for cross-service policy sharing in v2.
- **Cedar (AWS)** — Rust-native; good but has weaker Python ecosystem and
  requires either embedding via PyO3 or a sidecar.
- **Oso** — pivoted away from open source; not a stable foundation.

### 4.2 The Casbin model

The model file declares the shape of policy lookups:

```ini
# packages/authz/src/authz/model/casbin.conf
[request_definition]
r = sub, obj, act, ctx

[policy_definition]
p = sub, obj, act, eft, cond
# sub  : role-name | "user:<id>" | "service:<name>"
# obj  : resource pattern (e.g., "agent:*", "agent:01J9X...")
# act  : action verb (e.g., "agent:read")
# eft  : "allow" | "deny"
# cond : optional ABAC condition expression evaluated with `ctx`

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

`★ Insight ─────────────────────────────────────`
The `cond` column is the ABAC plug. We register a custom `evalCondition`
function with Casbin that compiles the condition string (a small
sandboxed expression language — see §9) and evaluates against `r.ctx`,
which is a dict carrying subject + resource + environment attributes.
This single hook lets RBAC and ABAC live in **one** policy table.
`─────────────────────────────────────────────────`

### 4.3 Sample policies

What Casbin actually stores in the `casbin_rule` table:

```
ptype | v0 (sub)        | v1 (obj)              | v2 (act)         | v3 (eft) | v4 (cond)
------|-----------------|-----------------------|------------------|----------|--------------------------------
p     | role:owner      | *                     | *                | allow    |
p     | role:admin      | agent:*               | agent:*          | allow    | same_workspace
p     | role:admin      | credential:*          | credential:read  | allow    | same_workspace
p     | role:admin      | credential:*          | credential:export| deny     |
p     | role:developer  | agent:*               | agent:read       | allow    | same_workspace
p     | role:developer  | agent:*               | agent:write      | allow    | same_workspace
p     | role:developer  | credential:*          | credential:read  | allow    | same_workspace
p     | role:viewer     | agent:*               | agent:read       | allow    | same_workspace
p     | role:operator   | deployment:*          | deployment:run   | allow    | same_workspace
p     | role:auditor    | audit:*               | audit:read       | allow    | same_workspace
g     | user:01J9X8...  | role:owner            |                  |          |
g     | user:01J9Y7...  | role:developer        |                  |          |
g2    | role:owner      | role:admin            |                  |          |
g2    | role:admin      | role:developer        |                  |          |
g2    | role:developer  | role:viewer           |                  |          |
```

The `g2` rows describe the role **hierarchy**: an owner inherits all admin
privileges, admin inherits developer, etc. This avoids re-listing every
permission per role.

### 4.4 The PostgreSQL schema for Casbin

```sql
-- 07-data/postgres-schema.sql (excerpt; extends the existing schema)

CREATE TABLE casbin_rule (
    id    BIGSERIAL PRIMARY KEY,
    ptype VARCHAR(8) NOT NULL,             -- 'p' | 'g' | 'g2'
    v0    VARCHAR(255) NOT NULL DEFAULT '',
    v1    VARCHAR(255) NOT NULL DEFAULT '',
    v2    VARCHAR(255) NOT NULL DEFAULT '',
    v3    VARCHAR(255) NOT NULL DEFAULT '',
    v4    VARCHAR(255) NOT NULL DEFAULT '',
    v5    VARCHAR(512) NOT NULL DEFAULT '',  -- ABAC condition (longer)
    workspace_id UUID,                      -- ← non-standard: scopes the rule
    created_by UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX casbin_rule_idx_lookup ON casbin_rule (ptype, v0, v1, v2);
CREATE INDEX casbin_rule_idx_workspace ON casbin_rule (workspace_id);
```

> **Workspace-scoping the rules** is *not* part of Casbin out of the box.
> We extend the SQLAlchemy adapter so every `Enforcer` is loaded with a
> `workspace_id` filter — see §11.3.

### 4.5 Watcher (multi-instance sync)

The studio-api may run as multiple replicas. When an admin edits a policy,
all replicas need to invalidate their in-memory enforcer cache. We use
Casbin's watcher interface backed by NATS:

```python
# packages/authz/src/authz/casbin/nats_watcher.py
class NatsCasbinWatcher:
    """Bridges Casbin's update notifications onto NATS."""
    def __init__(self, nc: NATS, subject: str = "authz.policy.changed") -> None: ...
    async def update(self) -> None:
        await self._nc.publish(self._subject, b"")
    async def set_update_callback(self, fn: Callable[[], None]) -> None: ...
```

---

## 5. The Authorization Protocol and Runtime Flow

### 5.1 The Protocol the rest of the platform sees

```python
# packages/authz/src/authz/abc.py
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AuthzSubject:
    user_id: str
    workspace_id: str
    roles: tuple[str, ...]            # current workspace roles
    auth_method: str                  # ABAC: 'local' / 'oidc' / 'workos'
    mfa_satisfied: bool
    region: str                       # 'us' / 'eu'
    extra_claims: dict[str, Any]


@dataclass(frozen=True)
class AuthzResource:
    type: str                         # 'agent' | 'credential' | 'workspace' | 'mcp_server' | ...
    id: str | None                    # specific resource id, or None for type-level
    workspace_id: str | None
    owner_id: str | None
    tags: tuple[str, ...] = ()
    attributes: dict[str, Any] | None = None


@dataclass(frozen=True)
class AuthzDecision:
    allowed: bool
    reason: str                       # short human-readable explanation
    matched_rule_ids: tuple[int, ...] # casbin_rule ids that contributed
    elapsed_ms: float


class AbstractAuthorizer(ABC):
    """
    Single entry point for every authz check in the platform.

    DESIGN: one Protocol covers RBAC + ABAC + ACL
        ✅ Service code never branches on which model produced the answer
        ✅ Swap engine (Casbin → OPA → Cedar) without touching callers
        ❌ The reason string can be long when many rules match
    """

    @abstractmethod
    async def check(self, subject: AuthzSubject, resource: AuthzResource,
                    action: str, *, environment: dict[str, Any] | None = None
                    ) -> AuthzDecision: ...

    @abstractmethod
    async def filter(self, subject: AuthzSubject, resource_type: str,
                     action: str, ids: list[str]) -> list[str]:
        """Return the subset of `ids` the subject is allowed to perform `action` on. Used for list endpoints."""

    @abstractmethod
    async def explain(self, subject: AuthzSubject, resource: AuthzResource,
                      action: str) -> ExplainTrace:
        """Detailed trace: which RBAC role gave it, which ABAC matched, which ACL grant/revoke triggered. Used by the UI's 'Why?' button."""
```

### 5.2 The Casbin-backed implementation

```python
# packages/authz/src/authz/impl/casbin_authorizer.py
class CasbinAuthorizer(AbstractAuthorizer):

    def __init__(self,
                 enforcer: Inject[AsyncEnforcer],
                 acl: Inject[AbstractAclStore],
                 abac: Inject[AbacEvaluator],
                 audit: Inject[AbstractAuditSink]) -> None:
        self._enf = enforcer
        self._acl = acl
        self._abac = abac
        self._audit = audit

    async def check(self, subject, resource, action, *, environment=None):
        start = time.perf_counter()

        # 1. ACL — explicit per-resource grants/denies (highest precedence)
        if resource.id is not None:
            acl_decision = await self._acl.lookup(
                subject_id=subject.user_id,
                resource_type=resource.type,
                resource_id=resource.id,
                action=action,
            )
            if acl_decision is not None:
                # Audit and return
                await self._emit_audit(subject, resource, action, acl_decision, "acl")
                return AuthzDecision(
                    allowed=acl_decision.effect == "allow",
                    reason=f"ACL rule {acl_decision.id}: {acl_decision.effect}",
                    matched_rule_ids=(acl_decision.id,),
                    elapsed_ms=(time.perf_counter() - start) * 1000,
                )

        # 2. RBAC + ABAC via Casbin
        ctx = self._build_ctx(subject, resource, environment)
        allowed = await self._enf.enforce(
            subject.user_id,            # r.sub  — Casbin walks `g` to roles
            f"{resource.type}:{resource.id or '*'}",  # r.obj
            action,                                   # r.act
            ctx,                                      # r.ctx — for ABAC
        )
        matched = await self._enf.get_matched_policy_ids()  # custom adapter feature

        decision = AuthzDecision(
            allowed=allowed,
            reason="rbac+abac" if allowed else "rbac/abac denied",
            matched_rule_ids=tuple(matched),
            elapsed_ms=(time.perf_counter() - start) * 1000,
        )
        await self._emit_audit(subject, resource, action, decision, "rbac+abac")
        return decision
```

### 5.3 Caching

`AsyncEnforcer` is a `@Singleton` per workspace, lazily created and held in
an LRU (size 1024). Each enforcer's policies are pre-loaded from
`casbin_rule WHERE workspace_id = ?` plus all global rules
(`workspace_id IS NULL`). Cache invalidation is driven by the NATS watcher.

ACL rows are looked up via a small SQL query per check; we add a
**Bloom filter** in Redis per workspace (key = sha256(`{wsp}:{user}:{type}`))
so the common "no ACL rules for this user/type" case is one Redis hit.

---

## 6. Domain Model

```sql
-- 07-data/postgres-schema.sql (auth/authz tables)

CREATE TABLE workspaces (
  id          UUID PRIMARY KEY,
  name        TEXT NOT NULL,
  slug        TEXT NOT NULL UNIQUE,
  region      TEXT NOT NULL DEFAULT 'us',
  plan        TEXT NOT NULL DEFAULT 'free',
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id              UUID PRIMARY KEY,
  email           TEXT NOT NULL UNIQUE,
  display_name    TEXT,
  password_hash   TEXT,                       -- NULL for non-local providers
  totp_secret     TEXT,                       -- bcrypt-encrypted
  status          TEXT NOT NULL DEFAULT 'active',  -- active | locked | invited
  external_id     TEXT,                       -- WorkOS / OIDC sub
  external_provider TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE workspace_memberships (
  workspace_id  UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role          TEXT NOT NULL,                -- 'owner' | 'admin' | 'developer' | 'viewer' | 'operator' | 'auditor' | custom
  invited_by    UUID REFERENCES users(id),
  invited_at    TIMESTAMPTZ,
  joined_at     TIMESTAMPTZ,
  PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE roles (
  id            UUID PRIMARY KEY,
  workspace_id  UUID REFERENCES workspaces(id),  -- NULL = global / built-in
  name          TEXT NOT NULL,                   -- 'owner' | custom name
  description   TEXT,
  is_builtin    BOOLEAN NOT NULL DEFAULT false,
  created_by    UUID,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, name)
);

CREATE TABLE role_permissions (
  role_id       UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  resource_type TEXT NOT NULL,
  resource_pattern TEXT NOT NULL,              -- 'agent:*' or 'agent:01J9...'
  action        TEXT NOT NULL,
  effect        TEXT NOT NULL,                  -- 'allow' | 'deny'
  abac_condition TEXT,                          -- evaluated against ctx
  PRIMARY KEY (role_id, resource_pattern, action, effect)
);
-- These rows are mirrored into `casbin_rule` by a trigger.

CREATE TABLE acl_grants (
  id            BIGSERIAL PRIMARY KEY,
  workspace_id  UUID NOT NULL REFERENCES workspaces(id),
  subject_kind  TEXT NOT NULL,                  -- 'user' | 'service' | 'role' | 'group'
  subject_id    TEXT NOT NULL,                  -- user uuid, service name, role id, group id
  resource_type TEXT NOT NULL,
  resource_id   TEXT NOT NULL,                  -- exact resource id
  action        TEXT NOT NULL,                  -- '*' allowed
  effect        TEXT NOT NULL,                  -- 'allow' | 'deny'
  reason        TEXT,
  expires_at    TIMESTAMPTZ,                    -- optional TTL
  created_by    UUID NOT NULL REFERENCES users(id),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX acl_grants_lookup ON acl_grants (workspace_id, subject_id, resource_type, resource_id, action);
CREATE INDEX acl_grants_resource ON acl_grants (resource_type, resource_id);

CREATE TABLE abac_policies (
  id            UUID PRIMARY KEY,
  workspace_id  UUID REFERENCES workspaces(id),  -- NULL = global
  name          TEXT NOT NULL,
  description   TEXT,
  resource_type TEXT NOT NULL,                  -- 'agent', 'credential', '*'
  action_pattern TEXT NOT NULL,                 -- '*' / 'credential:export'
  effect        TEXT NOT NULL,                   -- 'allow' | 'deny'
  condition     TEXT NOT NULL,                   -- expression text
  enabled       BOOLEAN NOT NULL DEFAULT true,
  created_by    UUID NOT NULL REFERENCES users(id),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE groups (
  id            UUID PRIMARY KEY,
  workspace_id  UUID NOT NULL REFERENCES workspaces(id),
  name          TEXT NOT NULL,
  description   TEXT,
  UNIQUE (workspace_id, name)
);

CREATE TABLE group_members (
  group_id      UUID NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
  user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  PRIMARY KEY (group_id, user_id)
);

CREATE TABLE audit_log (
  id            UUID PRIMARY KEY,
  workspace_id  UUID,
  subject_id    TEXT NOT NULL,
  subject_kind  TEXT NOT NULL,
  action        TEXT NOT NULL,
  resource_type TEXT,
  resource_id   TEXT,
  decision      TEXT NOT NULL,                  -- 'allow' | 'deny' | 'error'
  reason        TEXT,
  matched_rule_ids INTEGER[],
  ip_address    INET,
  user_agent    TEXT,
  request_id    TEXT,
  metadata      JSONB,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_log_workspace_time ON audit_log (workspace_id, created_at DESC);
CREATE INDEX audit_log_subject ON audit_log (subject_id, created_at DESC);
```

---

## 7. Resource Taxonomy and Action Verbs

The platform's resources and verbs are enumerated centrally. The UI's
permission-builder reads this catalog so users discover all available
verbs.

```python
# packages/authz/src/authz/catalog.py
from enum import StrEnum

class ResourceType(StrEnum):
    WORKSPACE = "workspace"
    USER = "user"
    ROLE = "role"
    AGENT = "agent"
    AGENT_VERSION = "agent_version"
    DEPLOYMENT = "deployment"
    CREDENTIAL = "credential"
    MCP_SERVER = "mcp_server"
    TOOL = "tool"
    GUARDRAIL = "guardrail"
    MEMORY_STORE = "memory_store"
    DATASET = "dataset"
    AUDIT_LOG = "audit"
    BILLING = "billing"
    POLICY = "policy"          # the ABAC policies themselves
    ACL = "acl"


# action verbs are namespaced by resource type
class AgentAction(StrEnum):
    READ = "agent:read"
    WRITE = "agent:write"
    DELETE = "agent:delete"
    PUBLISH = "agent:publish"
    DEPLOY = "agent:deploy"
    EXPORT_CODE = "agent:export_code"
    EXPORT_BUNDLE = "agent:export_bundle"        # includes credentials
    INVOKE = "agent:invoke"
    INVOKE_DEBUG = "agent:invoke_debug"          # full stack traces

class CredentialAction(StrEnum):
    READ_METADATA = "credential:read_metadata"
    BIND_TO_AGENT = "credential:bind"
    EXPORT = "credential:export"                 # download encrypted bundle
    BOOTSTRAP = "credential:bootstrap"           # runner-only
    CREATE = "credential:create"
    DELETE = "credential:delete"
    ROTATE = "credential:rotate"

class WorkspaceAction(StrEnum):
    READ = "workspace:read"
    SETTINGS = "workspace:settings"
    INVITE_MEMBER = "workspace:invite_member"
    REMOVE_MEMBER = "workspace:remove_member"
    BILLING = "workspace:billing"

class RoleAction(StrEnum):
    READ = "role:read"
    CREATE = "role:create"
    UPDATE = "role:update"
    DELETE = "role:delete"
    ASSIGN = "role:assign"

class PolicyAction(StrEnum):
    READ = "policy:read"
    CREATE = "policy:create"
    UPDATE = "policy:update"
    DELETE = "policy:delete"
    SIMULATE = "policy:simulate"

class AclAction(StrEnum):
    READ = "acl:read"
    CREATE = "acl:create"
    DELETE = "acl:delete"

class AuditAction(StrEnum):
    READ = "audit:read"
    EXPORT = "audit:export"

# ... (similar enums for MCP_SERVER, TOOL, MEMORY_STORE, DATASET)
```

---

## 8. The Default Role + Permission Matrix

Every workspace seeds with these built-in roles. They cannot be deleted but
can be customized only by adding *additional* permissions, never removing.

| Role | Inherits | Description |
|---|---|---|
| `owner` | — | Workspace creator; can do everything including billing and member removal |
| `admin` | `developer`, `operator`, `auditor` | Manage agents, policies, members; cannot do billing |
| `developer` | `viewer` | Build, edit, deploy agents; read credentials metadata; can't export them |
| `viewer` | — | Read-only access to agents, deployments, status |
| `operator` | `viewer` | Run/stop deployments, view live telemetry; cannot edit definitions |
| `auditor` | `viewer` | Read-only access to audit log + dataset metadata |
| `service` | — | Internal service accounts; specific scopes per service |

### Detailed permission grid (per resource × action × role)

| Resource | Action | viewer | developer | operator | auditor | admin | owner |
|---|---|---|---|---|---|---|---|
| workspace | read | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| workspace | settings | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| workspace | invite_member | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| workspace | remove_member | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| workspace | billing | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| agent | read | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| agent | write | ❌ | ✅ | ❌ | ❌ | ✅ | ✅ |
| agent | delete | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| agent | publish | ❌ | ✅ | ❌ | ❌ | ✅ | ✅ |
| agent | deploy | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ |
| agent | export_code | ❌ | ✅ | ❌ | ❌ | ✅ | ✅ |
| agent | export_bundle | ❌ | ❌ | ❌ | ❌ | ❌ (default) | ✅ |
| agent | invoke | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ |
| agent | invoke_debug | ❌ | ✅ | ❌ | ❌ | ✅ | ✅ |
| credential | read_metadata | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ |
| credential | bind | ❌ | ✅ | ❌ | ❌ | ✅ | ✅ |
| credential | export | ❌ | ❌ | ❌ | ❌ | ❌ (default) | ✅ |
| credential | bootstrap | service-only | service-only | service-only | service-only | service-only | service-only |
| credential | create | ❌ | ✅ | ❌ | ❌ | ✅ | ✅ |
| credential | delete | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| credential | rotate | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| mcp_server | read | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| mcp_server | manage | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| role | read | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| role | create/update/delete | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| role | assign | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| policy | read | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ |
| policy | create/update/delete | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| policy | simulate | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ |
| acl | read | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ |
| acl | create | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| acl | delete | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| audit | read | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ |
| audit | export | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

> Note that `agent:export_bundle` and `credential:export` are denied **even
> for admin** by default. This forces a workspace owner to either explicitly
> grant the right (via ACL or a custom role) or to perform the export
> themselves. This is the user's "credential exfiltration" risk being
> defended.

---

## 9. ABAC Policy Library

ABAC conditions are evaluated by a small expression interpreter — a sandboxed
subset of Python (using `simpleeval` plus a custom evaluator). The available
attributes:

```python
# packages/authz/src/authz/abac/context.py
@dataclass(frozen=True)
class AbacContext:
    # Subject attributes
    subject_id: str
    subject_email: str
    subject_workspace: str
    subject_roles: tuple[str, ...]
    subject_auth_method: str           # 'local' | 'oidc' | 'workos' | 'api_key'
    subject_mfa: bool
    subject_region: str                # 'us' | 'eu'
    subject_groups: tuple[str, ...]
    subject_attributes: dict[str, Any] # custom claims from IdP

    # Resource attributes
    resource_id: str | None
    resource_workspace: str | None
    resource_owner: str | None
    resource_tags: tuple[str, ...]
    resource_attributes: dict[str, Any]

    # Environment
    now: datetime
    request_ip: str
    request_method: str                # 'POST' | 'GET' | ...
    api_version: str
```

### 9.1 Built-in ABAC predicates

The expression language is intentionally tiny. These predicates are
pre-registered:

| Predicate | Description |
|---|---|
| `same_workspace` | `subject.workspace == resource.workspace` |
| `is_owner` | `subject.id == resource.owner` |
| `mfa` | `subject.mfa == True` |
| `during_business_hours(tz='UTC')` | 09:00–18:00 weekdays |
| `region_matches` | `subject.region == resource.attributes.get('region')` |
| `tagged(tag)` | `tag in resource.tags` |
| `in_group(name)` | `name in subject.groups` |
| `auth_method_in(*methods)` | `subject.auth_method in methods` |
| `not_expired(field='valid_until')` | `now < resource.attributes[field]` |

### 9.2 Sample policies

```python
# packages/authz/src/authz/abac/builtin.py
BUILTIN_POLICIES = [
    AbacPolicy(
        name="enforce-workspace-isolation",
        resource_type="*",
        action_pattern="*",
        effect="deny",
        condition="not same_workspace",
        description="Block any cross-workspace access at the policy layer.",
    ),
    AbacPolicy(
        name="export-requires-mfa",
        resource_type="credential",
        action_pattern="credential:export",
        effect="deny",
        condition="not mfa",
        description="Credential export requires MFA at the time of the request.",
    ),
    AbacPolicy(
        name="export-business-hours",
        resource_type="credential",
        action_pattern="credential:export",
        effect="deny",
        condition="not during_business_hours()",
        description="Credential export is only permitted during business hours.",
    ),
    AbacPolicy(
        name="eu-data-residency",
        resource_type="*",
        action_pattern="*",
        effect="deny",
        condition="resource_attributes.get('region') == 'eu' and subject_region != 'eu'",
        description="EU-tagged resources may only be accessed from the EU region.",
    ),
    AbacPolicy(
        name="prod-deploy-requires-mfa",
        resource_type="agent",
        action_pattern="agent:deploy",
        effect="deny",
        condition="tagged('prod') and not mfa",
        description="Production deployments require MFA.",
    ),
]
```

These ship enabled by default and live in `abac_policies` with
`workspace_id IS NULL`.

---

## 10. ACL Grants — Direct Overrides

ACL is the surgical-tools layer. Common use cases:

| Use case | ACL row |
|---|---|
| External auditor: read-only on agent A | `subject=user:auditor1`, `resource=agent:A`, `action=agent:read`, `effect=allow` |
| Block a specific contractor from a sensitive credential | `subject=user:contractor1`, `resource=credential:openai-prod`, `action=*`, `effect=deny` |
| Time-boxed access for an incident responder | as above with `expires_at = now + 4 hours` |
| Service can write to one specific dataset | `subject=service:exporter`, `resource=dataset:training-q2`, `action=dataset:write`, `effect=allow` |

ACL evaluates **before** RBAC/ABAC. A `deny` ACL is a hard stop; an `allow`
ACL skips ABAC checks (so emergency grants don't get blocked by, say, the
business-hours policy).

`★ Insight ─────────────────────────────────────`
The "ACL allow skips ABAC" rule is a deliberate tradeoff. Some teams prefer
ABAC to always run. We chose skip because the typical ACL use case is
**emergency access during an incident at 3am** — exactly when the
"business hours" ABAC rule would block. The trail is fully audited
(reason field is mandatory) so misuse is detectable.
`─────────────────────────────────────────────────`

The ACL store:

```python
# packages/authz/src/authz/impl/sql_acl_store.py
class SqlAclStore(AbstractAclStore):
    @AroundInvoke   # AuditInterceptor wraps this
    async def grant(self, *, workspace_id, subject_kind, subject_id,
                    resource_type, resource_id, action, effect, reason,
                    expires_at=None, created_by) -> AclGrant: ...

    async def revoke(self, grant_id: int) -> None: ...

    async def lookup(self, *, subject_id, resource_type, resource_id, action
                     ) -> AclGrant | None:
        """Highest-precedence match wins; explicit deny wins ties."""

    async def list_for_subject(self, subject_id: str
                               ) -> AsyncIterator[AclGrant]: ...

    async def list_for_resource(self, resource_type: str, resource_id: str
                                ) -> AsyncIterator[AclGrant]: ...
```

---

## 11. Authorization at the API Layer

### 11.1 The decorator pattern

Every FastAPI endpoint declares its required permission via a small
decorator that resolves into an authz check:

```python
# packages/authz/src/authz/fastapi/require.py
from collections.abc import Callable
from functools import wraps

from fastapi import Depends, HTTPException, Request
from authz.abc import AbstractAuthorizer, AuthzResource
from authz.deps import current_subject, get_authorizer


def require(action: str, *, resource_type: str,
            resource_id_from: str | None = None) -> Callable:
    """
    Decorator for FastAPI handlers that enforces authz.

    Args:
        action:           e.g. 'agent:write'
        resource_type:    'agent'
        resource_id_from: name of the path parameter to extract the resource id

    Edge cases:
        - resource_id_from=None means a type-level check (e.g., 'create').
        - The handler must include `subject: AuthzSubject = Depends(current_subject)`
          and `request: Request` parameters so we can fetch the resource.
    """
    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            request: Request = kwargs["request"]
            subject = kwargs["subject"]
            authorizer: AbstractAuthorizer = kwargs.get("authorizer") \
                or request.app.state.container.get(AbstractAuthorizer)

            resource_id = (kwargs.get(resource_id_from)
                           if resource_id_from else None)
            resource = await _build_resource(resource_type, resource_id)

            decision = await authorizer.check(subject, resource, action,
                                              environment={"ip": request.client.host})
            if not decision.allowed:
                raise HTTPException(
                    status_code=403,
                    detail={"error": "forbidden", "reason": decision.reason},
                )
            return await fn(*args, **kwargs)
        return wrapper
    return decorator
```

### 11.2 Endpoint usage

```python
# services/studio-api/src/studio_api/routes/agents.py
from authz.fastapi.require import require

router = APIRouter(prefix="/api/v1/agents")

@router.get("/{agent_id}")
@require("agent:read", resource_type="agent", resource_id_from="agent_id")
async def get_agent(
    agent_id: str,
    request: Request,
    subject: AuthzSubject = Depends(current_subject),
    service: AgentService = Depends(get_agent_service),
):
    return await service.get(agent_id)


@router.post("/{agent_id}:export")
@require("agent:export_code", resource_type="agent", resource_id_from="agent_id")
async def export_agent_code(
    agent_id: str, request: Request,
    subject: AuthzSubject = Depends(current_subject),
    service: AgentService = Depends(get_agent_service),
):
    return await service.export_code(agent_id)
```

### 11.3 List endpoints — the "filter, don't fail" pattern

GET `/agents` returns the agents the user can read. The handler calls
`authorizer.filter()` to scope the query result rather than rejecting the
whole list.

```python
@router.get("")
@require("agent:read", resource_type="agent")    # type-level check
async def list_agents(
    request: Request, subject: AuthzSubject = Depends(current_subject),
    service: AgentService = Depends(get_agent_service),
    authorizer: AbstractAuthorizer = Depends(get_authorizer),
):
    candidate_ids = await service.list_ids(workspace_id=subject.workspace_id)
    visible_ids = await authorizer.filter(subject, "agent", "agent:read", candidate_ids)
    return await service.fetch_many(visible_ids)
```

### 11.4 Workspace scoping at the SQL layer (defense-in-depth)

Even though authz is enforced at the API, every Postgres query also filters
by `workspace_id`. We use SQLAlchemy event hooks plus PostgreSQL **Row-Level
Security**:

```sql
-- 07-data/postgres-schema.sql (excerpt)

ALTER TABLE agent_definitions ENABLE ROW LEVEL SECURITY;

CREATE POLICY workspace_isolation_select ON agent_definitions
  FOR SELECT
  USING (workspace_id = current_setting('app.current_workspace_id')::uuid);

CREATE POLICY workspace_isolation_modify ON agent_definitions
  FOR ALL
  USING (workspace_id = current_setting('app.current_workspace_id')::uuid)
  WITH CHECK (workspace_id = current_setting('app.current_workspace_id')::uuid);
```

A SQLAlchemy listener sets `app.current_workspace_id` from the request's
`TenantContext` at the start of every transaction. This is the **belt-and-
suspenders** approach: a bug in authz code can't accidentally leak across
tenants because the database itself refuses the query.

---

## 12. Authorization at the Agent-Runtime Layer

A running agent is a different authz context — it's a *bot* acting on
behalf of a user. Several authz questions arise inside the runner:

| Question | Where checked |
|---|---|
| Can this user invoke this agent at all? | Edge: `agent:invoke` |
| Can this agent call tool X? | Tool registry at compile time + runtime |
| Can this agent reach this MCP server? | MCP transport per-call |
| Can this agent read credential C? | Credential bootstrap endpoint |
| Can this agent call sub-agent S? | A2A composition layer |
| Should a HITL gate fire here? | Node config + HITL gateway |

### 12.1 The agent-as-subject

When an agent makes an outbound call (HTTP, MCP, sub-agent), the **subject**
of that call is the **agent identity**, not the original user. Each
deployed agent gets its own service identity:

```
service:agent:{agent_version_id}@{workspace_id}
```

Permissions for that subject are seeded from the agent definition's
declared capabilities. If the agent definition references
`tool:get_invoice`, the deploy step creates an ACL row:

```
ALL OW   service:agent:01J9...   tool:get_invoice   tool:invoke
```

### 12.2 Mediated calls

The runner never lets agent-generated content drive an authz decision.
All outbound calls go through a `MediatedCallExecutor` that:

1. Resolves the target tool/MCP/subagent from the **definition** (not from
   the LLM output).
2. Builds a fresh `AuthzSubject` with the agent's service identity.
3. Calls `authorizer.check()`.
4. On allow, executes the call.
5. On deny, returns a deterministic error to the agent loop ("not permitted").

### 12.3 Per-tool deny-list at runtime

A tool's allowed set is the **intersection** of:
- Tools listed in the agent definition
- Tools the current MCP servers expose
- Tools not blocked by an active ACL deny on this agent

A workspace admin can ACL-deny a tool for an agent without re-publishing.

---

## 13. Multi-Tenancy Isolation Strategy

Three layers, in order from outermost to innermost:

### 13.1 Network layer

- **SaaS profile**: each workspace gets a unique subdomain
  (`ws-{slug}.builder.example.com`). All cross-workspace fetch is blocked
  by an ingress rule.
- **Self-hosted profile**: single subdomain; isolation is purely logical.
- **Egress**: agents in one workspace cannot call another workspace's
  internal endpoints. Egress allow-lists per workspace plan.

### 13.2 Data layer — **Schema-per-tenant + RLS as defense-in-depth (Q21-bis)**

> **Q21-bis [DECIDED]:** Postgres tenant isolation uses **schema-per-tenant**
> as the primary mechanism, with **RLS still enabled inside each schema**
> as a defense-in-depth layer. This is stronger than RLS-only and a
> sweet spot for self-hosted's typical low-hundreds-of-tenants per cluster
> cardinality.

**Schema layout:**

```
postgres database `builder`
├── schema `public`              ← shared / control-plane tables
│   ├── workspaces
│   ├── users
│   ├── workspace_memberships
│   ├── billing_plans
│   ├── service_accounts
│   ├── casbin_rule              (Casbin enforcer is per-workspace but rules
│   │                             also include workspace_id; enforcer reloads
│   │                             scoped to a workspace)
│   ├── audit_log_index          (lightweight pointer rows for cross-workspace
│   │                             admin queries; full audit detail is per-tenant)
│   └── …
├── schema `ws_01j8k2m...`       ← workspace 1 (one schema per workspace)
│   ├── agent_definitions
│   ├── agent_versions
│   ├── agent_deployments
│   ├── credentials_metadata
│   ├── mcp_servers
│   ├── budget_policies
│   ├── budget_usage
│   ├── memory_episodic
│   ├── hitl_requests
│   ├── audit_log
│   └── …
├── schema `ws_01j9p4r...`       ← workspace 2
│   └── …
```

**The persistence layer:** every connection acquired from the pool sets
its `search_path` to the active workspace's schema:

```python
# packages/persistence/src/persistence/schema_router.py
@RequestScoped
class TenantSchemaRouter:
    """
    Sets search_path per request based on the active TenantContext.

    DESIGN: SET search_path in a transaction-local way
        ✅ Connection pool returns clean connections (no leakage)
        ✅ RLS still enforces workspace_id inside the schema
        ❌ Every transaction starts with a roundtrip to set search_path
           (mitigated by pgbouncer transaction mode + prepared SET)
    """

    def __init__(self, tenant: Live[TenantContext]) -> None:
        self._tenant = tenant

    async def on_session_begin(self, session: AsyncSession) -> None:
        ctx = await self._tenant.aget()
        schema = f"ws_{ctx.workspace_id_safe()}"
        # Use safe identifier (ULID-based; no SQL injection vector)
        await session.execute(
            text(f"SET LOCAL search_path = {schema}, public")
        )
        # Defense-in-depth: also pin the workspace_id for any RLS policies
        await session.execute(
            text("SET LOCAL app.current_workspace_id = :ws"),
            {"ws": ctx.workspace_id},
        )
```

A SQLAlchemy event hook attaches `on_session_begin` to every session
returned from the engine.

**Tenant onboarding:** when a new workspace is created the platform runs:

```sql
-- packages/persistence/migrations/templates/tenant_schema.sql.j2
CREATE SCHEMA IF NOT EXISTS ws_{{ workspace_id_safe }};

-- Run all tenant-scoped migrations into this schema.
-- (The migration runner walks `versions/tenant/*.py` and runs each one
--  with `op.execute("SET LOCAL search_path = ws_{...}, public")` first.)
```

**Tenant offboarding (workspace deletion / GDPR purge):** drop the
schema:

```sql
DROP SCHEMA ws_<id> CASCADE;
```

This is **atomic** and removes every tenant byte. Audit-log archive
parquet files in the object store get a separate purge job.

**RLS within tenant schemas:** even though the schema isolation is
strong, every tenant table still carries `workspace_id` and an RLS
policy. This is paranoia: a future bug that fails to set `search_path`
would still be caught by RLS.

**Object store keys** are prefixed `workspaces/{ws}/...` and a presigned-
URL validator enforces the prefix matches the requester's workspace.

**Vector store** uses per-workspace tables in the tenant schema
(`ws_<id>.memory_vectors`) — pgvector indexes are local to the schema,
which keeps lookups fast and prevents accidental cross-tenant queries.

**Migration model:**
- `migrations/versions/shared/` — applied once to `public`.
- `migrations/versions/tenant/` — applied to each `ws_*` schema (a
  worker iterates `pg_catalog.pg_namespace WHERE nspname LIKE 'ws\_%'`).

### 13.2.1 Why not Database-per-tenant?

- Connection pooling becomes much harder (one pool per DB; cluster
  catalog limits).
- Cross-tenant admin views require federated queries.
- Self-hosted's typical < 1000 tenants/cluster doesn't justify the ops
  overhead.

If a customer needs strict DB isolation later, the **Protocol** stays
the same — only `TenantSchemaRouter` is swapped for a `TenantDbRouter`
that picks a connection pool per workspace. No service code changes.

### 13.2.2 Why not RLS-only?

- A bug in application code that fails to set the workspace context
  bypasses the only line of defense.
- Audit logs and casbin_rule are easier to keep "shared but partitioned"
  than to RLS into every tenant query.
- Self-hosted operators want stronger guarantees than logical
  isolation.

### 13.3 Compute layer

- **Multi-tenant runner pods (default)**: one pod runs many agents with
  per-`agent_version_id` bulkheads (asyncio semaphores). LRU cache evicts
  cold agents.
- **Dedicated runner pools (premium)**: a workspace can request a
  dedicated runner k8s namespace with its own resource quotas and node
  pool. The registry routes traffic accordingly.
- **Memory namespace per workspace**: each long-term memory store is
  keyed by `workspace_id`; the runtime asserts the active tenant
  matches before any memory call.

### 13.4 Tenant context propagation

```python
# packages/auth/src/auth/middleware.py
@app.middleware("http")
async def tenant_middleware(request: Request, call_next):
    container: DIContainer = request.app.state.container
    auth = container.get(AbstractAuthProvider)
    subject = await auth.verify_token(request.headers["authorization"][7:])
    ctx = TenantContext(
        workspace_id=subject.workspace_id,
        user_id=subject.user_id,
        region=subject.region,
        plan=load_plan(subject.workspace_id),
        rbac_roles=subject.roles,
    )
    async with container.arequest():
        container.set_scoped(TenantContext, ctx)
        # Set Postgres setting for RLS
        async with container.aget(AsyncSession) as session:
            await session.execute(
                text("SET LOCAL app.current_workspace_id = :ws"),
                {"ws": ctx.workspace_id},
            )
        return await call_next(request)
```

---

## 14. Audit Trail

Every authz check is audited. The `AuditInterceptor` from
`03-providify-di-conventions.md` wraps state-changing service methods, and
the authorizer itself emits an audit event for every check (allow + deny).

### 14.1 What gets audited

| Category | Examples |
|---|---|
| AuthN events | login success, login failure, MFA prompt, token refresh, logout |
| Permission checks | every `authorizer.check()` — high volume; sampled at 100% for deny, 5% for allow in v1 |
| Policy changes | role create/update/delete, ABAC policy edit, ACL grant/revoke |
| Sensitive actions | credential export, agent bundle export, member removal, billing changes |
| Agent runtime | agent deployed, agent invoked (per-session, not per-call), HITL approved/rejected |

### 14.2 Event shape

```python
# packages/audit/src/audit/event.py
@dataclass(frozen=True)
class AuditEvent:
    id: str                      # ULID
    workspace_id: str | None
    timestamp: datetime
    subject: dict                # {kind, id, email, ip}
    action: str                  # 'agent:write' | 'authz:check' | ...
    resource: dict | None        # {type, id, name}
    decision: str                # 'allow' | 'deny' | 'success' | 'failure'
    reason: str | None
    matched_rule_ids: list[int]
    metadata: dict
```

### 14.3 Sinks

- **Hot**: Postgres `audit_log` table, 90-day retention, indexed.
- **Cold**: rotated daily as Parquet to the object store
  (`audit/{workspace_id}/{yyyy}/{mm}/`); kept 7 years for compliance.
- **Stream**: also published to NATS subject `audit.events.*` so a
  real-time SIEM connector can subscribe.

---

## 15. Studio UI for Managing Permissions

The user requested **a UI for authorized users to create/add rules**.
Five UI surfaces cover the full authorization model:

### 15.1 Roles screen

Path: `/workspace/settings/roles`

Tabs:
- **Built-in roles** — read-only summaries of owner/admin/developer/viewer/operator/auditor with the permission matrix from §8.
- **Custom roles** — workspace-defined roles. CRUD with:
  - Role name, description.
  - Inheritance (pick parent role(s)).
  - Permission grid: toggleable cells for every (resource × action).
  - "Compare with..." dropdown to diff against another role.
  - Live "users with this role: 7" counter.
- **Member assignments** — table of all workspace members with their role(s); inline role-change picker (RBAC `role:assign` permission required).

### 15.2 ACL screen

Path: `/workspace/settings/access-control`

Two views:
- **By subject**: pick a user/group/service → see all their explicit grants/denies → revoke or extend.
- **By resource**: pick an agent/credential/MCP server → see all subjects with explicit access → grant new.

The grant form:
- Subject picker (user / group / service / role).
- Resource picker (with type filter).
- Action multi-select (from the resource's verb catalog).
- Effect (allow / deny).
- Reason (required, free-text).
- Optional expiry date/time.

### 15.3 ABAC policy editor

Path: `/workspace/settings/policies`

The editor has three modes:
- **Form mode** (default): visual builder with attribute selectors
  — pick subject attribute, operator (==, !=, in, contains), value, AND/OR.
  Generates the condition expression text.
- **Expression mode**: raw expression text with autocomplete on
  attribute names and predicates.
- **Rego mode** (v2): for power users; only visible when the workspace
  enables it; produces equivalent Casbin condition + a fallback OPA
  evaluator.

Every policy has a **"Simulate"** panel:
- Pick a user, a resource, an action.
- The UI calls `POST /api/v1/authz/simulate` which runs the check in
  read-only mode and returns the full `ExplainTrace`.
- The result shows: which RBAC role hit, which ABAC matched, which ACL
  applied, final decision.

`★ Insight ─────────────────────────────────────`
The Simulate panel is the highest-leverage feature in the entire authz UI.
Casbin-style policy systems are notoriously hard to debug because the
matcher reduces over many rows. By making "explain" a first-class API and
exposing it as a UI button, we let admins answer "why was this denied?"
without grepping logs. The same engine path that drives the Simulate panel
is also the back-end of a `Why?` button on every 403 toast in the app.
`─────────────────────────────────────────────────`

### 15.4 Permission Inspector (per-user "effective permissions")

Path: `/workspace/settings/members/{user_id}/effective-permissions`

A read-only matrix showing the *effective* permissions for a user across
every resource type in the workspace:
- ✅ Allowed by RBAC (with role chain shown)
- ✅ Allowed by ACL (link to grant)
- ❌ Denied by ABAC (with policy name)
- ❌ Denied by ACL (link)

Filter by resource type, by action, by "show only denied".

### 15.5 Audit viewer

Path: `/workspace/audit`

Standard log viewer with filters: subject, action, resource type, decision,
date range, IP. Each row expandable to show full event JSON. Export to
CSV/Parquet (admin-only, audited itself).

### 15.6 API surface for the UI

```
# Roles
GET    /api/v1/roles                          # list roles
POST   /api/v1/roles                          # create custom role
GET    /api/v1/roles/{id}
PATCH  /api/v1/roles/{id}
DELETE /api/v1/roles/{id}                     # custom only
POST   /api/v1/roles/{id}/permissions         # add permission
DELETE /api/v1/roles/{id}/permissions/{pid}

# Membership
GET    /api/v1/workspace/members
POST   /api/v1/workspace/members              # invite
PATCH  /api/v1/workspace/members/{user_id}    # change role
DELETE /api/v1/workspace/members/{user_id}

# ACL
GET    /api/v1/acl                            # list grants (filter by subject/resource)
POST   /api/v1/acl                            # create grant
DELETE /api/v1/acl/{id}

# ABAC policies
GET    /api/v1/policies
POST   /api/v1/policies
PATCH  /api/v1/policies/{id}
DELETE /api/v1/policies/{id}

# Authz introspection
POST   /api/v1/authz/simulate                 # body: {subject_id, resource, action} → decision + trace
GET    /api/v1/authz/effective-permissions    # ?user_id=...
GET    /api/v1/authz/explain                  # ?subject=&resource=&action=

# Audit
GET    /api/v1/audit                          # list events with filters
GET    /api/v1/audit/{id}
POST   /api/v1/audit/export                   # async job; returns object-store URL
```

Each endpoint above is gated by a `@require("policy:*", ...)` decorator
matching §11.

---

## 16. Secrets, Encryption, Network

### 16.1 Encryption at rest
- Postgres: TDE not assumed (works on any Postgres); column-level
  encryption for `users.totp_secret`, `users.password_hash`.
- Object store: SSE-S3 / SSE-KMS in SaaS; LocalFsObjectStore writes via
  `age` envelope encryption for sensitive prefixes (`secrets/`, `audit/`).
- Vector store: pgvector inherits Postgres encryption; embeddings are not
  considered secret but are workspace-scoped.

### 16.2 Encryption in transit
- All external traffic: TLS 1.3.
- Internal mTLS via service mesh (Linkerd in self-hosted, Istio optional in SaaS).
- NATS: TLS + nkey-based service identities.

### 16.3 KMS hierarchy
```
Master Key (in KMS)
   └── Data Encryption Keys (DEKs)
         ├── DEK for credentials   (rotated quarterly)
         ├── DEK for audit archive (rotated yearly)
         ├── DEK for export bundles (rotated per-export)
         └── DEK for backup snapshots
```

The local-dev KMS is **age** (curve25519 + ChaCha20-Poly1305) with the
master key in `~/.builder/master.age` (read-only, 0400). It implements
the same `AbstractKmsSigner` / `AbstractKmsEncryptor` Protocols.

### 16.4 Secret rotation
- Platform-issued secrets (JWT signing key, mTLS certs): automated
  rotation; old key kept as `kid` for grace period.
- User-supplied credentials: manual rotation via UI; old version retained
  for `grace_period` (default 7 days) to allow deployed runners to pick up
  the new value without downtime.

---

## 17. Open Questions (cross-reference `15-open-questions.md`)

These authz-related questions are added to `15-open-questions.md`:

- **Q31** — Authorization engine: Casbin (default) vs OPA sidecar vs Cedar?
- **Q32** — Should we persist Casbin rules in their own table or generate
  them from `roles` / `role_permissions` via triggers? Trigger-based gives
  a single source of truth (the user-friendly tables).
- **Q33** — Time-bound roles (e.g., "developer until 2026-12-31")? Modeled
  via `workspace_memberships.expires_at` plus a daily sweep.
- **Q34** — Group-based assignment (vs only direct user-role)? IdP-synced
  groups are common in B2B; needed for SCIM.
- **Q35** — Per-resource owner role inheritance ("creator gets owner of
  the agent they created")? Adds an `agent_owners` ACL row at create-time
  if enabled.
- **Q36** — Quorum / two-person approval for high-risk actions
  (credential export, member removal)? Implemented as a HITL-style
  approval queue but for admin actions.
- **Q37** — Session binding: should refresh tokens be IP-bound? Bound to
  user-agent? This trades security for hotel-Wi-Fi annoyance.
- **Q38** — Does the platform need to act as an OAuth2 *server*
  (so generated agents can be granted scoped access to their own
  data)?

---

## Cheat Sheet — When to use which authz mechanism

| Need | Use |
|---|---|
| Same permission for all members of a role | **RBAC** — add row to `role_permissions` |
| Permission depends on attribute (workspace, time, region, MFA) | **ABAC** policy with condition |
| One specific user gets a one-time grant on one specific resource | **ACL** grant with reason and TTL |
| Deny override (e.g., compromised account) | **ACL** deny with `subject_id=user:X`, `resource=*`, `action=*` |
| Internal service-to-service permission | **RBAC** role `service:<name>` + ACL grants on its specific resources |
| Production-only restriction | **ABAC** condition `tagged('prod')` |
| Time-boxed access | **ACL** with `expires_at` |
| Cross-workspace block | **ABAC** built-in `enforce-workspace-isolation` (always on) |
