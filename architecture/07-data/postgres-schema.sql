-- =============================================================================
-- 07 — POSTGRES SCHEMA (full DDL)
-- Target: PostgreSQL 16, with extensions: pgcrypto, pgvector, uuid-ossp
-- Convention: snake_case, plural table names, UUIDv7 primary keys.
-- =============================================================================
--
-- SCHEMA-PER-TENANT MODEL (Q21-bis [DECIDED])
-- =============================================================================
-- Tables in this file are split between two schema homes:
--
--   [SHARED] — created in `public`, single copy for the cluster.
--             Workspaces, users, billing, casbin_rule, role catalog,
--             registry of runner pods. Cross-tenant by nature.
--
--   [TENANT] — created in EVERY `ws_<id>` schema (one schema per workspace).
--             Agents, credentials, MCP servers, runs, HITL, budget,
--             memory, per-tenant audit. Strong isolation: a query without
--             `SET search_path = ws_<id>, public` cannot see them at all.
--
-- DEFENSE-IN-DEPTH: every [TENANT] table also carries `workspace_id` and
-- has an RLS policy enforcing it. So even if a future bug forgets to set
-- `search_path`, the RLS policy still rejects cross-tenant reads.
--
-- TENANT ONBOARDING:
--   1. Create the schema:  CREATE SCHEMA ws_<safe_id>;
--   2. Run all migrations tagged `tenant/` into it (alembic with `-x scope=tenant`
--      and a per-schema env.py that issues `SET search_path = ws_<id>, public`).
--   3. Insert the workspace row in public.workspaces with the same id.
--
-- TENANT OFFBOARDING (workspace deletion / GDPR purge):
--   DROP SCHEMA ws_<safe_id> CASCADE;  -- atomic, removes all tenant data
--   DELETE FROM public.workspaces WHERE id = '<id>';
--   -- (parquet archives in object store have a separate purge job)
--
-- Section markers below: [SHARED] or [TENANT] indicates the home schema.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS vector;

-- ── ENUM TYPES ────────────────────────────────────────────────────────────────
CREATE TYPE plan_t       AS ENUM ('free','team','enterprise');
CREATE TYPE region_t     AS ENUM ('us','eu');
CREATE TYPE role_t       AS ENUM ('owner','admin','editor','runner','reviewer','viewer');
CREATE TYPE node_kind_t  AS ENUM (
    'llm','transform','computation','router','hitl','memory','tool_call',
    'fan_out','fan_in','subgraph','code_execute','http_call','rag',
    '__start__','__end__'
);
CREATE TYPE topology_t   AS ENUM ('single','swarm','hierarchical','fanout_fanin','supervisor');
CREATE TYPE exec_mode_t  AS ENUM ('chatbot','task');
CREATE TYPE hitl_state_t AS ENUM ('PENDING','ASSIGNED','DECIDED','RESUMED','TIMED_OUT','EXPIRED');
CREATE TYPE policy_t     AS ENUM ('block','warn','notify');

-- ── WORKSPACES + USERS  [SHARED — public schema] ─────────────────────────────
CREATE TABLE workspaces (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name            text NOT NULL,
    slug            text UNIQUE NOT NULL,
    region          region_t NOT NULL DEFAULT 'us',
    plan            plan_t NOT NULL DEFAULT 'free',
    feature_flags   jsonb NOT NULL DEFAULT '{}'::jsonb,
    settings        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_workspaces_region ON workspaces(region);

-- Per M3 [DECIDED] — OIDC-only authentication. The users table is a
-- JIT identity cache keyed by (idp_issuer, idp_subject). No password
-- hashes, no TOTP secrets — the IdP owns those. See 09-security.md §2.
CREATE TABLE users (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    idp_issuer         text NOT NULL,                  -- e.g. 'https://auth.acme.example/'
    idp_subject        text NOT NULL,                  -- OIDC `sub` claim (stable per IdP)
    email              text NOT NULL UNIQUE,
    email_verified     boolean NOT NULL DEFAULT false, -- from OIDC `email_verified`
    display_name       text,
    avatar_url         text,
    status             text NOT NULL DEFAULT 'active'  -- 'active' | 'suspended' | 'removed'
        CHECK (status IN ('active', 'suspended', 'removed')),
    last_login_at      timestamptz,
    last_idp_check_at  timestamptz,                    -- last successful userinfo call
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (idp_issuer, idp_subject)
);
CREATE INDEX idx_users_idp ON users (idp_issuer, idp_subject);
CREATE INDEX idx_users_status ON users (status) WHERE status != 'active';

-- Refresh-token family with rotation + reuse-detection (per 09-security.md §2.6)
CREATE TABLE refresh_tokens (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    family_id       uuid NOT NULL,                     -- groups all rotations of one login
    token_hash      text UNIQUE NOT NULL,              -- sha256
    issued_at       timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL,
    rotated_at      timestamptz,                       -- non-NULL when superseded
    revoked         boolean NOT NULL DEFAULT false,
    user_agent      text,
    ip_address      inet
);
CREATE INDEX idx_refresh_tokens_user ON refresh_tokens (user_id) WHERE revoked = false;
CREATE INDEX idx_refresh_tokens_family ON refresh_tokens (family_id);

-- First-owner bootstrap tokens (per 09-security.md §2.3.2)
CREATE TABLE bootstrap_tokens (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    email           text NOT NULL,                     -- expected OIDC email
    token_hash      text UNIQUE NOT NULL,              -- sha256
    expires_at      timestamptz NOT NULL,
    consumed_at     timestamptz,                       -- non-NULL when used
    consumed_by_idp_subject text,                      -- the OIDC sub that consumed it
    created_by      uuid REFERENCES users(id),         -- NULL on the very first owner
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_bootstrap_tokens_email ON bootstrap_tokens (email)
    WHERE consumed_at IS NULL;

CREATE TABLE workspace_members (
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    roles           role_t[] NOT NULL DEFAULT ARRAY['viewer']::role_t[],
    invited_by      uuid REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, user_id)
);
CREATE INDEX idx_wm_user ON workspace_members(user_id);

-- API keys for OpenAI-compat / A2A authentication
CREATE TABLE workspace_api_keys (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    key_hash        text UNIQUE NOT NULL,        -- argon2id(api_key)
    label           text NOT NULL,
    last_used_at    timestamptz,
    revoked_at      timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_api_keys_ws ON workspace_api_keys(workspace_id) WHERE revoked_at IS NULL;

-- ── AGENTS  [TENANT — ws_<id> schema] ────────────────────────────────────────
CREATE TABLE agents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name            text NOT NULL,
    description     text NOT NULL DEFAULT '',
    labels          jsonb NOT NULL DEFAULT '{}'::jsonb,
    archived_at     timestamptz,
    created_by      uuid REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, name)
);
CREATE INDEX idx_agents_workspace ON agents(workspace_id) WHERE archived_at IS NULL;

-- Mutable draft (one row per agent)
CREATE TABLE agent_definitions (
    agent_id        uuid PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    yaml            text NOT NULL,
    api_version     text NOT NULL,
    last_compile    jsonb,                        -- CompileResult of latest compile
    updated_by      uuid REFERENCES users(id),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- Immutable versions (one row per Publish)
CREATE TABLE agent_versions (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id          uuid NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version_id        text NOT NULL,              -- "v_<sha-prefix>"
    yaml              text NOT NULL,
    ir_json           jsonb NOT NULL,             -- canonical IR
    yaml_sha256       text NOT NULL,
    ir_sha256         text NOT NULL,
    signed_card_jwt   text,                        -- A2A signed agent card
    published_by      uuid REFERENCES users(id),
    comment           text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (agent_id, version_id)
);
CREATE INDEX idx_versions_agent ON agent_versions(agent_id, created_at DESC);
CREATE INDEX idx_versions_yaml_sha ON agent_versions(yaml_sha256);

CREATE TABLE agent_deployments (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id        uuid NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    environment     text NOT NULL DEFAULT 'prod',  -- 'staging' | 'prod' | 'draft'
    active_version_id uuid NOT NULL REFERENCES agent_versions(id),
    deployed_at     timestamptz NOT NULL DEFAULT now(),
    deployed_by     uuid REFERENCES users(id),
    UNIQUE (agent_id, environment)
);

-- Codegen artifacts (cached zip references)
CREATE TABLE codegen_artifacts (
    version_id      uuid NOT NULL REFERENCES agent_versions(id) ON DELETE CASCADE,
    backend         text NOT NULL,
    s3_key          text NOT NULL,
    sha256          text NOT NULL,
    size_bytes      bigint NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (version_id, backend)
);

-- ── CREDENTIALS  [TENANT — refs only; values live in Vault/AbstractSecretStore]
CREATE TABLE credential_refs (
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    key             text NOT NULL,                 -- e.g. "openai_api_key"
    description     text NOT NULL DEFAULT '',
    vault_path      text NOT NULL,                 -- "secret/data/workspaces/{ws}/credentials/{key}"
    created_by      uuid REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, key)
);

-- Linkage: which agent versions reference which credentials
CREATE TABLE agent_version_credentials (
    agent_version_id uuid NOT NULL REFERENCES agent_versions(id) ON DELETE CASCADE,
    workspace_id     uuid NOT NULL,
    credential_key   text NOT NULL,
    PRIMARY KEY (agent_version_id, credential_key),
    FOREIGN KEY (workspace_id, credential_key) REFERENCES credential_refs(workspace_id, key)
);

-- ── MCP SERVERS  [TENANT — ws_<id> schema] ───────────────────────────────────
CREATE TABLE mcp_servers (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name            text NOT NULL,
    transport       text NOT NULL CHECK (transport IN ('stdio','streamable_http')),
    command         text,                          -- for stdio: shell command
    url             text,                          -- for http: endpoint URL
    auth_kind       text NOT NULL DEFAULT 'none',  -- 'none' | 'api_key' | 'oauth'
    auth_credential_key text,                      -- ref into credential_refs
    enabled         boolean NOT NULL DEFAULT true,
    created_by      uuid REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, name)
);

CREATE TABLE mcp_tool_catalog (
    mcp_server_id   uuid NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    tool_name       text NOT NULL,
    description     text NOT NULL,
    input_schema    jsonb NOT NULL,
    output_schema   jsonb,
    refreshed_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (mcp_server_id, tool_name)
);

-- ── RUNS (test-runs from studio)  [TENANT — ws_<id> schema] ──────────────────
CREATE TABLE runs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid REFERENCES agents(id),
    agent_version_id uuid REFERENCES agent_versions(id),
    is_draft        boolean NOT NULL DEFAULT true,
    correlation_id  text NOT NULL,
    initiated_by    uuid REFERENCES users(id),
    state           text NOT NULL DEFAULT 'queued', -- 'queued','running','completed','failed','canceled'
    input           jsonb NOT NULL,
    output          jsonb,
    error           jsonb,
    started_at      timestamptz,
    finished_at     timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_runs_ws_created ON runs(workspace_id, created_at DESC);
CREATE INDEX idx_runs_agent      ON runs(agent_id, created_at DESC);

-- Background tasks (task-mode endpoint)
CREATE TABLE runner_tasks (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid NOT NULL REFERENCES agents(id),
    state           text NOT NULL DEFAULT 'submitted',
    callback_url    text,
    input           jsonb NOT NULL,
    output          jsonb,
    error           jsonb,
    submitted_at    timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    expires_at      timestamptz NOT NULL
);
CREATE INDEX idx_runner_tasks_ws ON runner_tasks(workspace_id, submitted_at DESC);
CREATE INDEX idx_runner_tasks_expires ON runner_tasks(expires_at) WHERE state IN ('submitted','running');

-- ── HITL CHECKPOINTS  [TENANT — ws_<id> schema] ──────────────────────────────
CREATE TABLE hitl_checkpoints (
    checkpoint_id   text PRIMARY KEY,
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid NOT NULL REFERENCES agents(id),
    agent_version_id uuid NOT NULL REFERENCES agent_versions(id),
    correlation_id  text NOT NULL,
    node_id         text NOT NULL,
    instruction     text NOT NULL,
    payload         jsonb NOT NULL,
    allowed_actions text[] NOT NULL,
    timeout_action  jsonb NOT NULL,         -- { kind, node?, agent? }
    status          hitl_state_t NOT NULL DEFAULT 'PENDING',
    assigned_user_ids uuid[] NOT NULL DEFAULT '{}',
    assigned_strategy text NOT NULL,
    decision        jsonb,
    decided_by      uuid REFERENCES users(id),
    decided_at      timestamptz,
    callback_url    text NOT NULL,
    expires_at      timestamptz NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_hitl_status_expiry ON hitl_checkpoints(status, expires_at);
CREATE INDEX idx_hitl_workspace_status ON hitl_checkpoints(workspace_id, status);
CREATE INDEX idx_hitl_correlation ON hitl_checkpoints(correlation_id);

-- LangGraph checkpoint state — managed by AsyncPostgresSaver from langgraph
-- See langgraph.checkpoint.postgres for the canonical schema; we install it
-- via alembic migration 0002_langgraph_checkpoints.py which calls
-- AsyncPostgresSaver.setup().

-- ── BUDGET STATE  [TENANT — ws_<id> schema] ──────────────────────────────────
-- Counters live in Redis for hot path; daily roll-up persisted here.
CREATE TABLE budget_daily_rollup (
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid REFERENCES agents(id) ON DELETE CASCADE,   -- NULL = workspace total
    day             date NOT NULL,
    input_tokens    bigint NOT NULL DEFAULT 0,
    output_tokens   bigint NOT NULL DEFAULT 0,
    cost_usd        numeric(12,4) NOT NULL DEFAULT 0,
    PRIMARY KEY (workspace_id, agent_id, day)
);

CREATE TABLE budget_policies (
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid REFERENCES agents(id) ON DELETE CASCADE,
    daily_usd       numeric(12,4),
    per_call_usd    numeric(12,4),
    daily_input_tokens  bigint,
    daily_output_tokens bigint,
    policy          policy_t NOT NULL DEFAULT 'block',
    notify_emails   text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (workspace_id, COALESCE(agent_id, '00000000-0000-0000-0000-000000000000'::uuid))
);

-- ── MEMORY (long-term, vector + episodic + KV pointers)  [TENANT — ws_<id>] ──
-- Vector: pgvector. One table per agent? No — single table with namespace col.
CREATE TABLE memory_vector_chunks (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid REFERENCES agents(id) ON DELETE CASCADE,
    namespace       text NOT NULL,
    embedding       vector(1536),
    content         text NOT NULL,
    metadata        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_memvec_ws_agent_ns ON memory_vector_chunks(workspace_id, agent_id, namespace);
CREATE INDEX idx_memvec_hnsw ON memory_vector_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE memory_episodic (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    agent_id        uuid NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    correlation_id  text NOT NULL,
    role            text NOT NULL,
    content         jsonb NOT NULL,
    metadata        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
)
PARTITION BY RANGE (created_at);
-- Monthly partitions created by a maintenance task; first one:
CREATE TABLE memory_episodic_2026_05 PARTITION OF memory_episodic
    FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');
CREATE INDEX idx_episodic_correlation ON memory_episodic(correlation_id);

-- ── AUDIT LOG  [TENANT — ws_<id> schema; cross-tenant index lives in public]
CREATE TABLE audit_log (
    id              bigserial PRIMARY KEY,
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    actor_user_id   uuid REFERENCES users(id),
    actor_kind      text NOT NULL,                 -- 'user' | 'system' | 'runner' | 'integration'
    action          text NOT NULL,                 -- e.g. "agent.published"
    entity_kind     text NOT NULL,                 -- 'agent' | 'definition' | 'credential' | …
    entity_id       text NOT NULL,
    before          jsonb,
    after           jsonb,
    ip              inet,
    user_agent      text,
    correlation_id  text,
    created_at      timestamptz NOT NULL DEFAULT now()
)
PARTITION BY RANGE (created_at);
CREATE TABLE audit_log_2026_05 PARTITION OF audit_log FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');
CREATE INDEX idx_audit_ws_created ON audit_log(workspace_id, created_at DESC);
CREATE INDEX idx_audit_action     ON audit_log(action);
CREATE INDEX idx_audit_entity     ON audit_log(entity_kind, entity_id);

-- ── REGISTRY  [SHARED — public schema] (runner pods are global) ──────────────
-- (Owned by registry service; lives in same DB or its own — depending on Q.)
CREATE TABLE runner_registrations (
    runner_id       uuid PRIMARY KEY,
    pod_name        text,
    region          region_t NOT NULL,
    plan_tier       text NOT NULL,
    workspace_id    uuid REFERENCES workspaces(id) ON DELETE CASCADE,  -- NULL = shared pool
    advertised_url  text NOT NULL,
    last_heartbeat  timestamptz NOT NULL,
    loaded_agents   jsonb NOT NULL,
    capabilities    jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_runner_workspace ON runner_registrations(workspace_id);
CREATE INDEX idx_runner_region    ON runner_registrations(region);
CREATE INDEX idx_runner_alive     ON runner_registrations(last_heartbeat);

CREATE TABLE agent_card_cache (
    agent_id        uuid PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    workspace_id    uuid NOT NULL,
    card_json       jsonb NOT NULL,
    sig             text,
    refreshed_at    timestamptz NOT NULL,
    runner_id       uuid REFERENCES runner_registrations(runner_id) ON DELETE SET NULL
);

-- ── SCHEMA VERSION  [SHARED — public schema] ────────────────────────────────
CREATE TABLE schema_versions (
    version         text PRIMARY KEY,
    applied_at      timestamptz NOT NULL DEFAULT now()
);
INSERT INTO schema_versions (version) VALUES ('0001_init');

-- ── UPDATED_AT TRIGGER ──────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger AS $$
BEGIN NEW.updated_at = now(); RETURN NEW; END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_workspaces_updated     BEFORE UPDATE ON workspaces        FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_agents_updated         BEFORE UPDATE ON agents            FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_definitions_updated    BEFORE UPDATE ON agent_definitions FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_hitl_updated           BEFORE UPDATE ON hitl_checkpoints  FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- =============================================================================
-- AUTHZ TABLES  [SHARED — public schema]  (Q31, Q32, Q34, Q39 [DECIDED])
-- =============================================================================
-- These tables back the layered RBAC + ABAC + ACL model from `09-security.md`.
-- The `roles` and `role_permissions` tables are the user-facing source of truth;
-- a Postgres trigger (Q32) projects rows into `casbin_rule` so the embedded
-- Casbin enforcer (Q31) can evaluate. Custom workspace-scoped roles (Q39) are
-- supported via `roles.workspace_id` (NULL = built-in / global).
-- =============================================================================

CREATE TABLE roles (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid REFERENCES workspaces(id) ON DELETE CASCADE,  -- NULL = built-in
    name            text NOT NULL,
    description     text,
    is_builtin      boolean NOT NULL DEFAULT false,
    parent_role_id  uuid REFERENCES roles(id) ON DELETE SET NULL,      -- inheritance
    created_by      uuid REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, name)
);
CREATE INDEX idx_roles_workspace ON roles(workspace_id);

CREATE TABLE role_permissions (
    role_id              uuid NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    resource_type        text NOT NULL,
    resource_pattern     text NOT NULL,                  -- 'agent:*' or 'agent:01J...'
    action               text NOT NULL,
    effect               text NOT NULL CHECK (effect IN ('allow','deny')),
    abac_condition       text,                            -- evaluated against ctx
    PRIMARY KEY (role_id, resource_pattern, action, effect)
);

-- Casbin's table — populated by trigger from role_permissions (Q32)
CREATE TABLE casbin_rule (
    id            BIGSERIAL PRIMARY KEY,
    ptype         varchar(8) NOT NULL,
    v0            varchar(255) NOT NULL DEFAULT '',
    v1            varchar(255) NOT NULL DEFAULT '',
    v2            varchar(255) NOT NULL DEFAULT '',
    v3            varchar(255) NOT NULL DEFAULT '',
    v4            varchar(255) NOT NULL DEFAULT '',
    v5            varchar(512) NOT NULL DEFAULT '',
    workspace_id  uuid,                                   -- NULL = global
    created_by    uuid REFERENCES users(id),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_casbin_rule_lookup ON casbin_rule (ptype, v0, v1, v2);
CREATE INDEX idx_casbin_rule_workspace ON casbin_rule (workspace_id);

CREATE TABLE acl_grants (
    id              BIGSERIAL PRIMARY KEY,
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    subject_kind    text NOT NULL,                        -- 'user'|'service'|'role'|'group'
    subject_id      text NOT NULL,
    resource_type   text NOT NULL,
    resource_id     text NOT NULL,
    action          text NOT NULL,                        -- '*' allowed
    effect          text NOT NULL CHECK (effect IN ('allow','deny')),
    reason          text NOT NULL,                        -- mandatory rationale
    expires_at      timestamptz,                          -- ACL TTL (covers Q33)
    created_by      uuid NOT NULL REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_acl_lookup ON acl_grants (workspace_id, subject_id, resource_type, resource_id, action);
CREATE INDEX idx_acl_resource ON acl_grants (resource_type, resource_id);
CREATE INDEX idx_acl_expires ON acl_grants (expires_at) WHERE expires_at IS NOT NULL;

CREATE TABLE abac_policies (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid REFERENCES workspaces(id),       -- NULL = global builtin
    name            text NOT NULL,
    description     text,
    resource_type   text NOT NULL,
    action_pattern  text NOT NULL,
    effect          text NOT NULL CHECK (effect IN ('allow','deny')),
    condition       text NOT NULL,                        -- expression text
    enabled         boolean NOT NULL DEFAULT true,
    created_by      uuid NOT NULL REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- Groups — Q34 [DECIDED] yes in v1 with minimal CRUD
CREATE TABLE groups (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name            text NOT NULL,
    description     text,
    UNIQUE (workspace_id, name)
);

CREATE TABLE group_members (
    group_id        uuid NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);

-- =============================================================================
-- TENANT ONBOARDING TEMPLATE  (run for each new workspace)
-- =============================================================================
-- The application performs the following on workspace creation. The schema name
-- is derived from the workspace UUID (lowercased, hyphens→underscores) prefixed
-- with `ws_`. Example: `ws_01j8k2m_3a9c_4f1d_b220_8ee21cf4571a`.
--
-- The template is stored in:
--   packages/persistence/src/persistence/migrations/templates/tenant_schema.sql.j2
--
-- Pseudo-code application flow:
--
--   schema = "ws_" + workspace_id.lower().replace("-", "_")
--   await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
--   for migration in tenant_migrations:
--       await conn.execute(f'SET LOCAL search_path = "{schema}", public')
--       await migration.upgrade(conn)
--
-- Tenant migrations (sketched here for reference; live in alembic versions/):
-- =============================================================================

-- The full set of [TENANT] tables above (agents, agent_definitions,
-- agent_versions, agent_deployments, codegen_artifacts, credential_refs,
-- agent_version_credentials, mcp_servers, mcp_tool_catalog, runs, runner_tasks,
-- hitl_checkpoints, budget_daily_rollup, budget_policies, memory_vector_chunks,
-- memory_episodic, audit_log) is created INSIDE the workspace's schema by the
-- per-tenant migration runner.

-- =============================================================================
-- DEFENSE-IN-DEPTH RLS  (run inside each ws_<id> schema after table creation)
-- =============================================================================
-- For every [TENANT] table:

-- Example for agents:
--   ALTER TABLE agents ENABLE ROW LEVEL SECURITY;
--   CREATE POLICY workspace_isolation ON agents
--       FOR ALL
--       USING (workspace_id = current_setting('app.current_workspace_id')::uuid)
--       WITH CHECK (workspace_id = current_setting('app.current_workspace_id')::uuid);
-- Repeat the policy creation for every tenant table at migration time.

-- =============================================================================
-- TRIGGER: roles / role_permissions  →  casbin_rule  (Q32 [DECIDED])
-- =============================================================================
-- Sketch only — full implementation in 09-security.md §4.4 + alembic migration.
-- The trigger fires on INSERT / UPDATE / DELETE of role_permissions and
-- maintains the corresponding `casbin_rule` rows where:
--     ptype = 'p'
--     v0    = 'role:' || roles.name
--     v1    = role_permissions.resource_pattern
--     v2    = role_permissions.action
--     v3    = role_permissions.effect
--     v4    = role_permissions.abac_condition (or '')
--     workspace_id = roles.workspace_id
-- A second trigger on `workspace_memberships` maintains the `g` (user → role)
-- rows; a third on `roles.parent_role_id` maintains `g2` (role → role).
--
-- Casbin watcher: a NOTIFY 'authz_policy_changed' is sent at trigger end so
-- live enforcers in studio-api / runner pods invalidate their in-memory cache.
