# 08 — Authorization Management UI (Roles + ACL + ABAC)

> Per the user's mandate, the Studio includes UI surfaces for managing
> the layered authz model from `09-security.md`. This doc specifies the
> screens, the components, the API contracts, and the UX safeguards
> (Simulate, Why?, Effective Permissions) that keep the model usable.

---

## 1. Screen Map

| Path | Audience | Purpose |
|---|---|---|
| `/workspace/{slug}/settings/members` | admin | Invite, remove, set roles for users |
| `/workspace/{slug}/settings/roles` | admin | View built-in roles; create/edit custom roles |
| `/workspace/{slug}/settings/access-control` | admin | List/create/revoke ACL grants |
| `/workspace/{slug}/settings/policies` | admin | Manage ABAC policies |
| `/workspace/{slug}/settings/groups` | admin | Manage user groups |
| `/workspace/{slug}/settings/members/{id}/effective-permissions` | admin, auditor | Read-only "what can this user do" |
| `/workspace/{slug}/settings/audit` | admin, auditor | Browse audit events |
| (modal) "Why?" panel | any | Surfaces the explain trace for any 403 |

---

## 2. Members Screen

### 2.1 List

```
┌──────────────────────────────────────────────────────────────────┐
│  Members (8)                            [+ Invite member]        │
│  ──────────────────────────────────────────────────────────────  │
│  Name           Email          Role         Status      MFA      │
│  ──────────────────────────────────────────────────────────────  │
│  Alice Park    alice@…        owner        active      ✅        │
│  Bob Smith     bob@…          admin        active      ✅        │
│  Carla Diaz    carla@…        developer    active      ✅        │
│  Dan Lopez     dan@…          viewer       invited     —         │
│  …                                                                │
└──────────────────────────────────────────────────────────────────┘
```

Inline actions per row:
- Change role (dropdown).
- View effective permissions.
- Suspend / restore.
- Remove (owner-only; confirmation typing the email).

Filter by role, status, MFA-on/off.

### 2.2 Invite member

Modal:
- Email (required, validated).
- Initial role (defaults to `viewer`).
- Optional groups membership.
- Personal message (sent in the invite email).

Submit → POST `/api/v1/workspace/members`. Mailpit (dev) or SMTP/SES
delivers an email with a signed invite token. Token TTL: 7 days.

### 2.3 Bulk actions

A checkbox column enables bulk role-change, bulk-suspend. Bulk actions
require an admin re-prompt (fresh MFA challenge if > 5 minutes since
last MFA).

---

## 3. Roles Screen

### 3.1 Built-in tab

Read-only cards for `owner`, `admin`, `developer`, `viewer`, `operator`,
`auditor`, `service`. Each card shows:
- Role name + description.
- Inheritance chain (`owner ▸ admin ▸ developer ▸ viewer`).
- Permission grid (resource × action).
- "Members with this role: 4" with link.
- Cells from the matrix in `09-security.md` §8.

### 3.2 Custom tab

CRUD list. Each custom role is editable:

```
┌─────────────────────────────────────────────────────────┐
│  ←  Edit role: support-tier-1                            │
│                                                          │
│  Name:        support-tier-1                             │
│  Description: Read tickets and update statuses.          │
│  Inherits:    [viewer ▼]                                 │
│                                                          │
│  Permissions                                             │
│  ─────────────────────────────────────────────────────   │
│  Resource         Action                  Allow  Deny    │
│  agent            agent:read              ☒     ☐       │
│  agent            agent:invoke            ☒     ☐       │
│  agent            agent:invoke_debug      ☐     ☐       │
│  credential       credential:read_metadata☒     ☐       │
│  …                                                       │
│                                                          │
│  ABAC condition (optional): same_workspace               │
│                                                          │
│  [Save]                       [Simulate as a member]    │
└─────────────────────────────────────────────────────────┘
```

`Simulate as a member` opens the simulation panel pre-filled with this
role.

### 3.3 Components

| Component | Purpose |
|---|---|
| `RoleGrid` | The resource × action checkbox matrix |
| `InheritancePicker` | Multi-select dropdown of parent roles |
| `AbacConditionEditor` | Text field with autocomplete on `same_workspace`, `mfa`, etc. |
| `RoleSimulatePanel` | Embedded simulator |

---

## 4. Access Control (ACL) Screen

Two modes: **By subject** and **By resource**.

### 4.1 By subject

```
┌────────────────────────────────────────────────────────────┐
│  Subject: [Carla Diaz ▼]                       [+ Grant]   │
│  ────────────────────────────────────────────────────────  │
│  Resource           Action            Effect    Expires    │
│  ────────────────────────────────────────────────────────  │
│  agent:01J9XK…      agent:read         allow    —          │
│  credential:01JE…   credential:bind    allow    2026-09-01 │
│  agent:01J9YM…      agent:invoke       deny     —          │
│  ────────────────────────────────────────────────────────  │
│  3 explicit grants/denies                                  │
└────────────────────────────────────────────────────────────┘
```

Click a row → side drawer with full grant detail (reason, who created,
when, full audit trail).

### 4.2 By resource

```
┌────────────────────────────────────────────────────────────┐
│  Resource: agent:01J9XK… (Customer Support v3) [+ Grant]  │
│  ────────────────────────────────────────────────────────  │
│  Subject              Action            Effect             │
│  ────────────────────────────────────────────────────────  │
│  user:Alice Park      *                 allow (owner)      │
│  user:Carla Diaz      agent:read        allow              │
│  user:Dan Lopez       agent:read        allow              │
│  group:contractors    agent:invoke      deny               │
└────────────────────────────────────────────────────────────┘
```

### 4.3 Grant form

```
Subject:    [User ▼] [Carla Diaz ▼]      ← types: user, group, role, service
Resource:   [Agent ▼] [Customer Support ▼]
Action:     [agent:read, agent:invoke ▼]  ← multi-select from verb catalog
Effect:     ( • ) Allow   ( ) Deny
Reason:     [_________________________]   ← required
Expires:    [☐ Never] [____-__-__ __:__]
                                           [Cancel]    [Grant]
```

Submit → POST `/api/v1/acl`. The grant is **audited** and the actor's
MFA must be fresh.

### 4.4 Bulk import / export

A power-user CSV import for bulk grants (auditor + admin only) with a
preview-and-confirm flow.

---

## 5. ABAC Policy Editor

Path: `/workspace/{slug}/settings/policies`

### 5.1 List view

```
┌──────────────────────────────────────────────────────────────┐
│  ABAC policies                              [+ New policy]   │
│  ──────────────────────────────────────────────────────────  │
│  Name                          Effect   Resource   Status    │
│  ──────────────────────────────────────────────────────────  │
│  enforce-workspace-isolation   deny     *          enabled   │
│  export-requires-mfa           deny     credential enabled   │
│  prod-deploy-requires-mfa      deny     agent      enabled   │
│  custom: contractors-no-prod   deny     agent      enabled   │
└──────────────────────────────────────────────────────────────┘
```

Built-in policies (workspace_id NULL) are non-deletable but can be
disabled per workspace.

### 5.2 Form mode (default)

A visual builder:

```
Name:           [contractors-no-prod]
Description:    [Block contractors from prod-tagged agents]

WHEN
  ┌────────────────────────────────────────────────┐
  │  user is in group [contractors ▼]              │
  │  AND                                            │
  │  resource has tag [prod ▼]                      │
  └────────────────────────────────────────────────┘
                                          [+ AND] [+ OR]

THEN
  Effect: ( ) Allow   ( • ) Deny
  Resource type:  [agent ▼]
  Actions:        [* (any)]
                                                [Cancel] [Save]
```

The builder generates the condition expression behind the scenes
(`in_group('contractors') and tagged('prod')`). Switching to Expression
mode shows it directly.

### 5.3 Expression mode

```
Name:        contractors-no-prod
Resource:    agent
Action:      *
Effect:      deny
Condition:   [in_group('contractors') and tagged('prod')      ]
                                                              ↑
                                                   autocomplete
```

The autocomplete lists all available predicates and attributes from
`packages/authz/src/authz/abac/context.py`.

### 5.4 Simulate panel (mandatory before save)

After editing, the user must click "Simulate" before "Save" enables.
The simulate panel:

```
┌─────────────────────────────────────────────────────────────┐
│  Simulate                                                    │
│  ─────────────────────────────────────────────────────────  │
│  As subject:  [user:Carla Diaz ▼] [☒ MFA satisfied]        │
│  On resource: [agent:Customer Support v3 (prod) ▼]          │
│  Doing:       [agent:invoke ▼]                              │
│                                                             │
│  ▶ Run simulation                                           │
│                                                             │
│  ─────────────────────────────────────────────────────────  │
│  Decision: ❌ DENY                                          │
│                                                             │
│  Trace:                                                      │
│   1. ACL lookup: no match                                   │
│   2. RBAC: developer → agent:invoke ALLOW                   │
│   3. ABAC enforce-workspace-isolation: same_workspace ✓     │
│   4. ABAC contractors-no-prod: in_group('contractors')      │
│      AND tagged('prod') = true → DENY                       │
│   5. Composition: explicit DENY → final DENY                 │
└─────────────────────────────────────────────────────────────┘
```

Implemented via `POST /api/v1/authz/simulate`. The panel updates
live as the user edits the policy.

`★ Insight ─────────────────────────────────────`
Forcing simulate-before-save is a UX-level safety net for the most
common failure mode of ABAC: writing a condition that is **logically
correct but semantically wrong** (e.g., "deny if not mfa" applied to
a resource where MFA isn't relevant, locking everyone out). The
mandatory simulate step requires the editor to consciously verify
the policy against at least one example, which catches most mistakes
before they hit production.
`─────────────────────────────────────────────────`

---

## 6. Effective Permissions Inspector

Path: `/workspace/{slug}/settings/members/{user_id}/effective-permissions`

A read-only matrix showing the *effective* permissions for a user across
every resource type:

```
┌──────────────────────────────────────────────────────────────┐
│  Effective permissions: Carla Diaz                           │
│  Filter: [all resources ▼] [all actions ▼] [☐ only denied]  │
│  ──────────────────────────────────────────────────────────  │
│  Resource × Action            Decision   Source              │
│  ──────────────────────────────────────────────────────────  │
│  agent:read                   ✅ allow   role:developer       │
│  agent:write                  ✅ allow   role:developer       │
│  agent:export_bundle          ❌ deny    builtin (admin only) │
│  credential:export            ❌ deny    builtin (owner only) │
│  credential:read_metadata     ✅ allow   role:developer       │
│  agent:invoke (prod-tag)      ❌ deny    abac:contractors-no-prod
│  agent:invoke (any other)     ✅ allow   role:developer       │
│  agent:01J9YM (specific)      ❌ deny    acl:revoke-2026-04-01│
└──────────────────────────────────────────────────────────────┘
```

This view is computed by enumerating the verb catalog and calling
`authorizer.check()` for each (with sample resource attributes). It
runs against a per-user cache to keep the page fast.

---

## 7. The Universal "Why?" Button

Every 403 response in the platform surfaces a toast with a "Why?" link:

```
┌────────────────────────────────────────────────────────────┐
│ ❌  Forbidden                                  [Why?]      │
│     You don't have permission to export this credential.   │
└────────────────────────────────────────────────────────────┘
```

Clicking "Why?" opens the same explain panel as Simulate, pre-filled
with the actual subject/resource/action that produced the 403.

This is implemented by adding `decision.reason` and `decision.matched_rule_ids`
to every 403 body and a small `useExplainTrace(decisionId)` hook.

---

## 8. Audit Viewer

Path: `/workspace/{slug}/settings/audit`

```
┌──────────────────────────────────────────────────────────────┐
│  Audit log                                                   │
│  Filter: [date range] [subject] [action] [decision] [export] │
│  ──────────────────────────────────────────────────────────  │
│  When                Subject       Action          Decision  │
│  ──────────────────────────────────────────────────────────  │
│  2026-05-02 10:14    Carla Diaz   credential:bind  ✅       │
│  2026-05-02 09:51    Bob Smith    role:assign      ✅       │
│  2026-05-02 09:30    Dan Lopez    agent:invoke     ❌ deny  │
│  …                                                           │
└──────────────────────────────────────────────────────────────┘
```

Click a row → JSON detail drawer with the full event payload.

Export button (admin-only) calls `POST /api/v1/audit/export` to schedule
a Parquet export to the workspace's object store. The export itself is
audited.

---

## 9. Components Library (authz-specific)

```
components/authz/
├── RoleGrid.tsx                  ← (resource × action) checkbox matrix
├── InheritancePicker.tsx
├── AbacConditionEditor.tsx        ← form-mode + expression-mode toggle
├── AbacFormBuilder.tsx
├── AbacExpressionField.tsx        ← Monaco-lite with autocomplete
├── SimulatePanel.tsx
├── ExplainTraceView.tsx           ← used by Simulate AND "Why?"
├── AclList.tsx
├── AclGrantForm.tsx
├── PermissionMatrix.tsx           ← used by RoleGrid AND EffectivePermissions
├── EffectivePermissionsTable.tsx
├── AuditTable.tsx
└── PolicySimulator.tsx
```

`ExplainTraceView` is shared between the Simulate panel and the Why?
modal so the trace UI is consistent.

---

## 10. State Management

A dedicated `useAuthzStore`:

```typescript
interface AuthzStore {
  // Cached metadata (fetched once per workspace, kept in sync via /ws/studio events)
  builtinRoles: Role[];
  customRoles: Role[];
  abacPolicies: AbacPolicy[];
  verbCatalog: { resource: string; actions: string[] }[];

  // Mutations
  createRole(role: NewRole): Promise<Role>;
  updateRole(id: string, patch: Partial<Role>): Promise<Role>;
  deleteRole(id: string): Promise<void>;

  createAcl(grant: NewAclGrant): Promise<AclGrant>;
  revokeAcl(id: number): Promise<void>;

  createPolicy(p: NewAbacPolicy): Promise<AbacPolicy>;
  updatePolicy(id: string, patch: Partial<AbacPolicy>): Promise<AbacPolicy>;
  deletePolicy(id: string): Promise<void>;

  // Read-only operations
  simulate(input: SimulateInput): Promise<AuthzDecision & ExplainTrace>;
  effectivePermissions(userId: string): Promise<EffectivePermissions>;
  explain(decisionId: string): Promise<ExplainTrace>;
}
```

The store is hydrated from `/api/v1/roles`, `/api/v1/policies`,
`/api/v1/acl`, and `/api/v1/authz/catalog` on first load. NATS-driven
WebSocket events `authz.policy.changed` invalidate the cache.

---

## 11. UX Safety Net

A small set of patterns we lock into the UI to prevent foot-guns:

- **Simulate-before-save** is **required** for any policy or role edit
  that grants new permissions or changes deny clauses.
- **Confirm typing** is required for: role deletion, ACL deny on `*`,
  member removal.
- **Fresh-MFA prompt** for any state-changing action in `settings/`.
- **One-click rollback** for the last policy/role change (audit-driven —
  the event includes the previous version so we can restore).
- **No "save and apply"** — every change has a confirm step that lists
  exactly what will be added/removed.
- **Color-coded badges** keep `allow`/`deny` immediately visible.

---

## 12. Mobile-friendliness

The settings screens are **secondary surfaces**: they work on tablet but
are not optimized for phone (Phase 1 scope). The bell-icon HITL
notifications and audit viewer are mobile-friendly because they're
high-frequency.
