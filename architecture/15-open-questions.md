# 15 — Decisions Log (formerly Open Questions)

> All 50 questions plus the two mandates have been **answered** in collaboration
> with the user. This document is now the canonical decisions log; every
> `[ASSUMPTION]` tag elsewhere in the architecture is overridden by the
> matching `[DECIDED]` row below.
>
> Last updated: 2026-05-03 (revision 3 — all decisions locked).

---

## Mandates

### M1 — Self-deployable, no hard cloud dependencies — **CONFIRMED**

The platform must run end-to-end without any cloud SaaS dependency. Cloud
services (S3, AWS KMS, WorkOS, Bedrock) are **optional providers**, never
required. See `16-deployment-flexibility-and-providers.md`.

This applies to **three deployment profiles in v1**: `local-dev`,
`self-hosted`, and (eventual) `saas`. **Air-gapped is deferred** (see Q47).

### M2 — Layered ACL + RBAC + ABAC with deny-overrides — **CONFIRMED**

All three composed: explicit ACL deny beats anything; ACL allow skips ABAC;
otherwise RBAC AND ABAC must both permit. Backed by Casbin. Studio includes
UI for managing roles, ACL grants, and ABAC policies.

### M3 — OIDC-only authentication; user management is OUTSOURCED — **CONFIRMED (2026-05-03 rev 4)**

The platform delegates user identity to an external OIDC IdP. Local
email/password auth, TOTP enrollment, password resets, and account
recovery are **not implemented**. The platform's `users` table is a
**JIT identity cache** keyed by `(idp_provider, idp_subject)`; it does
not store credentials.

Concretely:
- Every install (including local-dev) requires a working OIDC issuer.
- local-dev compose ships **Authelia** by default; Helm exposes
  branches for **Keycloak** and **Dex** (Q51).
- First-owner bootstrap uses **both** a pre-seeded IdP user (compose
  defaults; Helm post-install Job) AND a `builder bootstrap-owner`
  CLI for fresh installs (Q52).
- RBAC roles are **platform-managed** (Studio UI assigns them); IdP
  groups are ignored in v1 (Q53).
- v1 supports **a single OIDC issuer per platform instance** (Q54);
  per-workspace IdP routing is a SaaS-Phase-8 concern.
- MFA enforcement is delegated to the IdP. The platform reads the
  OIDC `amr` / `acr` / `auth_time` claims to make policy decisions
  (the `mfa` ABAC predicate consults these).

This **overrides** Q5's earlier `[ASSUMPTION]` of "Local + OIDC" — there
is no `LocalAuthProvider` in v1. WorkOS / Clerk are still post-v1
(Phase 8 SaaS); they integrate as additional OIDC issuers.

---

## Top-of-Page Summary — Final Decisions

| # | Topic | Decision |
|---|---|---|
| **M1** | All-deployable mandate | **Confirmed** |
| **M2** | Layered authz | **Confirmed** |
| Q1 | Primary GA target | **self-hosted** for first release; local-dev fully supported as dev experience |
| Q2 | Cloud target for SaaS | **Deferred** to Phase 8 |
| Q3 | LLM gateway abstraction | **Both:** own `AbstractLLMProvider` Protocol + LangChain adapter |
| Q4 | Code-execute sandbox | **Defer to v1.1**; IR has stub node |
| Q5 | Auth providers | **OIDC-only (M3)** — Authelia / Keycloak / Dex; no Local provider |
| Q6 | Inter-service messaging | **NATS JetStream** |
| Q7 | Versioning | **Hybrid** — drafts mutable, deployments immutable |
| Q8 | Runner concurrency | **Multi-tenant only in v1**; dedicated pools designed but not implemented |
| Q9 | Frontend stack | **React 18 + xyflow + Vite + Tailwind + Zustand** |
| Q10 | Real-time transport | **WebSocket** for studio+HITL, **SSE** for chatbot |
| Q11 | Vector memory | **pgvector only** in v1 |
| Q12 | Protocol versions | **A2A v1.0.0 + MCP 2025-11-25** (Streamable HTTP) |
| Q13 | Generated-code license + telemetry | **Apache-2.0**, telemetry **OFF** by default |
| Q14 | Dataset capture | **Off by default**; per-agent opt-in + PII redact required |
| Q15 | Budget enforcement | **Hybrid** pre-call estimate + post-call accounting |
| Q16 | HITL timeout fallback | **Configurable** (node | agent | fail) |
| Q17 | Codegen plugin | **Pluggable from day one**; LangGraph in v1 |
| Q18 | Compiler error UX | **Side-panel + node highlight** |
| Q19 | Tool sources | **MCP-only** for external tools |
| Q20 | Studio collaboration | **No multiplayer in v1**; optimistic locking |
| Q21 | Resource quotas (multiple layers) | k8s ResourceQuota + Application BudgetInterceptor |
| **Q21-bis** | **Tenant isolation in Postgres** | **Schema-per-tenant + RLS as defense-in-depth** |
| Q22 + Q41 | Audit log retention | **Workspace-configurable with 90-day floor**, hot Postgres + cold Parquet |
| Q23 | OpenAI Responses API | **Chat Completions only** in v1 |
| Q24 | AI copilot | **v2+** |
| Q25 | Mobile HITL app | **v2+** |
| Q26 | Plugin marketplace | **v2+** |
| Q27 | Air-gapped profile | **Deferred** — future versions ship connectors only (no bundled models) |
| Q28 | Compliance | **GDPR alignment in v1**; architecture ready for SOC2/ISO/HIPAA later |
| Q29 | Tool-call streaming | **One chunk per tool-call event** |
| Q30 | Default embeddings | **BYO with `text-embedding-3-small` fallback** |
| Q31 | Authz engine | **Casbin embedded** |
| Q32 | Casbin policy mirror | **Trigger-based projection** from `roles`/`role_permissions` |
| Q33 | Time-bound roles | **Defer to v1.1**; ACL TTL covers it |
| Q34 | Groups | **Yes, minimal CRUD UI** in v1 |
| Q35 | Owner auto-grant | **Configurable per workspace, default OFF** |
| Q36 | Two-person quorum | **Per-workspace policy** |
| Q37 | Refresh-token binding | **Per-workspace setting**, default loose |
| Q38 | OAuth2 server | **Bootstrap-token only** in v1; OAuth2 server in v1.1 |
| Q39 | Custom roles | **Yes, full custom roles** per workspace |
| Q40 | ABAC editor | **Both** visual default + expression toggle |
| Q42 | Audit sampling | **100% deny + 100% state-change + 5% allows** |
| Q43 | Authz check cache | **Memoize within a request** |
| Q44 | Local KMS primitive | **age** (curve25519 + ChaCha20-Poly1305) |
| Q45 | Local-fs blob proxy host | **Inside studio-api** at `/api/v1/local-blobs/{key}` |
| Q46 | Ollama in compose | **Opt-in profile** `--profile with-ollama` |
| Q47 | Air-gapped distribution | **Not in v1**; future: connectors-only, no bundled models |
| Q48 | Provider conformance suite | **Mandatory** for new provider impls |
| Q49 | Provider migration CLI | **Yes** — online + resumable (`builder migrate`) |
| Q50 | Workspace export/import | **Yes** — portable archive (`builder workspace export/import`) |
| **Q51** | Local-dev IdP | **All three documented; default Authelia** in compose; Helm has Keycloak + Dex branches |
| **Q52** | First-owner bootstrap | **Both** pre-seeded IdP user + `builder bootstrap-owner` CLI |
| **Q53** | RBAC role source | **Platform-managed only** in v1; IdP-group sync deferred to v1.1 |
| **Q54** | IdP count per instance | **Single IdP per instance** in v1; per-workspace routing deferred to Phase 8 SaaS |

---

## Notes that Override Earlier `[ASSUMPTION]` Tags

These are the user-driven deviations from the recommended defaults:

- **Q1 (hosting)** — Self-hosted is the **primary v1 GA target** (not hybrid SaaS). Local-dev is fully polished as the dev experience. SaaS is deferred to a later phase.
- **Q5 (auth)** — **Superseded by M3** (rev 4). v1 is **OIDC-only** with no local provider. The `users` table is a JIT cache; no password storage. Authelia ships in compose; Helm offers Keycloak/Dex variants. WorkOS / Clerk land as additional OIDC issuers in Phase 8 SaaS.
- **Q8 (runner)** — Pivot from "multi-tenant + dedicated pools" to **multi-tenant-only in v1**. The IR/registry are designed to support dedicated pools, but no implementation lands until post-v1.
- **Q21-bis (tenant isolation)** — User explicitly requested **schema-per-tenant** as the primary isolation mechanism (with RLS as defense-in-depth). This is stronger than the original RLS-only assumption and significantly affects `07-data/postgres-schema.sql`, the persistence package, and migration tooling.
- **Q22 (audit retention)** — User chose **workspace-configurable with 90-day floor** (rejecting the fixed 90-day-hot/7-year-cold default). Each workspace sets its own retention; the system enforces a 90-day minimum.
- **Q24+Q25+Q26** — User pushed **all three** (AI copilot, mobile app, marketplace) to **v2+** instead of v1.1. Provides a clearer focus for v1 → v1.1.
- **Q28 (compliance)** — User narrowed v1 to **GDPR alignment only**, with architecture readiness for SOC2/ISO 27001/HIPAA later. SOC2 work would have added 6–9 months.
- **Q47 (air-gapped)** — User dropped air-gapped from v1 entirely; future versions will ship **connectors only** (no bundled models). The platform becomes BYO-LLM everywhere — point at any LLM endpoint (Ollama, OpenAI, LiteLLM proxy) and configure it as a provider. This **collapses the deployment profile matrix from four to three** in v1.

---

## Cascading Changes Required (cross-doc)

The following docs need updates to reflect the final decisions. Status is
tracked in `MEMORY.md` of the architecture-planner agent for follow-up
sessions.

| Doc | Reason | Status |
|---|---|---|
| `00-overview.md` | Update mandates section + decisions table | Done in revision 3 |
| `09-security.md` §2 | Drop WorkOS/Clerk from auth provider list (kept as future) | Done |
| `09-security.md` §13 | Replace "RLS only" tenant isolation with "schema-per-tenant + RLS" | Done |
| `12-deployment.md` §5 | Drop air-gapped section from v1 install paths | Done |
| `12-deployment.md` §8 | Migrations now run per-schema (Alembic with `version_table_schema`) | Done |
| `13-roadmap.md` | Drop Phase 9 (Air-Gapped GA); shift Phases 7+ around new GA target; mark v2+ items | Done |
| `16-deployment-flexibility-and-providers.md` §3 | Remove `AIR_GAPPED` profile; document the three-profile matrix | Done |
| `16-deployment-flexibility-and-providers.md` §4 | Drop the "air-gapped" column from provider matrix | Done |
| `07-data/postgres-schema.sql` | Annotate which tables are SHARED (`public` schema) vs TENANT (`ws_<id>` schema); add a "tenant onboarding" section for `CREATE SCHEMA` | Pending |
| `02-monorepo-layout.md` | Persistence package gets a `schema_router.py` for `SET search_path` | Pending |
| `05-services/runner.md` | Drop dedicated-pool implementation; keep API surface | Pending |
| `11-testing-strategy.md` | Add tenant-isolation test class (assert query as wrong tenant returns zero rows AND fails to even resolve table) | Pending |
| `09-security.md` §2 | **M3** — Rewrite Authentication section: OIDC-only, JIT users, no LocalAuthProvider | Done in rev 4 |
| `07-data/postgres-schema.sql` | **M3** — `users` table: drop `password_hash`, `totp_secret`; require `(idp_provider, idp_subject)` | Done in rev 4 |
| `00-overview.md` | **M3** — Auth row in decisions table | Done in rev 4 |
| `tech-design/02-di-wiring-map.md` | **M3** — Drop `LocalAuth` qualifier; mark Authelia/Keycloak/Dex as concrete OIDC servers (not separate qualifiers) | Done in rev 4 |
| `tech-design/04-error-model.md` | **M3** — Drop `InvalidCredentials` (IdP-side concern); keep `TokenInvalidError`, `RefreshTokenReuseDetected`, `UserSuspended`; add `OidcDiscoveryFailed`, `IdpUnavailable` | Done in rev 4 |
| `tech-design/packages/auth.md` | **M3** — New file: OIDC-only auth package (JIT provisioning, JWT issuance, refresh rotation, bootstrap) | Done in rev 4 |
| `12-deployment.md` | **M3** — local-dev compose adds Authelia; Helm has `auth.backend: authelia | keycloak | dex` | Done in rev 4 |
| `13-roadmap.md` Phase 1 | **M3** — Drop "Local auth (email + bcrypt + TOTP)" deliverable; replace with "OIDC integration + JIT provisioning + bootstrap CLI" | Done in rev 4 |
| `16-deployment-flexibility-and-providers.md` §4 | **M3** — Auth row: every profile is OIDC; vary the IdP, not the provider class | Done in rev 4 |

---

## Open Questions That Surfaced Mid-Session (now answered)

These were not in the original 50 but emerged from the user's responses
and were locked in via the same Q&A process:

### Q21-bis — Tenant data isolation strategy in Postgres
**[DECIDED] Schema-per-tenant + RLS as defense-in-depth.** Each workspace
gets its own schema (`ws_<ulid>`) holding all tenant-scoped tables; the
shared `public` schema holds workspaces, users, billing, casbin_rule, and
audit_log. Migrations are run once per schema. RLS is still enabled
inside schemas as extra safety. This fits self-hosted's typical low-
hundreds-of-tenants per cluster cardinality.

### M3 — OIDC-only authentication (rev 4 amendment)

Already captured under "MANDATES" at the top. Detailed sub-decisions
Q51–Q54 in the summary table; these additional v1 questions were also
locked in as part of the M3 conversation:

#### Q55 — Service-to-service authentication
**[DECIDED]** Platform-issued JWTs with `aud=internal`, **not** OIDC
client-credentials. Service tokens are minted by the platform's own JWT
signer; OIDC is for human users only. Avoids forcing the IdP to support
client-credentials and keeps service identity self-contained.

#### Q56 — API keys for OpenAI-compat / programmatic access
**[DECIDED]** Platform-issued (`sk_live_...` style), independent of OIDC.
API keys bind to a workspace, carry their own scope set, and are
revocable in Studio. Used by external clients calling
`/v1/chat/completions`, A2A tasks, etc.

#### Q57 — Account suspension source-of-truth
**[DECIDED]** Both the IdP AND the platform can suspend a user. On
every login we call OIDC `userinfo`; if the IdP returns 401, the user is
locked out. A workspace owner can additionally suspend a user
explicitly via `users.status = 'suspended'`. The check is `(idp_says_active)
AND (platform_says_active)`.

#### Q58 — How does the platform learn about IdP-side user changes?
**[ASSUMPTION]** **No proactive sync in v1.** Platform discovers
suspensions on the next login attempt (or on the next access-token
refresh, since refresh hits OIDC). For SCIM-grade real-time sync,
revisit alongside Q34 in v1.1.

#### Q59 — What about logout?
**[DECIDED]** OIDC RP-Initiated Logout (`end_session_endpoint`). The
platform clears its own refresh-token row, then redirects the browser
to the IdP's logout URL. SAML-style global logout (back-channel) is
deferred to Phase 8 SaaS.

---

## Decisions Lifecycle

- A decision in this doc may be revisited at the request of the user.
- A re-decision creates a new revision row at the top with date and
  rationale; the previous decision is archived in a footnote.
- All cascading changes must be re-applied if a decision flips.

## Glossary

- **Decision** — a recorded answer that overrides the prior `[ASSUMPTION]`.
- **Cascade** — a downstream doc edit required by a decision.
- **Mandate** — a meta-decision from the user that shapes many other
  decisions (M1, M2).
