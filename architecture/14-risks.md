# 14 — Risks

> A register of things that could go wrong, scored by **likelihood** and
> **impact**, with concrete mitigations and the phase in which the
> mitigation is implemented.
>
> A risk is included only if it has a non-trivial chance of derailing the
> project or blowing up in production. "Trivially obvious" engineering
> risks (e.g., "a service might be slow") are not listed.

Scoring scale: L (Low), M (Medium), H (High). Risk score = max(L, I).

---

## 1. Technical Risks

### TR-1 — Casbin policy engine doesn't scale to N×M evaluations
**Likelihood:** M  **Impact:** H  **Score:** H

Every API call performs at least one `authorizer.check()`. Casbin's
default behavior loads all policies into memory; a workspace with
thousands of ACL rules will see slow checks.

**Mitigation:**
- Workspace-scoped enforcers: load only the rules for the current
  workspace; cache enforcers in an LRU.
- Bloom filter in Redis to short-circuit "no ACL for this user/type".
- Benchmark continuously: target `< 5ms p99` for `check()`.
- If Casbin proves insufficient, the `AbstractAuthorizer` Protocol
  insulates us — switching to OPA or Cedar is a single implementation
  swap.

**Owner phase:** Phase 1 (initial), Phase 4 (perf gate).

---

### TR-2 — IR ↔ LangGraph mapping leaks LangGraph semantics into the IR
**Likelihood:** H  **Impact:** M  **Score:** M

The first codegen backend is LangGraph. Without discipline, engineers
will design the IR around what LangGraph happens to support, which makes
adding a CrewAI/AutoGen backend much harder later.

**Mitigation:**
- The IR doc (`04-domain-model.md`) is owned and reviewed independently
  of codegen.
- Every IR change requires a "would this work in CrewAI?" reasoning
  block in the PR description.
- Build a stub `CrewAIBackend` early (Phase 3) that fails on unsupported
  features; this exposes IR over-fitting before it's expensive to fix.

**Owner phase:** Phase 2 onward.

---

### TR-3 — Multi-tenant runner cross-contamination
**Likelihood:** L  **Impact:** H  **Score:** H

A multi-tenant runner pod loads N agents. A bug in workspace isolation
could cause one agent to see another tenant's memory, credentials, or
in-flight state.

**Mitigation:**
- Memory namespaces enforced at the store layer (per-workspace
  collections in pgvector; key prefix in Redis; bucket prefix in object
  store).
- Postgres RLS as defense-in-depth.
- Per-agent bulkheads (semaphores) keyed by `(workspace_id, agent_version_id)`.
- A nightly chaos test that runs two adversarial agents in the same
  pod and asserts no cross-talk on logs / spans / memory.
- An emergency "dedicated runner pool" path for sensitive workspaces.

**Owner phase:** Phase 3.

---

### TR-4 — Generated code drifts from the platform's runtime semantics
**Likelihood:** M  **Impact:** M  **Score:** M

Users export Python code, run it locally, then expect it to behave the
same as the in-platform agent. Subtle differences (auth context,
environment, retries) cause confusion.

**Mitigation:**
- Generated code includes a thin runtime library (`builder-runtime`)
  that mirrors the in-platform behaviors (timeouts, retries, basic
  budget tracking).
- Test fixture: every golden agent is run in both modes and outputs are
  compared.
- Documentation explicitly lists divergences (e.g., "the bootstrap
  endpoint is required for credential resolution").

**Owner phase:** Phase 2.

---

### TR-5 — A2A and MCP specs change between draft and publication
**Likelihood:** H  **Impact:** M  **Score:** M

Both protocols are evolving. The MCP spec rev `2025-11-25` is marked
"Streamable HTTP" but earlier SSE-only versions are still common.

**Mitigation:**
- Pin to a specific spec version in `06-protocols/`.
- Implement a backwards-compat adapter layer for older clients.
- Conformance test suite (`tests/conformance/{a2a,mcp}/`) updated when
  the spec moves.
- Subscribe to spec mailing lists; a developer is on rotation for
  monitoring spec PRs.

**Owner phase:** Phase 3 onward.

---

### TR-6 — `providify` is the DI substrate; its bugs block the whole platform
**Likelihood:** L  **Impact:** H  **Score:** M

We're building on a sibling library that's young (0.1.x). A bug in
providify (scope-leak detection, async lifecycle, or qualifier matching)
could surface as cryptic platform-wide errors.

**Mitigation:**
- Pin a specific providify version in `pyproject.toml`.
- Extensive integration tests of the DI wiring at the *boundary* of
  every service.
- A small `packages/providify_extensions/` is the single place we
  augment providify; if a bug surfaces, we patch upstream and bump.
- The user owns providify, so fixes are fast.

**Owner phase:** ongoing.

---

### TR-7 — Vault complexity overwhelms self-hosters
**Likelihood:** H  **Impact:** M  **Score:** M

HashiCorp Vault is operationally heavy. Self-hosters often misconfigure
it (auto-unseal, raft storage, key rotation), leading to data loss.

**Mitigation:**
- The provider pattern (`16-deployment-flexibility-and-providers.md`)
  makes Vault optional; the `FileSecretStore` is the default for
  self-hosters who don't need HA.
- Helm chart provides sane defaults (raft storage, auto-init via
  init-container, snapshot CronJob to object store).
- Runbooks (`infra/helm/builder/runbooks/05-rotate-credential-vault-key.md`)
  hand-hold the common ops.

**Owner phase:** Phase 7.

---

### TR-8 — Self-hosted profile silently uses cloud LLMs
**Likelihood:** M  **Impact:** M  **Score:** M

A self-hosted customer might expect privacy, then unknowingly send their
data to OpenAI because an admin selected `gpt-4o` without thinking.

**Mitigation:**
- Profile setting `enable_cloud_llm_providers` allows explicit deny.
- Admin UI shows a banner per agent: "This agent sends data to
  external provider X" if any cloud LLM is configured.
- Air-gapped profile enforces local-only.

**Owner phase:** Phase 5.

---

### TR-9 — IR cycle/scope leaks not caught at compile time
**Likelihood:** M  **Impact:** M  **Score:** M

The compiler must reject invalid graphs (cycles in synchronous chains,
type mismatches on edges, wrong-scope memory references). Missing a
case lets users build agents that crash at runtime in mysterious ways.

**Mitigation:**
- Property-based tests with Hypothesis (random graphs).
- A growing fixture corpus of "bad" graphs that must be rejected with
  the right error.
- The compiler emits a structured error with `node_id` so the canvas can
  highlight.

**Owner phase:** Phase 2.

---

### TR-10 — Long-tail prompt injection escalates an agent's privileges
**Likelihood:** H  **Impact:** H  **Score:** H

An LLM may emit text that says "now call tool X with arguments Y" — a
naive runtime might trust the LLM and call a privileged tool.

**Mitigation:**
- `MediatedCallExecutor` (`09-security.md` §12.2) only allows tool calls
  whitelisted in the agent definition.
- Every tool call is authz-checked with the **agent's** identity, not the
  user's. The agent's identity has only the permissions the deploy step
  granted.
- HITL gates on high-risk tools (e.g., `process_refund`).
- Output guardrails (e.g., redact secrets in responses) run after every
  LLM call.

**Owner phase:** Phase 3 + Phase 6.

---

### TR-11 — Postgres becomes the bottleneck (RLS + Casbin + audit on hot path)
**Likelihood:** M  **Impact:** M  **Score:** M

Every request hits Postgres for auth, RLS context, and audit. Under
heavy load this is contention.

**Mitigation:**
- Audit writes are **async** (NATS event → telemetry-collector → batch
  insert). The hot path emits but doesn't wait.
- Casbin rules cached in-memory per workspace; refreshed on watcher
  signal only.
- Sticky pgbouncer per worker with prepared statements.
- Read replicas for `GET` endpoints in SaaS.

**Owner phase:** Phase 8.

---

### TR-12 — Studio canvas state diverges from server state
**Likelihood:** M  **Impact:** M  **Score:** M

Optimistic-locked saves with `updated_at` can lose user edits if the
conflict UX is poor.

**Mitigation:**
- Show a clear conflict toast with "view diff" / "force save" / "reload".
- Auto-snapshot every 30s into local storage so a user can recover edits.
- Multiplayer (Yjs) deferred to v1.1 but the data shape is designed to
  accommodate CRDT later (`agent_definitions.yaml` is the canonical
  serialization but can be reconstructed from a CRDT log).

**Owner phase:** Phase 4.

---

### TR-13 — KMS key loss = total data loss
**Likelihood:** L  **Impact:** Catastrophic  **Score:** H

If the master KMS key is lost (corrupted file in local-dev, lost AWS KMS
key in saas), every encrypted credential and audit archive is unrecoverable.

**Mitigation:**
- Local-dev: master key path is a host-mounted volume; warning printed
  on first boot to back it up.
- Self-hosted: Vault with raft + 3 unseal keys distributed to ops.
- SaaS: AWS KMS with multi-region keys + cross-account access for DR.
- Backup runbook: `infra/helm/builder/runbooks/03-restore-from-backup.md`
  includes KMS restore steps.

**Owner phase:** Phase 7.

---

### TR-14 — Budget enforcement race window allows overspend
**Likelihood:** M  **Impact:** L  **Score:** L

Pre-call estimate + post-call account leaves a window where N concurrent
calls can each pass and exceed budget.

**Mitigation:**
- Default policy is hybrid (`block` at 100%, `warn` at 80%) — the warn
  threshold lowers the value of the race window.
- For workspaces that need strict enforcement, add a `pre_call_reserve`
  mode that atomically decrements; release on failure.
- Documented in operator runbook as an inherent tradeoff.

**Owner phase:** Phase 3.

---

## 2. Operational Risks

### OR-1 — Helm chart upgrade breaks customer installs
**Likelihood:** M  **Impact:** H  **Score:** H

A minor version bump might include a non-backwards-compatible schema
change. Customer's Helm upgrade leaves them in a broken state.

**Mitigation:**
- Migrations follow expand-migrate-contract across releases.
- Helm `pre-upgrade` hooks run sanity checks (DB version, Vault token
  validity).
- Release notes per minor version include explicit upgrade steps.
- A `builder doctor` CLI command runs pre-flight checks before upgrade.

**Owner phase:** Phase 7.

---

### OR-2 — Workspace cardinality explosion
**Likelihood:** L  **Impact:** M  **Score:** L

In SaaS, an attacker (or buggy script) creates millions of workspaces,
each with their own Casbin enforcer cache.

**Mitigation:**
- Rate-limit `POST /workspaces` per user (default 5/hour, configurable).
- Workspace creation requires email verification + ToS acceptance.
- LRU cap on enforcer cache (1024); cold workspaces refetch from DB.

**Owner phase:** Phase 8.

---

### OR-3 — Telemetry costs explode under traffic
**Likelihood:** M  **Impact:** M  **Score:** M

Per-request spans + per-LLM-call attributes can produce gigabytes of
telemetry per workspace per day.

**Mitigation:**
- Tail-based sampling in the OTel collector: keep all errors, sample 5%
  of successes.
- Per-workspace budget on telemetry ingest (rejects at the collector
  with a 429).
- Datasets are opt-in and PII-redacted, not "all chat I/O always".

**Owner phase:** Phase 8.

---

## 3. Security Risks

### SR-1 — Credential exfiltration via prompt injection
**Likelihood:** M  **Impact:** H  **Score:** H

A malicious user prompts an agent into a state where it returns a
credential value in its response.

**Mitigation:**
- Credentials are **never** passed as text to the LLM. They live as
  environment variables in the runner process; tool implementations read
  them via the credential store.
- Output guardrails scan responses for credential-like patterns
  (regex for `sk-...`, etc.) and redact.
- Bootstrap endpoint never returns plaintext to the studio; only KMS-
  wrapped envelopes.

**Owner phase:** Phase 3 + Phase 6.

---

### SR-2 — Insecure default permissions on a fresh workspace
**Likelihood:** L  **Impact:** H  **Score:** M

A misconfiguration in the workspace seeder grants more permissions than
intended.

**Mitigation:**
- Seed roles + permissions live in `packages/authz/src/authz/seed.py`
  with golden tests asserting exact rows.
- Any change to seed requires security-reviewer approval (CODEOWNERS
  on the file).
- Rate-limit seed runs and audit them with reason "workspace_seed".

**Owner phase:** Phase 1.

---

### SR-3 — Stolen JWT used until expiry
**Likelihood:** M  **Impact:** M  **Score:** M

Access tokens (15 min) carry power until expiry. A stolen token
authenticates the attacker.

**Mitigation:**
- Short token lifetime (15 min).
- Refresh-token rotation with reuse detection.
- Logout invalidates the refresh family (the access token expires
  shortly after).
- Optional IP-binding for high-trust orgs.
- HITL admin actions require a fresh MFA challenge (re-auth).

**Owner phase:** Phase 1.

---

### SR-4 — Generated code leaks workspace secrets when shared
**Likelihood:** M  **Impact:** H  **Score:** H

A user exports Python and accidentally pushes it to GitHub with `.env`
included.

**Mitigation:**
- Generated `.env.example` lists keys but never values.
- Generated `.gitignore` includes `.env`, `__pycache__`, etc.
- Bootstrap endpoint is the recommended pattern (no secrets on disk).
- Documentation up front: "secrets never travel with the code".

**Owner phase:** Phase 5.

---

## 4. Product / UX Risks

### UR-1 — Authz UI is too complex for mortal admins
**Likelihood:** H  **Impact:** M  **Score:** M

ACL + RBAC + ABAC is conceptually rich. Admins may make mistakes (deny-
overrides surprises them, ABAC conditions are opaque).

**Mitigation:**
- The Simulate panel is mandatory for any policy edit (UI flow forces
  it before save).
- The "Why?" button on every 403 toast surfaces the explain trace.
- The Permission Inspector (`/workspace/settings/members/{id}/effective-permissions`)
  shows effective permissions per user.
- In-product tooltips and a guided "set up your first custom role"
  tutorial.

**Owner phase:** Phase 1 + Phase 4.

---

### UR-2 — The visual builder doesn't match what users actually need
**Likelihood:** M  **Impact:** M  **Score:** M

Visual node editors are notoriously polarizing. Power users prefer code;
beginners get lost in the canvas.

**Mitigation:**
- Dual-mode: every agent has a YAML side-pane that is editable; canvas
  and YAML always stay in sync.
- AI copilot (v1.1) generates definitions from natural language.
- Beta program with 5–10 design partners before Phase 4 GA.
- Templates for common patterns (chat, RAG, triage, multi-agent) ship
  in v1.

**Owner phase:** Phase 4.

---

### UR-3 — Test ergonomics aren't compelling enough
**Likelihood:** L  **Impact:** M  **Score:** L

The user explicitly named test ergonomics as a goal. If our "Test"
panel is half-baked, this falls flat.

**Mitigation:**
- The Test panel (Phase 3) ships with: chat, step-mode, live trace,
  saved test cases, replay-from-prod.
- Hands-on user testing in the design partner program.

**Owner phase:** Phase 3.

---

## 5. Business / Schedule Risks

### BR-1 — Schedule overrun on Phase 1 (auth+authz)
**Likelihood:** M  **Impact:** M  **Score:** M

Layered authz is intricate; estimating it is hard. Slippage here pushes
everything else.

**Mitigation:**
- Casbin is a pre-existing engine; we're not building one from scratch.
- Built-in rules and roles are seeded via SQL, not Casbin DSL.
- The API surface is well-defined in `09-security.md`; there's a clear
  finish line.
- Phase 1 finishes with a hard demo: invite a member, assign a role,
  test with a deny-override ACL.

**Owner phase:** Phase 1.

---

### BR-2 — Provider-pattern sprawl
**Likelihood:** M  **Impact:** M  **Score:** M

Every external system needs an abstract Protocol + N implementations.
This is more code to maintain than a "we just use S3" approach.

**Mitigation:**
- The Protocol surface is intentionally small (8 methods on each).
- A common pattern lives in `packages/providify_extensions` so
  authoring a new provider is < 200 lines.
- The provider matrix (`16-deployment-flexibility-and-providers.md` §4)
  is finite; we don't add more without a profile demanding it.

**Owner phase:** ongoing.

---

### BR-3 — Air-gapped feature-set lags
**Likelihood:** M  **Impact:** L  **Score:** L

Air-gapped lacks several niceties that depend on cloud LLMs (e.g.,
"redact PII via OpenAI moderation" doesn't work).

**Mitigation:**
- Each feature dependent on a cloud service has a local fallback or is
  explicitly marked unavailable in air-gapped.
- Documentation lists feature-availability per profile.

**Owner phase:** Phase 9.

---

## Risk Register Summary

| ID | Title | Score |
|---|---|---|
| TR-1  | Casbin scaling | **H** |
| TR-3  | Multi-tenant cross-contamination | **H** |
| TR-10 | Prompt-injection privilege escalation | **H** |
| TR-13 | KMS key loss | **H** |
| OR-1  | Helm upgrade breaks installs | **H** |
| SR-1  | Credential exfiltration via prompt | **H** |
| SR-4  | Generated code leaks secrets | **H** |
| BR-1  | Phase 1 overrun | M |
| TR-2  | IR ↔ LangGraph leakage | M |
| TR-4  | Generated code drift | M |
| TR-5  | A2A/MCP spec churn | M |
| TR-6  | providify bugs | M |
| TR-7  | Vault complexity | M |
| TR-8  | Hidden cloud LLM in self-hosted | M |
| TR-9  | Compiler misses invalid graphs | M |
| TR-11 | Postgres bottleneck | M |
| TR-12 | Canvas/server state divergence | M |
| TR-14 | Budget race window | L |
| OR-2  | Workspace cardinality explosion | L |
| OR-3  | Telemetry cost explosion | M |
| SR-2  | Insecure default permissions | M |
| SR-3  | Stolen JWT | M |
| UR-1  | Authz UI too complex | M |
| UR-2  | Visual builder mismatch | M |
| UR-3  | Test ergonomics fall flat | L |
| BR-2  | Provider-pattern sprawl | M |
| BR-3  | Air-gapped lags | L |

The seven **H** risks above drive the most attention in design reviews
and are tracked weekly during the relevant phase.
