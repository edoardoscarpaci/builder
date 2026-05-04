# Phase 5 — Credentials + MCP Server Catalog

**Status:** SKELETON — refine before sprint pull.

**Goal:** users configure credentials once and reuse them across
agents; MCP servers are managed centrally; per-credential ACL gives
fine-grained access control.

**Duration target:** 6 weeks.

> Skeleton stories — flesh out during grooming.

---

## Section A — Credential CRUD

### P5-001 — Implement credential CRUD API (create, list, rotate, delete)

**Size:** L | **Labels:** backend, security, studio

- [ ] Plaintext value never round-trips on `GET`.
- [ ] Rotation creates new version while keeping old reference valid
  for grace window.
- [ ] Delete is soft-delete (immutable audit trail).
- [ ] Credential type (LLM-API-key, MCP-auth, generic) determines
  validation.

### P5-002 — Implement credential CRUD UI (masked values)

**Size:** M | **Labels:** frontend, studio

- [ ] Show last 4 chars only on listing.
- [ ] Reveal-on-click only at create time.
- [ ] Copy button never includes the rest of the form's data.

### P5-003 — Implement bootstrap-time credential injection into runner

**Size:** M | **Labels:** runner, backend, security

- [ ] Runner fetches credentials it needs at agent load.
- [ ] Credentials cached in memory only; never written to disk.
- [ ] Rotation propagates within 5 min (live agents pick up new
  version).

### P5-004 — Implement credential export (KMS-wrapped envelope)

**Size:** L | **Labels:** backend, security

- [ ] Export produces an encrypted bundle that can only be decrypted
  by the recipient KMS.
- [ ] Bundle metadata is non-sensitive (cred names + types only).
- [ ] Documented import on the recipient side.

### P5-005 — Implement per-credential ACL surface

**Size:** M | **Labels:** authz, backend

- [ ] Granting a user/role read access to a specific credential is
  reflected in compile-time `resolve_credentials` phase.
- [ ] Default: only Owner + Admin have credential access.
- [ ] ACL works for groups + individual users.

---

## Section B — MCP server management

### P5-006 — Implement MCP server CRUD (URL, auth, transport)

**Size:** L | **Labels:** backend, studio, protocol

- [ ] Add server with URL + transport (stdio/http) + auth.
- [ ] Connection probe verifies reachability + handshake.
- [ ] Status badges: Healthy / Stale / Error.

### P5-007 — Implement MCP server tool catalog browser

**Size:** M | **Labels:** frontend, protocol

- [ ] List tools/resources/prompts per server.
- [ ] Search across servers.
- [ ] Each entry shows JSON schema.

### P5-008 — Implement "auto-wire MCP tool into agent" canvas action

**Size:** M | **Labels:** frontend, protocol

- [ ] Drag-and-drop an MCP tool into the canvas.
- [ ] Resulting node has the right `mcp_tool_ref`.
- [ ] Auth credential auto-selected if there's only one matching.

### P5-009 — Implement MCP server health monitor (background poll)

**Size:** M | **Labels:** backend, observability

- [ ] Status updated every 5 min.
- [ ] Stale (> 1h since last successful probe) → status badge.
- [ ] Health changes emit telemetry.

---

## Section C — Test gates

### P5-010 — E2E: configure OPENAI_API_KEY credential, agent uses it, runner bootstraps

**Size:** M | **Labels:** e2e, test

- [ ] Studio create credential → reference in agent → deploy.
- [ ] Agent runs successfully against real OpenAI (or mocked
  via env-var).

### P5-011 — E2E: export bundle, import on second instance, agent runs

**Size:** M | **Labels:** e2e, test, security

- [ ] Export from instance A.
- [ ] Import on instance B.
- [ ] Agent there runs equivalently.

### P5-012 — E2E: add real public MCP server, browse tools, use one

**Size:** M | **Labels:** e2e, test, protocol

- [ ] Connect to a public MCP demo server.
- [ ] Tool list reflects server's announce.
- [ ] Tool call from agent succeeds.

---

## Phase 5 acceptance gate

- [ ] All P5 stories `Done`.
- [ ] Credential operations all audit-logged.
- [ ] No plaintext value ever observable in logs/traces (verified by
  a grep on logs after running the e2e).
