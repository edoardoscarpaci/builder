# 08 — Frontend / Studio Overview

> The Studio is the user-facing application: visual builder, credential
> manager, MCP server catalog, agent test panel, observability views,
> and the authorization management UI from `09-security.md`.

---

## 1. Stack

| Concern | Tool | Why |
|---|---|---|
| Build | Vite + Rollup | Fast HMR; small prod bundles |
| UI framework | React 18 + TypeScript 5 | Ecosystem, hiring, xyflow target |
| Canvas | `@xyflow/react` (formerly React Flow) | Best-in-class node editor |
| State | Zustand | Lightweight; per-store granularity for canvas vs auth vs admin |
| UI primitives | shadcn/ui (Radix + Tailwind) | Headless, themable, accessible |
| Styling | Tailwind 4 (oxide engine) | Utility-first; tree-shakable |
| Forms | React Hook Form + Zod | Schema-first validation, mirrors backend Pydantic types |
| Routing | TanStack Router | Type-safe routes; nested routing for the dashboard |
| Data fetching | TanStack Query | Cache + retry + optimistic updates |
| Code editor | Monaco | YAML preview, generated-code preview |
| Real-time | native WebSocket + EventSource | One implementation per channel |
| i18n | `lingui` | Type-safe message catalogs |
| Testing | Vitest (unit), Playwright (E2E) | Fast unit; reliable browser |

The frontend lives at `frontend/studio/` (per `02-monorepo-layout.md`).
A separate `frontend/agent-runtime-ui/` may exist for any embedded UI an
agent-as-chatbot exposes (deferred).

---

## 2. Top-level Routes

```
/                                  → /workspace/{slug}/agents (after login)
/login                             → login form (LocalAuth) or OIDC redirect
/signup                            → invite acceptance / first-owner signup
/auth/callback                     → OAuth callback handler

/workspace                         → workspace switcher
/workspace/{slug}                  → workspace home / overview
/workspace/{slug}/agents
/workspace/{slug}/agents/{id}
/workspace/{slug}/agents/{id}/edit            ← canvas
/workspace/{slug}/agents/{id}/test            ← Test panel
/workspace/{slug}/agents/{id}/deployments
/workspace/{slug}/agents/{id}/observability
/workspace/{slug}/credentials
/workspace/{slug}/mcp-servers
/workspace/{slug}/audit
/workspace/{slug}/settings
/workspace/{slug}/settings/members
/workspace/{slug}/settings/roles
/workspace/{slug}/settings/access-control     ← ACL screen
/workspace/{slug}/settings/policies           ← ABAC screen
/workspace/{slug}/settings/budgets
/workspace/{slug}/settings/profile-info       ← which deployment profile, etc.

/admin                              → workspace owner-level admin (billing, plan)
/admin/billing                      ← SaaS only
/admin/integrations
```

---

## 3. Layout Architecture

```
<RootProviders>
  <ThemeProvider>
    <I18nProvider>
      <QueryClientProvider>
        <RouterProvider>
          <AppShell>
            <TopBar />              ← workspace switcher, user menu, bell
            <SideNav />             ← context-aware nav per route group
            <Outlet />              ← the active page
          </AppShell>
        </RouterProvider>
      </QueryClientProvider>
    </I18nProvider>
  </ThemeProvider>
</RootProviders>
```

`AppShell` reads the active route to decide which `SideNav` flavour to
render (workspace nav, settings nav, agent nav).

---

## 4. State Management

Zustand stores per concern (no global mega-store):

| Store | Owns |
|---|---|
| `useAuthStore` | current user, JWT (in memory only — not persisted), current workspace, roles |
| `useCanvasStore` | xyflow nodes/edges, selection, dirty state, undo stack |
| `useNotificationsStore` | bell-icon notifications (HITL, budget alerts, mentions) |
| `useTestPanelStore` | active session id, message history, step-mode state |
| `useSettingsStore` | workspace settings (cached) |

State that lives on the server (agents, credentials, etc.) is owned by
TanStack Query; we never duplicate it into Zustand.

---

## 5. API Client

A single typed client `src/api/client.ts` wraps `fetch` with:
- Auth header injection (from `useAuthStore`).
- 401 → trigger refresh-token flow → retry.
- 403 → toast with `decision.reason` and a "Why?" link to the explain
  page.
- 429 → exponential backoff with the `Retry-After` header.

Types are generated from the OpenAPI spec each service publishes:

```bash
# In CI
pnpm --filter studio openapi-typescript \
  http://studio-api:8080/openapi.json \
  -o src/api/types.gen.ts
```

The OpenAPI types feed Zod schemas via `openapi-zod`, which in turn feed
React Hook Form. One source of truth for shapes.

---

## 6. Real-Time Channels

| Channel | Transport | Purpose |
|---|---|---|
| `/ws/studio` | WebSocket | Per-user notifications: HITL pending, budget alerts, agent state changes |
| `/ws/canvas/{agent_id}` | WebSocket (v1.1) | Multiplayer editing (deferred) |
| `/v1/chat/completions` | SSE | Streaming chatbot responses (matches OpenAI compat) |
| `/api/v1/agents/{id}/test/stream` | SSE | Test panel live trace events |

Each WebSocket auto-reconnects with exponential backoff; the connection
attaches a JWT so the server can authenticate every event.

---

## 7. Theming + Accessibility

- Light + dark themes via Tailwind dark-mode + a theme provider.
- All interactive elements WCAG AA compliant; Radix primitives give us
  this for free.
- Keyboard navigation for the canvas (arrow keys to select, Tab to
  cycle, Enter to open config panel).

---

## 8. Component Library Conventions

```
frontend/studio/src/
├── components/
│   ├── ui/                ← shadcn primitives (auto-generated, edited only by ui-cli)
│   ├── canvas/            ← node renderers, edge renderers, validation overlay
│   ├── auth/              ← login form, signup wizard, MFA prompt
│   ├── authz/             ← role grid, ACL grant form, ABAC simulate panel
│   ├── credentials/       ← list, edit, export-bundle modal
│   ├── mcp/               ← server list, tool browser, status badges
│   ├── observability/     ← spend gauge, latency chart, trace embed
│   ├── test-panel/        ← chat UI, step-mode controls, replay button
│   └── shell/             ← TopBar, SideNav, AppShell
├── pages/                  ← route components
├── api/                    ← generated types + thin wrappers
├── stores/                 ← Zustand stores
├── hooks/                  ← reusable hooks (useDebounce, useWebSocket, etc.)
├── lib/                    ← pure helpers (date, color, hash)
└── routes.tsx              ← TanStack Router config
```

Each canvas node type has its own renderer `components/canvas/nodes/<Type>Node.tsx`
and matching config panel `components/canvas/panels/<Type>Panel.tsx`.

---

## 9. Performance Budget

| Metric | Target |
|---|---|
| First contentful paint | < 1.5 s on cable |
| TTI on canvas page | < 3 s with 100 nodes |
| Bundle size (gzipped) | < 600 kB initial; rest code-split |
| Memory at 500 nodes | < 200 MB |
| 60 fps pan/zoom on canvas with 200 nodes | required |

xyflow handles virtualization for large graphs; we lazy-load Monaco and
the trace explorer.

---

## 10. Build & Deployment

```
docker build -f frontend/studio/Dockerfile .
```

The Dockerfile is two-stage: Node build → nginx serve. The nginx image
is configured to:
- Proxy `/api/*` to studio-api (in dev compose).
- Serve `index.html` as a fallback for client-side routing.
- Set `Cache-Control: immutable` on hashed assets.

In SaaS, the build is uploaded to S3 + CloudFront; `index.html` itself
is no-cache.
