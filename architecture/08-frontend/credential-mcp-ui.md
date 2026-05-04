# 08 — Credential & MCP-Server Management UI

> Two related UIs: a vault for secrets and a catalog for Model Context
> Protocol servers. Both share patterns (list, status badges, "add new"
> wizard) so we describe them together.

---

## 1. Credential Manager

Path: `/workspace/{slug}/credentials`

### 1.1 List view

```
┌───────────────────────────────────────────────────────────────────┐
│  Credentials                              [+ Add credential]      │
│  ──────────────────────────────────────────────────────────────  │
│  Name                Type       Last used    Status               │
│  ──────────────────────────────────────────────────────────────  │
│  OpenAI Production   api_key    5 min ago    ● Active             │
│  Postgres Reports    db         12 h ago     ● Active             │
│  Stripe Live         api_key    7 d ago      ⚠ Expiring soon      │
│  Old SendGrid        api_key    never        ○ Inactive           │
└───────────────────────────────────────────────────────────────────┘
```

Columns:
- Name (workspace-unique label).
- Type (`api_key`, `oauth2`, `db`, `bearer`, `custom`).
- Last used (timestamp from `credentials.last_used_at`).
- Bound agents count (`12 agents use this`).
- Status (`active`, `expiring_soon`, `expired`, `revoked`).
- Actions: rotate, revoke, export bundle.

Search + filter by type, status, "used by agent X".

### 1.2 Add-credential wizard

Three steps:

**Step 1 — Type & Name.** Pick a type (drives the form schema) and give a
human label.

**Step 2 — Values.** Type-specific form, e.g. for `api_key`:
```
API key:    [sk-prod-***]                ← masked input
Endpoint:   https://api.openai.com/v1
Headers:    + add header
```

For `oauth2`: redirects through the actual OAuth flow.

For `db`: connection string + optional read-only flag.

**Step 3 — Permissions.** ACL grants for who can `bind` this credential
to agents. By default only the creator + workspace admins. Optional toggle
"allow developers to bind" maps to a workspace-scoped role permission.

Submit calls `POST /api/v1/credentials`. **The plaintext value is sent
once over HTTPS, written to the secret store, and never returned to the
client.** The UI shows `••••••••` from then on.

### 1.3 Detail view

Path: `/workspace/{slug}/credentials/{id}`

Tabs:
- **Overview** — metadata + masked value preview.
- **Usage** — list of agents using this credential, deployment status.
- **Audit** — every read/write/rotate event from `audit_log`.
- **Rotation** — rotate now, schedule rotation, grace-period config.
- **Sharing (ACL)** — direct grants/denies on this specific credential.

### 1.4 Export bundle (high-risk action)

A workspace owner (or anyone with `credential:export` permission, denied
to admin by default) can download a KMS-wrapped bundle:

1. UI calls `POST /api/v1/credentials/{id}/export?recipient_pubkey=...`
   - Optional: a recipient public key (X25519); if absent, server uses
     the workspace's master export key.
2. Server returns a signed download URL.
3. Browser downloads the `.builder-bundle` file (binary).

The bundle is decrypted offline with the matching private key:

```bash
builder credential decrypt-bundle ./openai-prod.builder-bundle \
  --private-key ~/.builder/export-key
# ⇒ writes openai-prod.env with the value
```

The export action **requires MFA** (per the `export-requires-mfa` ABAC
policy in `09-security.md` §9). UI shows a re-prompt dialog when MFA is
stale (> 5 min).

### 1.5 Per-agent bundle

A more common case: "give me all credentials this agent needs". Path:
`/workspace/{slug}/agents/{id}/credentials`. Shows a list of every
credential the agent definition references (resolving `credential_ref`)
and a single "Export all as bundle" button.

This is the user-stated need: "with just a click it should be able to
export all credentials for an agent."

---

## 2. MCP Server Manager

Path: `/workspace/{slug}/mcp-servers`

### 2.1 List view

```
┌───────────────────────────────────────────────────────────────────┐
│  MCP Servers                                  [+ Add server]      │
│  ──────────────────────────────────────────────────────────────  │
│  Name              Transport   Last seen    Tools  Status         │
│  ──────────────────────────────────────────────────────────────  │
│  filesystem        stdio       active       12     ● Healthy      │
│  postgres          http        2 m ago      8      ● Healthy      │
│  github            http        5 m ago      24     ⚠ Rate limited │
│  slack             stdio       7 d ago      0      ○ Unreachable  │
└───────────────────────────────────────────────────────────────────┘
```

A status row at the top: `36 tools available across 4 servers`.

### 2.2 Add-server wizard

**Step 1 — Transport.** Pick `http` (Streamable HTTP — the default per
spec rev 2025-11-25), `stdio`, or `subprocess`.

**Step 2 — Connection.**
- For `http`: URL + auth (none / bearer / OAuth2). Optional headers.
- For `stdio`: command + args + env. (Self-hosted only — the runner
  must be able to spawn it.)
- For `subprocess`: similar to stdio but the platform manages the
  lifecycle as a Kubernetes Job.

**Step 3 — Test.** UI fires a connectivity test (`MCP Initialize` +
`tools/list`). Success shows the tool count and previews them.

**Step 4 — Permissions.** Workspace-wide vs per-agent restriction. By
default the server is available to any agent in the workspace; can be
restricted via ACL.

### 2.3 Detail view

Tabs:
- **Tools** — paginated list of tools the server exposes; each row shows
  name, schema preview (collapsible), "test call" button.
- **Resources** — file-tree style for resource browsing.
- **Prompts** — list of pre-defined prompts the server publishes.
- **Connection** — health, latency, last-seen, retry policy.
- **Audit** — every tool call from any agent, with redacted args.
- **Settings** — auth, transport, timeout, retry, restrictions.

### 2.4 Tool catalog (cross-server view)

Path: `/workspace/{slug}/mcp-servers/tools` — a flat searchable list of
all tools across all configured MCP servers. Useful when building an
agent: "find me a tool that does X".

The list is the source for the canvas's MCP-tool palette section. When
the user drags a tool onto the canvas, the canvas auto-creates an
`mcp_tool` node with the right server reference.

### 2.5 Auto-wiring rules

When an agent is published with MCP tool references, the platform
**resolves** them at deploy time:

- Tool ref: `mcp:postgres/run_query` → `mcp_servers.postgres` must be
  configured and healthy.
- If the server is missing → publish blocked with a clear error.
- If the tool is missing → publish blocked.
- If the tool's schema changed since the agent referenced it →
  publish goes through but with a `MCP_SCHEMA_DRIFT` warning (the
  agent's tool-call attempts may fail at runtime).

A nightly job re-checks all bindings and surfaces any drift in the
notifications panel.

### 2.6 Marketplace seed (v1.1)

A small set of "official" MCP server templates ship with v1:
- `filesystem` — read/write within a sandbox dir.
- `postgres` — run queries with a credential.
- `http` — make HTTP calls.
- `github` — issues + PRs.
- `slack` — post messages, read DMs.

Users can pick from these in the wizard rather than hand-configuring.
Marketplace for community-shared servers comes in v1.1+.

---

## 3. Cross-cutting UI Patterns

### 3.1 Status badges

```
● Healthy      green
● Active       green
⚠ Expiring     yellow
⚠ Rate limited yellow
○ Stale        gray
○ Unreachable  red
✕ Revoked      red strike-through
```

Tooltips show the underlying detail (e.g., "Last health check 2 minutes
ago — 200 OK").

### 3.2 Confirmation modals for destructive actions

Revoke, delete, rotate, force-publish — all confirmation modals require
typing the resource name to enable the destructive button. Mirror of
GitHub's "I understand the consequences" pattern.

### 3.3 Empty states

The first time a user lands on `/credentials` or `/mcp-servers`, the
list shows an illustrated empty state with one large primary CTA and
links to a 60-second walkthrough video.

### 3.4 Audit links

Every state-changing action shows a "View in audit log" link in the
toast that appears on success. Clicking it deep-links to
`/workspace/{slug}/audit?event_id={id}`.

---

## 4. API Endpoints (consumed by these UIs)

```
# Credentials
GET    /api/v1/credentials                  ← list
POST   /api/v1/credentials                  ← create
GET    /api/v1/credentials/{id}             ← detail
PATCH  /api/v1/credentials/{id}             ← rename, edit metadata
DELETE /api/v1/credentials/{id}             ← revoke
POST   /api/v1/credentials/{id}/rotate
POST   /api/v1/credentials/{id}/export      ← KMS-wrapped bundle
GET    /api/v1/credentials/{id}/usage       ← which agents bind it

GET    /api/v1/agents/{id}/credentials      ← all creds an agent needs
POST   /api/v1/agents/{id}/credentials/export ← bundle of all of them

# MCP servers
GET    /api/v1/mcp-servers
POST   /api/v1/mcp-servers
GET    /api/v1/mcp-servers/{id}
PATCH  /api/v1/mcp-servers/{id}
DELETE /api/v1/mcp-servers/{id}
POST   /api/v1/mcp-servers/{id}/test         ← live initialize + tools/list
POST   /api/v1/mcp-servers/{id}/refresh      ← refresh tool catalog
GET    /api/v1/mcp-servers/{id}/tools
GET    /api/v1/mcp-servers/{id}/tools/{name}/schema
POST   /api/v1/mcp-servers/{id}/tools/{name}/invoke ← test call from UI
GET    /api/v1/mcp-tools                     ← flat catalog across all servers
```

Every endpoint above is gated by an authz `@require(...)` decorator
(`09-security.md` §11).
