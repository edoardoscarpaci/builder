# 13 — Roadmap

> **Goal of this doc:** translate the architecture into a sequenced
> delivery plan with concrete acceptance criteria per phase. The plan is
> profile-aware: `local-dev` is the **first** profile to reach feature
> completeness because it requires no external dependencies.

---

## 0. Sequencing Principles

1. **Local-dev first.** Every feature lands in the local-dev profile
   before reaching self-hosted/saas. This keeps the all-deployable promise
   intrinsic to the dev workflow.
2. **Vertical slices.** A phase delivers a *user-visible journey end-to-
   end*, not a horizontal layer (e.g., not "build the runner" but "user
   can deploy and call a hello-world agent").
3. **Authz from day one.** RBAC + ABAC + ACL are scaffolded in Phase 1.
   Retrofitting authz late is the most common security disaster — we
   refuse to take that path.
4. **Provider abstraction from day one.** Each external system (object
   store, secrets, KMS, auth, message bus, LLM) goes in behind a Protocol
   from the very first commit. Vendors (S3/Vault/etc.) are added later as
   alternative providers.
5. **Tests are infrastructure.** No code lands without unit tests; no
   inter-service contract lands without an integration test.

---

## Phase 0 — Foundations (Weeks 1–4)

**Goal:** the monorepo is healthy, conventions enforced, and a developer
can clone+run a hello-world end-to-end through stub services.

### Deliverables

- `uv` workspace with all packages from `02-monorepo-layout.md` scaffolded
  (empty `__init__.py` + `pyproject.toml` per package).
- `ruff` rules in `pyproject.toml` matching `CODING_STANDARD.md`.
- `mypy` strict on `packages/core_types`, `packages/providify_extensions`,
  `packages/authz`.
- CI (`.github/workflows/ci.yml`) running lint, types, unit tests on every
  PR.
- `local-dev` Docker Compose with **all services as stubs** (just
  `/health` and `/version`).
- `packages/core_types/ir.py` with the **complete IR Pydantic models**
  from `04-domain-model.md`.
- `packages/providify_extensions/qualifiers.py` with the full taxonomy
  from §3 of `03-providify-di-conventions.md`, plus the new provider
  qualifiers from `16-deployment-flexibility-and-providers.md`.
- `packages/messaging/contracts/` with the NATS message Pydantic models.
- `packages/auth/abc.py` and `packages/authz/abc.py` finalized.
- `infra/config/local-dev.toml` and the `BUILDER_PROFILE` selector.

### Acceptance criteria

- `uv run pytest` passes on a fresh clone.
- `docker compose -f infra/compose/local-dev/docker-compose.yml up`
  brings up all services to a healthy state.
- A new contributor can run `make bootstrap` and reach `/health` on
  every service.

---

## Phase 1 — Auth, Authz, and the Studio Skeleton (Weeks 5–10)

**Goal:** a user can sign up, create a workspace, invite a member, and
the Studio renders for them with role-aware navigation. **Authz is
fully wired even though there's nothing to authorize yet.**

### Deliverables

- **M3** — `OidcAuthProvider` against Authelia (full code+PKCE flow);
  JIT user provisioning; refresh-token rotation with reuse detection.
- `BootstrapManager` + `builder bootstrap-owner` CLI (Q52).
- Compose stack ships Authelia pre-seeded with `admin@local`.
- Helm chart includes Authelia / Keycloak / Dex variants (Q51).
- JWT issuance with `kid` rotation.
- API key verification (`sk_live_...`) and service-token signing/verification.
- `AbstractAuthorizer` Casbin implementation with built-in roles seeded
  on workspace creation.
- ACL store with grant/revoke + the `lookup()` precedence rules.
- ABAC condition evaluator + the built-in policy library
  (`enforce-workspace-isolation`, `export-requires-mfa`, etc.).
- `/api/v1/auth/*`, `/api/v1/workspace/*`, `/api/v1/roles/*`,
  `/api/v1/acl/*`, `/api/v1/policies/*`.
- Studio UI shell (React + xyflow not yet wired): login, workspace
  selector, member management, role editor.
- Audit log — every authz check + state change written to Postgres
  `audit_log`.
- Postgres RLS policies on `agent_definitions` (placeholder table) and
  `credentials` (placeholder table) — to verify the RLS plumbing before
  there's real data.

### Acceptance criteria

- E2E test: operator runs `builder bootstrap-owner --email me@local`,
  receives the one-time URL, completes OIDC login through Authelia,
  lands as workspace owner.
- E2E test: workspace owner invites a member by minting a bootstrap
  token; the member receives the link (mailpit), completes OIDC login,
  appears in the members list with the assigned role.
- Refresh-token rotation works; reusing a rotated token revokes the
  family.
- E2E test: same flow against Keycloak (Helm variant) and Dex (Helm
  variant) — identical user-visible behavior.
- Authz test matrix from `11-testing-strategy.md` §7.1 has 100 % rows
  green.
- Postgres RLS test: bypassing the API and querying as the wrong tenant
  returns zero rows.

---

## Phase 2 — IR + Compiler + Codegen (LangGraph backend) (Weeks 11–18)

**Goal:** a user can author an agent in YAML (no GUI yet), compile it
through the platform, and get a runnable LangGraph project that imports
and executes locally.

### Deliverables

- `compiler` service: parse → validate → typecheck → resolve → IR JSON.
  Validators implement everything in `04-domain-model.md`.
- `codegen` service with the `LangGraphBackend` plugin via Python entry
  points (the registry exists but only one backend is registered).
- Generated project has:
  - `pyproject.toml` (uv-compatible).
  - `src/<agent>/agent.py` with a real `StateGraph` build function.
  - `src/<agent>/state.py` with the typed `TypedDict`.
  - One `nodes/<id>.py` per IR node (LLM, transform, router; HITL stubbed).
  - `tools/` with HTTP-call and function tools.
  - `tests/` with stub test cases.
  - `README.md` with run instructions.
- Golden-file tests for 5+ fixture agents.
- The compile-and-import + smoke-run integration tests from
  `11-testing-strategy.md` §5.

### Acceptance criteria

- Take the `triage_with_router` fixture, compile, generate, install
  (`uv pip install -e .`), run, get a deterministic mocked response.
- Hash of generated output matches snapshot byte-for-byte.

---

## Phase 3 — Runner + Protocol Surface (Weeks 19–26)

**Goal:** a published agent is deployable into a runner and reachable
via OpenAI-compatible, A2A, and MCP endpoints simultaneously.

### Deliverables

- `runner` service: dynamic agent loading from a definition pulled from
  the registry.
- `MediatedCallExecutor` for tools/MCP/sub-agents (per `09-security.md`
  §12.2).
- `BudgetInterceptor` and `TelemetryInterceptor` wired in.
- A2A endpoint:
  - `GET /.well-known/agent-card.json`
  - `POST /a2a/v1/tasks`
  - `GET /a2a/v1/tasks/{id}`
  - SSE streaming for task events.
- MCP endpoint:
  - Streamable HTTP transport.
  - Server announces tools/resources/prompts.
- OpenAI-compatible:
  - `POST /v1/chat/completions` (sync + streaming).
  - Tool-call schema mapped to internal tool calls.
- Studio "Deploy" button that triggers a publish + deploy flow.
- Studio "Test" tab: chat UI + live trace + step mode.

### Acceptance criteria

- A user logs into Studio, opens the test panel for a deployed agent,
  and gets streaming responses.
- An external A2A client (using the official A2A SDK) can fetch the
  agent card and start a task.
- An MCP-enabled client (e.g., Claude Desktop config) can connect and
  list this agent's tools.
- `curl` to `/v1/chat/completions` with the OpenAI request format
  returns a compatible response.

---

## Phase 4 — Visual Builder (Weeks 27–34)

**Goal:** users can build agents on a canvas without writing YAML.

### Deliverables

- xyflow canvas with the IR node types from `04-domain-model.md` as
  drag-and-drop blocks.
- Configuration panels for each node type (LLM, transform, router, HITL,
  memory, fan-out/in, sub-agent, tool, http-call, code-execute stub).
- Real-time YAML preview pane with Monaco.
- Real-time generated-code preview pane.
- Validation overlay: invalid edges, scope leaks, missing credentials
  highlighted on the canvas.
- Versioning UI: draft vs published; diff view between two versions;
  one-click rollback.
- Save = optimistic-lock on `updated_at`; conflicts show a toast.

### Acceptance criteria

- Build the same triage-with-router fixture in the canvas; the resulting
  YAML matches the hand-written fixture byte-for-byte.

---

## Phase 5 — Credentials + MCP Server Catalog (Weeks 35–40)

**Goal:** users can configure credentials once and reuse them; MCP
servers are managed centrally.

### Deliverables

- Credential CRUD UI (with masked values, never round-tripping).
- Bootstrap endpoint with the encrypted-bundle flow.
- Credential export with KMS-wrapped envelope encryption.
- MCP Server management UI:
  - Add server (URL + auth + transport).
  - Browse tools / resources / prompts.
  - Status: reachable, stale, error.
  - Auto-wire option in agent canvas.
- Per-credential ACL surface for fine-grained access (per
  `09-security.md`).

### Acceptance criteria

- A workspace admin adds an `OPENAI_API_KEY` credential, an agent uses
  it via `credential_ref`, the runner bootstraps it at start.
- Export a credential bundle, decrypt it elsewhere, agent runs.
- Add a real Model Context Protocol server, see its tools, use one in
  an agent.

---

## Phase 6 — Memory + Guardrails + HITL (Weeks 41–48)

**Goal:** agents have long-term memory, are guarded, and humans can
intervene.

### Deliverables

- `IVectorStore` Protocol with `PgVectorStore` (default) and
  `QdrantVectorStore` (optional alt).
- Memory nodes (read/write) with namespace patterning.
- Guardrails: built-in (content filter, PII, input-length) + user-
  defined Python guardrails.
- HITL gateway:
  - WebSocket hub for the assigned approver.
  - Pending-checkpoint persistence with TTL.
  - Approve / reject / modify / timeout-fallback.
- Studio: bell icon + HITL inbox; per-agent open-checkpoints view.

### Acceptance criteria

- Build a HITL-gated agent; trigger the gate; approve in UI; agent
  resumes and completes.
- Trigger PII redaction; see the redaction in audit log.
- Memory across two sessions: facts written in session A surfaced in
  session B.

---

## Phase 7 — Self-Hosted GA + Helm Chart (Weeks 49–56) — **v1 LAUNCH MILESTONE**

**Goal:** the platform is installable on customer Kubernetes via Helm.
**Per Q1, this is the v1 GA target — the first official production
release ships at the end of this phase.** Phases 8 and 9 add SaaS and
hardening on top.

### Deliverables

- All Helm templates per `12-deployment.md`.
- CloudNativePG, MinIO, Vault, NATS, Tempo, Loki, Prometheus, Grafana
  sub-charts wired and tested.
- Profile-aware loaders verified for `self-hosted`.
- Backup + restore runbooks tested in a staging environment.
- A 30-day soak test on a staging cluster with realistic load.

### Acceptance criteria

- A fresh AWS/EKS, GCP/GKE, on-prem K3s, and on-prem k8s install all
  reach a green state.
- Restore-from-backup drill completes within RTO.

---

## Phase 8 — SaaS GA (Weeks 57–66) — Post-v1

**Goal:** public SaaS launch (after v1 self-hosted GA per Q1).

### Deliverables

- Terraform modules for AWS (EKS, RDS, ElastiCache, S3, KMS).
- WorkOS integration for B2B SSO/SAML/SCIM.
- Stripe billing integration with usage metering.
- Plan-based feature flags (max workspaces, max deployments, max budget).
- Workspace onboarding wizard.
- Public docs + changelog + status page.

### Acceptance criteria

- A new user signs up, links their domain via WorkOS, invites a team,
  builds and deploys an agent, gets billed at month end correctly.

---

## ~~Phase 9 — Air-Gapped GA~~ — **DEFERRED (Q47)**

Air-gapped is **not in v1**. Future versions will ship *connectors only*:
the user configures whatever LLM endpoints they have (Ollama, vLLM,
LiteLLM proxy, OpenAI-compatible), and the platform never bundles model
files. This eliminates the air-gapped image-bundle problem entirely;
"BYO LLM endpoint" is the new model.

The previously-described Phase 9 deliverables are dropped.

---

## Phase 9 (renumbered) — Hardening & v1 GA Polish (Weeks 67–72)

**Goal:** v1 launch readiness for the self-hosted profile. This is the
**v1 GA milestone** per Q1.

### Deliverables

- Performance pass (locust scenarios per service; SLO targets enforced).
- Security pass (independent pen test against staging cluster; remediate).
- Documentation polish (deployment guides, runbooks, public docs).
- GDPR alignment audit (per Q28): DSAR support, dataset purge tools,
  data-residency tagging fully wired.
- 30-day soak test + dogfood.

### Acceptance criteria

- v1 is shipped as `builder@1.0.0` Helm chart and tagged Docker images.
- Public docs site live.
- Three reference customers running self-hosted in production.

---

## Phase 10 — V1.1 (post-launch, ~3 months)

| Feature | Source |
|---|---|
| **Code-execute sandbox** (e2b / gVisor / Wasm pick) | Q4 |
| **OAuth2 server** for generated agents | Q38 |
| **Time-bound role assignments** | Q33 |
| **OpenAI Responses API compat** | Q23 |
| **WebAuthn for MFA** | (architectural readiness preserved) |
| **CrewAI codegen backend** | Q17 |
| **Qdrant vector store option** | Q11 |
| **Additional auth providers** (WorkOS, Clerk) for SaaS | Q5 deferred |

## Phase 11+ — V2 and Beyond

| Feature | Source |
|---|---|
| **AI copilot** for agent generation | Q24 |
| **Plugin marketplace** | Q26 |
| **Mobile HITL app** | Q25 |
| **Multi-region SaaS** | future |
| **Studio multiplayer editing** (Yjs) | Q20 |
| **Air-gapped ergonomics revisit** (connector packs) | Q47 |
| **OPA sidecar option** | Q31 alt |
| **AutoGen / DSPy codegen backends** | Q17 |
| **Compliance pursuits**: SOC2, ISO 27001, HIPAA-ready | Q28 |

---

## Cross-cutting Engineering Tracks (parallel to phases)

These run continuously, not as discrete phases:

- **Test infrastructure** — keep the test pyramid healthy as features land.
- **Documentation** — every phase ends with public docs updated.
- **Security review** — quarterly internal audit; annual third-party pen
  test starting Phase 7.
- **Performance** — locust scenarios kept current; nightly perf job
  guards regressions.
- **Reliability** — SLO targets defined Phase 7; error budget tracked
  Phase 8+.

---

## Risk-adjusted Buffer

This roadmap is **9 phases over ~72 weeks (~17 months)** for MVP-to-SaaS-
launch. Realistic scaling considerations:

- **Team size** matters — assumed 4–6 engineers + 1 PM. Halve = double
  duration.
- **Phase 1 (auth+authz)** is the highest-risk by overrun probability —
  the layered authz model is intricate.
- **Phase 4 (canvas)** historically slips because UI polish is open-ended.
- **Phase 8 (SaaS)** is gated on legal/compliance work outside engineering
  scope (DPA, SOC2 readiness, Stripe contract).

The user-explicit features that must not be cut from MVP:
- All-deployable (local-dev profile works without any cloud)
- ACL + RBAC + ABAC together
- A2A + MCP + OpenAI compat simultaneously
- Long-term memory + HITL + budget management
- Test ergonomics (built-in test panel, replay-from-prod)
