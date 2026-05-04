# 12 — Deployment

> Concrete, hands-on instructions for getting the platform up in each of
> the four deployment profiles defined in `16-deployment-flexibility-and-providers.md`.
>
> Bottom line: a developer should be able to clone the repo, set
> `BUILDER_PROFILE=local-dev`, run one command, and have a working
> platform on `http://localhost:8080`.

---

## 1. Profile Recap

> **Q1 [DECIDED]:** `self-hosted` is the **v1 GA target**. local-dev is
> fully polished for development. SaaS is Phase 8+. Air-gapped is
> deferred (Q47).

| Profile | Use case | Provisioning | v1? |
|---|---|---|---|
| `local-dev` | Single-laptop dev | `docker compose up` | ✅ |
| `self-hosted` | On-prem, single region — **v1 GA target** | Helm chart on customer Kubernetes | ✅ |
| `saas` | Multi-tenant cloud | Terraform + ArgoCD | Phase 8+ |
| ~~`air-gapped`~~ | ~~No internet, local LLMs only~~ | ~~Helm + image bundle~~ | **deferred** |

---

## 2. Repository Layout for Infra

```
infra/
├── compose/
│   ├── local-dev/
│   │   ├── docker-compose.yml
│   │   ├── .env.example
│   │   └── grafana/
│   │       ├── datasources.yml
│   │       └── dashboards/
│   ├── self-hosted/
│   │   └── docker-compose.yml
│   └── air-gapped/
│       ├── docker-compose.yml
│       └── images/                 ← pre-pulled tarballs for offline install
├── helm/
│   ├── builder/
│   │   ├── Chart.yaml
│   │   ├── values.yaml             ← defaults (self-hosted)
│   │   ├── values-air-gapped.yaml
│   │   ├── values-saas.yaml
│   │   └── templates/
│   │       ├── studio-api/
│   │       ├── runner/
│   │       ├── compiler/
│   │       ├── codegen/
│   │       ├── credential-store/
│   │       ├── registry/
│   │       ├── hitl-gateway/
│   │       ├── telemetry-collector/
│   │       ├── postgres/           ← CloudNativePG operator helm sub-chart
│   │       ├── redis/
│   │       ├── nats/
│   │       ├── minio/
│   │       ├── vault/
│   │       └── ingress.yaml
│   └── observability/              ← Tempo + Loki + Prometheus + Grafana sub-chart
├── terraform/
│   └── saas/
│       ├── main.tf                 ← EKS, RDS, ElastiCache, S3, KMS, WorkOS app
│       ├── variables.tf
│       └── modules/
├── argocd/
│   └── apps/                       ← Application manifests for GitOps
├── otel/
│   ├── collector-local-dev.yaml
│   ├── collector-self-hosted.yaml
│   └── collector-saas.yaml
└── config/
    ├── local-dev.toml              ← non-secret settings
    ├── self-hosted.toml
    ├── air-gapped.toml
    └── saas.toml
```

---

## 3. Profile: `local-dev`

### 3.1 What it brings up

```yaml
# infra/compose/local-dev/docker-compose.yml  (truncated)
version: "3.9"
networks: { builder: {} }
volumes:
  pgdata: {}
  redisdata: {}
  natsdata: {}
  blobs: {}
  secrets: {}

services:
  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: builder
      POSTGRES_PASSWORD: builder
      POSTGRES_DB: builder
    volumes: [ "pgdata:/var/lib/postgresql/data" ]
    networks: [ builder ]
    healthcheck:
      test: [ "CMD", "pg_isready", "-U", "builder" ]
      interval: 5s
      retries: 10

  redis:
    image: redis:7
    volumes: [ "redisdata:/data" ]
    networks: [ builder ]

  nats:
    image: nats:2.10
    command: [ "-js" ]
    volumes: [ "natsdata:/data" ]
    networks: [ builder ]

  mailpit:
    image: axllent/mailpit
    ports: [ "8025:8025" ]    # web UI
    networks: [ builder ]

  # M3 [DECIDED] — OIDC-only auth. Authelia ships in compose by default.
  # Helm chart has values.yaml branches for `auth.backend: keycloak | dex`.
  authelia:
    image: authelia/authelia:4
    volumes:
      - ./authelia:/config
    environment:
      AUTHELIA_LOG_LEVEL: info
      AUTHELIA_SESSION_DOMAIN: localhost
    ports: [ "9091:9091" ]
    depends_on: [ redis ]
    networks: [ builder ]
    # Pre-seeded users_database.yml ships an admin@local user;
    # the password is printed at first boot of studio-api.

  ollama:
    image: ollama/ollama
    profiles: [ "with-ollama" ]
    volumes: [ "${HOME}/.ollama:/root/.ollama" ]
    networks: [ builder ]
    ports: [ "11434:11434" ]

  studio-api:
    image: builder/studio-api:dev
    build: { context: ../../.., dockerfile: services/studio-api/Dockerfile }
    environment:
      BUILDER_PROFILE: local-dev
      BUILDER_DATABASE__URL: postgresql+asyncpg://builder:builder@postgres/builder
      BUILDER_REDIS__URL: redis://redis:6379/0
      BUILDER_NATS__URL: nats://nats:4222
      BUILDER_OBJECT_STORAGE__BACKEND: local_fs
      BUILDER_OBJECT_STORAGE__LOCAL_ROOT: /data/blobs
      BUILDER_SECRETS__BACKEND: file
      BUILDER_SECRETS__FILE_PATH: /data/secrets/store.age
      BUILDER_KMS__BACKEND: local
      BUILDER_KMS__KEY_PATH: /data/secrets/master.age
      # M3 — OIDC-only auth pointing at the local Authelia container.
      BUILDER_AUTH__OIDC_ISSUER: http://authelia:9091
      BUILDER_AUTH__OIDC_CLIENT_ID: builder-studio
      BUILDER_AUTH__OIDC_CLIENT_SECRET: ${OIDC_CLIENT_SECRET:-localdev-secret-change-me}
      BUILDER_AUTH__OIDC_REDIRECT_URI: http://localhost:8080/auth/callback
      BUILDER_EMAIL__SMTP_HOST: mailpit
      BUILDER_EMAIL__SMTP_PORT: "1025"
    volumes:
      - blobs:/data/blobs
      - secrets:/data/secrets
    depends_on: { postgres: { condition: service_healthy }, redis: { condition: service_started }, nats: { condition: service_started } }
    networks: [ builder ]
    ports: [ "8080:8080" ]

  compiler:
    image: builder/compiler:dev
    environment: # similar profile env
    networks: [ builder ]
  codegen:        { image: builder/codegen:dev, ... }
  runner:         { image: builder/runner:dev, ... }
  registry:       { image: builder/registry:dev, ... }
  credential-store: { image: builder/credential-store:dev, ... }
  hitl-gateway:   { image: builder/hitl-gateway:dev, ... }
  telemetry-collector: { image: builder/telemetry-collector:dev, ... }

  studio-frontend:
    image: builder/studio-frontend:dev
    ports: [ "3000:80" ]
    networks: [ builder ]

  grafana:
    image: grafana/grafana:11.0.0
    ports: [ "3001:3000" ]
    volumes:
      - ./grafana/datasources.yml:/etc/grafana/provisioning/datasources/datasources.yml
      - ./grafana/dashboards:/var/lib/grafana/dashboards
    networks: [ builder ]
```

### 3.2 First-run UX

```bash
# Clone, set profile, start
git clone https://github.com/.../builder
cd builder
export BUILDER_PROFILE=local-dev
docker compose -f infra/compose/local-dev/docker-compose.yml up -d

# Wait for migrations
docker compose -f infra/compose/local-dev/docker-compose.yml \
  exec studio-api builder migrate up

# M3 [DECIDED] — OIDC-only auth. The Authelia container ships pre-seeded
# with `admin@local`. The password is printed by studio-api on first
# boot. Look for a line like:
#
#   ╔══════════════════════════════════════════════════════════╗
#   ║ FIRST OWNER PROVISIONED                                  ║
#   ║ email:    admin@local                                    ║
#   ║ password: <printed once>                                 ║
#   ║ login at: http://localhost:8080/login                    ║
#   ╚══════════════════════════════════════════════════════════╝
#
# Or, if you prefer the CLI bootstrap path (Q52):
docker compose -f infra/compose/local-dev/docker-compose.yml \
  exec studio-api builder bootstrap-owner \
    --workspace-name "local-dev" --email me@local
# → prints a one-time URL; opens browser → OIDC flow → workspace owner

# Open the Studio (redirects to Authelia for sign-in)
open http://localhost:3000
```

The `builder` CLI is a thin wrapper that injects the right env and calls
into `studio-api`'s management endpoints. It's installed via `uv tool
install -e ./tools/cli`.

### 3.3 What gets created on disk

```
.builder-data/
├── blobs/           ← local-fs object store
├── secrets/
│   ├── master.age   ← KMS key (generated on first boot)
│   └── store.age    ← encrypted secret store
├── otel/            ← stdout + file exporter targets
└── postgres/        ← (in-volume; not on host)
```

The whole `.builder-data` folder is git-ignored. Removing it = full reset.

---

## 4. Profile: `self-hosted` (Helm)

### 4.1 What's deployed

```
namespace: builder
├── studio-api (Deployment, 2 replicas, HPA on CPU)
├── compiler (Deployment, 2 replicas)
├── codegen (Deployment, 2 replicas)
├── runner (Deployment, multi-tenant; HPA on RPS)
├── credential-store (Deployment, 2 replicas)
├── registry (StatefulSet, 1 replica)
├── hitl-gateway (Deployment, 2 replicas)
├── telemetry-collector (DaemonSet)
├── postgres (CloudNativePG cluster, 3 replicas)
├── redis (StatefulSet, with sentinel for HA)
├── nats (StatefulSet, JetStream cluster, 3 replicas)
├── minio (StatefulSet, 4 replicas, distributed mode)
├── vault (StatefulSet, 3 replicas, raft storage)
├── tempo (StatefulSet)
├── loki (StatefulSet)
├── prometheus (StatefulSet)
└── grafana (Deployment)
```

### 4.2 Helm values overview

```yaml
# infra/helm/builder/values.yaml (excerpt)
global:
  domain: builder.example.com
  profile: self-hosted
  region: us
  image:
    registry: ghcr.io/builder
    tag: 1.0.0
  storageClass: gp3
  ingress:
    className: nginx
    tls:
      enabled: true
      certManager: { issuer: letsencrypt-prod }

postgres:
  enabled: true
  cluster:
    instances: 3
    storage: { size: 100Gi, storageClass: gp3 }
    postgresql:
      parameters:
        max_connections: "300"
    extensions: [ "pgvector" ]
  resources: { requests: { cpu: 1, memory: 4Gi } }

redis:
  enabled: true
  architecture: replication
  sentinel: { enabled: true }

nats:
  enabled: true
  jetstream: { enabled: true, cluster: { enabled: true, size: 3 } }

minio:
  enabled: true
  mode: distributed
  replicas: 4

vault:
  enabled: true
  ha: { enabled: true, replicas: 3, raft: { enabled: true } }
  injector: { enabled: false }

studioApi:
  replicas: 2
  resources: { requests: { cpu: 500m, memory: 512Mi } }
  hpa: { enabled: true, minReplicas: 2, maxReplicas: 10, targetCPU: 70 }
  env:
    # M3 — OIDC issuer points at whichever IdP variant is enabled below.
    # The platform code is identical regardless of IdP choice.
    BUILDER_AUTH__OIDC_ISSUER: ${global.auth.issuer}
    BUILDER_AUTH__OIDC_CLIENT_ID: builder-platform
    BUILDER_OBJECT_STORAGE__BACKEND: minio
    BUILDER_SECRETS__BACKEND: vault
    BUILDER_KMS__BACKEND: vault_transit

# ── IdP backend choice (Q51 [DECIDED]) ───────────────────────────────
# Exactly one of {authelia, keycloak, dex} is enabled per install.
# Operators may also leave all three disabled and point at an external
# IdP (Auth0, Okta, Azure AD, etc.) by setting global.auth.issuer.
auth:
  backend: authelia                      # 'authelia' | 'keycloak' | 'dex' | 'external'

authelia:
  enabled: true
  replicas: 2
  storage: { storageClass: gp3, size: 5Gi }
  ingress: { enabled: true, host: auth.builder.example.com }

keycloak:
  enabled: false
  replicas: 2
  realm: builder
  storage: { storageClass: gp3, size: 20Gi }

dex:
  enabled: false
  replicas: 2
  upstreamConnectors: []                 # configure GitHub / Google / SAML

runner:
  replicas: 4
  hpa: { enabled: true, minReplicas: 4, maxReplicas: 50, targetCPU: 70 }
  resources: { requests: { cpu: 1, memory: 2Gi } }
  podAntiAffinity: preferred

observability:
  tempo: { enabled: true, persistence: { size: 200Gi } }
  loki: { enabled: true, persistence: { size: 200Gi } }
  prometheus: { enabled: true, persistence: { size: 100Gi } }
  grafana:
    enabled: true
    sso: { enabled: true, oidc: { issuer: ${global.auth.oidc.issuer} } }
```

### 4.3 Install

```bash
helm repo add builder https://helm.builder.example.com
helm install builder builder/builder \
  -n builder --create-namespace \
  -f my-overrides.yaml \
  --version 1.0.0
```

A post-install Job runs `builder migrate up`.

### 4.4 Day-2 ops

| Operation | How |
|---|---|
| Upgrade | `helm upgrade builder builder/builder --version 1.1.0` |
| Backup | `velero backup create builder-$(date +%F)` |
| Rotate Vault unseal keys | `kubectl exec vault-0 -- vault operator rekey ...` |
| Add an LLM provider | edit `values.yaml` → upgrade |
| Scale runners | `helm upgrade ... --set runner.replicas=8` (or HPA does it automatically) |

---

## 5. ~~Profile: `air-gapped`~~ — **DEFERRED (Q47)**

Air-gapped is **not in v1**. Future versions will ship *connectors only*:
the user configures whatever LLM endpoints they have (Ollama, vLLM,
LiteLLM proxy, OpenAI-compatible), and the platform never bundles model
files. This eliminates the air-gapped image-bundle problem entirely;
**BYO LLM endpoint** is the model going forward.

When air-gapped support is revisited, it will be a *thin* extension of
the self-hosted profile: Helm values that disable any cloud-LLM provider
registrations. No bundled models, no special bundle structure.

---

## 6. Profile: `saas`

### 6.1 Topology

```
                                     ┌────────────────────────┐
                                     │   CloudFront / Edge     │
                                     │  (TLS, geo, WAF)        │
                                     └──────────┬─────────────┘
                                                │
                                     ┌──────────▼─────────────┐
                                     │   AWS ALB Ingress       │
                                     └──┬───────┬──────────┬───┘
                                        │       │          │
                          ┌─────────────▼──┐ ┌──▼────┐ ┌───▼──────┐
                          │ studio-api    │ │runner │ │ hitl-gw  │
                          │ (EKS, 4 pods) │ │(40+)  │ │ (4)      │
                          └────┬──────────┘ └──┬────┘ └────┬─────┘
                               │                │           │
            ┌──────────────────┴────────────────┴───────────┴──┐
            │                NATS JetStream cluster              │
            └────────────────────────────────────────────────────┘
                  │             │              │              │
            ┌─────▼─────┐ ┌─────▼────┐ ┌───────▼────┐ ┌───────▼────┐
            │  RDS PG   │ │ ElastiC. │ │   Vault     │ │    S3      │
            │ Multi-AZ  │ │  Redis   │ │  HA on EKS  │ │            │
            │ pgvector  │ │ Sentinel │ │ Auto-unseal │ │            │
            └───────────┘ └──────────┘ │  via AWS KMS│ └────────────┘
                                       └─────────────┘
                                                │
                                       ┌────────▼─────────┐
                                       │  AWS KMS (CMK)   │
                                       └──────────────────┘
```

### 6.2 Terraform modules

```hcl
# infra/terraform/saas/main.tf
module "vpc"           { source = "./modules/vpc" ... }
module "eks"           { source = "./modules/eks" ... }
module "rds_postgres"  { source = "./modules/rds-postgres" version = "16.x" ; pgvector = true ... }
module "elasticache"   { source = "./modules/elasticache-redis" ... }
module "s3"            { source = "./modules/s3" buckets = ["builder-blobs", "builder-datasets", "builder-audit"] ... }
module "kms"           { source = "./modules/kms" key_aliases = ["builder/master", "builder/audit"] ... }
module "iam_workload"  { source = "./modules/iam-workload-identity" ... }
module "external_dns"  { source = "./modules/external-dns" ... }
module "argocd"        { source = "./modules/argocd" ... }
```

### 6.3 GitOps

- Application manifests live in `infra/argocd/apps/`.
- ArgoCD watches the `main` branch for image-tag changes and rolls forward.
- Production deploys use a **two-phase** strategy: canary (5% traffic),
  bake for 1 hour, then promote.

### 6.4 Multi-region (future)

- Postgres: cross-region read replicas for the studio-api; write traffic
  stays in the home region.
- Object storage: cross-region replication for datasets.
- Routing: edge routes user to the nearest control-plane region; runner
  pods stay in the workspace's home region.

---

## 7. Configuration Loading

For all profiles, configuration follows the layering from
`16-deployment-flexibility-and-providers.md` §5:

1. Defaults baked into the Pydantic models.
2. `infra/config/{profile}.toml` (committed; non-secret).
3. Environment variables (highest priority; secrets here).

In Kubernetes, the profile TOML is a `ConfigMap`; secrets come from
Vault via the External Secrets Operator (or directly via `vault agent
inject` annotations).

---

## 8. Database Migrations — **Schema-per-tenant aware (Q21-bis)**

- Tool: **Alembic** (sqlalchemy-async branch).
- Two migration trees:
  - `packages/persistence/migrations/versions/shared/` — applied once to
    the `public` schema (workspaces, users, casbin_rule, billing, etc.).
  - `packages/persistence/migrations/versions/tenant/` — applied to
    every `ws_*` schema. The runner iterates
    `pg_catalog.pg_namespace WHERE nspname LIKE 'ws\_%'` and runs the
    migration with `op.execute("SET LOCAL search_path = ws_<id>, public")`.
- Naming: `{yyyymmdd}_{slug}.py` (e.g., `20260502_initial_schema.py`).
- Every migration must:
  - Be reversible (`upgrade()` and `downgrade()` both implemented).
  - Pass against a real Postgres in CI (`testcontainers`) — including a
    multi-tenant test fixture with at least 3 `ws_*` schemas.
  - Include a `DESIGN:` block if it does anything beyond `CREATE TABLE` /
    `ALTER TABLE` / `INSERT` (e.g., backfills, RLS policies, triggers).
  - Live in the right tree (shared vs tenant).

```bash
# Local — apply both shared and tenant migrations
builder migrate up

# Equivalent low-level commands:
alembic -c packages/persistence/alembic.ini -x scope=shared upgrade head
alembic -c packages/persistence/alembic.ini -x scope=tenant upgrade head

# Tenant onboarding — creates ws_<id> schema and runs all tenant migrations into it
builder workspace provision --workspace-id ws_01j8k2m...

# CI runs all migrations both directions, against multi-tenant fixture
```

### 8.1 Tenant onboarding hook

When `POST /api/v1/workspaces` succeeds, a Celery task runs:

```python
async def provision_workspace_schema(workspace_id: str) -> None:
    schema = f"ws_{_safe_id(workspace_id)}"
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        # Run every "tenant" migration into the new schema.
        await _run_tenant_migrations(conn, schema)
        # RLS policies are part of the migrations themselves.
```

This is idempotent — re-running it on an existing schema is a no-op.

### 8.1 Zero-downtime migrations

For SaaS, breaking schema changes follow the **expand-migrate-contract**
pattern across releases:
1. Release N: add new column, write to both.
2. Backfill job populates the new column for existing rows.
3. Release N+1: read from new column.
4. Release N+2: drop old column.

---

## 9. Image Building

```dockerfile
# services/studio-api/Dockerfile
FROM python:3.12-slim AS builder
WORKDIR /app
RUN pip install uv
COPY pyproject.toml uv.lock ./
COPY packages/ packages/
COPY services/studio-api/ services/studio-api/
RUN uv sync --frozen --no-dev

FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /app /app
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')"
CMD ["uvicorn", "studio_api.main:app", "--host", "0.0.0.0", "--port", "8080"]
```

Each service has its own Dockerfile; CI builds and pushes to GHCR.
SBOMs (`syft packages dir:/app -o spdx-json`) are generated and signed
with `cosign` for the SaaS bundle.

---

## 10. Observability Bootstrap

The observability stack itself ships with the platform but is optional in
local-dev:

```bash
# Local dev — minimal
BUILDER_OBSERVABILITY__EXPORTER=stdout

# Self-hosted — full
helm install observability ./infra/helm/observability -n observability \
  --create-namespace
```

For SaaS, observability is a separate Helm release in its own namespace
to allow independent scaling and upgrades.

---

## 11. Health Checks & Readiness

Every service exposes:

- `/health` — process liveness; returns 200 always.
- `/ready` — readiness; returns 200 only when:
  - DB pool reachable.
  - NATS connection alive.
  - All `@PostConstruct` hooks completed.
  - Vault (if configured) reachable.
- `/version` — git sha, build time, profile.

Kubernetes probes:

```yaml
readinessProbe:
  httpGet: { path: /ready, port: 8080 }
  initialDelaySeconds: 5
  periodSeconds: 5
  failureThreshold: 3
livenessProbe:
  httpGet: { path: /health, port: 8080 }
  initialDelaySeconds: 30
  periodSeconds: 30
```

---

## 12. Backup & DR

| Component | Backup strategy | RPO | RTO |
|---|---|---|---|
| Postgres | Daily full + 5-min WAL ship to object store | 5 min | 15 min |
| Vault | Hourly snapshot + KMS-encrypted to object store | 1 h | 30 min |
| Object store | Daily replication to a separate bucket (cross-region in SaaS) | 24 h | 1 h |
| NATS | JetStream replicas (3); messages durable | 0 | <1 min |
| Redis | RDB + AOF | 5 min | 5 min |

A weekly DR drill validates the full restore path.

---

## 13. Operations Runbooks

These ship alongside the Helm chart in `infra/helm/builder/runbooks/`:

| Runbook | When |
|---|---|
| `01-fresh-install.md` | First-time install |
| `02-upgrade.md` | Helm upgrade |
| `03-restore-from-backup.md` | DR drill |
| `04-rotate-jwt-key.md` | JWT signing key rotation |
| `05-rotate-credential-vault-key.md` | Vault transit key rotation |
| `06-investigate-budget-alert.md` | Budget breach response |
| `07-handle-hitl-stuck.md` | Stuck HITL backlog |
| `08-add-llm-provider.md` | Onboard a new LLM vendor |
| `09-incident-response.md` | Security incident |
| `10-decommission-workspace.md` | Workspace deletion (incl. dataset purge) |

Each runbook is markdown with a strict structure: Symptoms → Diagnosis →
Resolution → Post-incident actions.

---

## 14. Cheat Sheet

| Task | Command |
|---|---|
| Bring up local-dev | `docker compose -f infra/compose/local-dev/docker-compose.yml up -d` |
| Tail logs | `docker compose logs -f studio-api runner` |
| Shell into studio-api | `docker compose exec studio-api bash` |
| Run migrations | `docker compose exec studio-api builder migrate up` |
| Seed admin user | `docker compose exec studio-api builder users create ...` |
| Reset everything | `docker compose down -v && rm -rf .builder-data` |
| Helm install (self-hosted) | `helm install builder builder/builder -f my-overrides.yaml` |
| Terraform plan (saas) | `cd infra/terraform/saas && terraform plan` |
| Trigger migration in k8s | `kubectl create job --from=cronjob/migrate migrate-now` |
