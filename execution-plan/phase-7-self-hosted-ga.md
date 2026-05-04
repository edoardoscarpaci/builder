# Phase 7 — Self-Hosted GA + Helm Chart  ⭐ **v1 LAUNCH MILESTONE**

**Status:** SKELETON — refine before sprint pull.

**Goal:** the platform is installable on customer Kubernetes clusters
via the Helm chart with all infra dependencies (Postgres, MinIO, Vault,
NATS, Tempo, Loki, Prometheus, Grafana) bundled or wired as subcharts.

**This phase is the v1 GA milestone per Q1.**

**Duration target:** 8 weeks.

---

## Section A — Helm chart breadth

### P7-001 — Add CloudNativePG subchart with HA + backup

**Size:** L | **Labels:** helm, db

- [ ] Postgres deployed via CloudNativePG operator.
- [ ] HA: 1 primary + 2 replicas.
- [ ] Backup to S3-compatible storage (MinIO by default).

### P7-002 — Add MinIO subchart for object storage

**Size:** M | **Labels:** helm, infra

- [ ] MinIO deployed in distributed mode.
- [ ] Buckets pre-provisioned (bundles, audit-archive, etc.).
- [ ] Helm value to swap to external S3.

### P7-003 — Add Vault subchart for secrets

**Size:** L | **Labels:** helm, security

- [ ] Vault in HA mode (Raft).
- [ ] Auto-unseal via cloud KMS (configurable; manual in air-gapped fallback).
- [ ] Initial bootstrap script provided.

### P7-004 — Add NATS JetStream subchart

**Size:** M | **Labels:** helm, infra

- [ ] NATS cluster (3 nodes) with JetStream.
- [ ] Streams pre-provisioned per topic catalog.
- [ ] Authentication: tokens issued via Vault.

### P7-005 — Add Tempo + Loki + Prometheus + Grafana subcharts

**Size:** L | **Labels:** helm, observability

- [ ] All 4 deployed as subcharts.
- [ ] Provisioned dashboards land in Grafana on first install.
- [ ] Retention policies set: 7d traces, 14d logs, 30d metrics.

---

## Section B — Profile-aware loaders

### P7-006 — Verify all profile-aware providers work in self-hosted

**Size:** M | **Labels:** helm, backend

- [ ] Vault provider for secrets verified.
- [ ] MinIO provider for object storage verified.
- [ ] CloudNativePG for persistence verified.
- [ ] All providers swappable to externally-hosted equivalents via
  values.

### P7-007 — Add cluster-resource limits + HPA + PDB defaults

**Size:** M | **Labels:** helm, infra

- [ ] All deployments have requests/limits.
- [ ] HPA on studio-api + runner.
- [ ] PDB ensures availability during node drain.

### P7-008 — Add NetworkPolicies (zero-trust between services)

**Size:** L | **Labels:** helm, security

- [ ] Default: deny all.
- [ ] Allow only documented service-to-service paths.
- [ ] Verified by a NetworkPolicy conformance test.

---

## Section C — Operations + runbooks

### P7-009 — Backup + restore runbooks (Postgres + MinIO + Vault)

**Size:** L | **Labels:** docs, infra

- [ ] Daily backup automation tested.
- [ ] Restore drill runs in staging within RTO < 1h.
- [ ] Runbook checked in to `docs/runbooks/`.

### P7-010 — Upgrade runbook (chart → next version)

**Size:** M | **Labels:** docs, infra

- [ ] Documented blue/green or rolling upgrade procedure.
- [ ] Database migration ordering called out.
- [ ] Rollback documented.

### P7-011 — DR drill (full cluster loss → restore from backup)

**Size:** L | **Labels:** test, infra

- [ ] Restore drill in a fresh cluster.
- [ ] All workspace data recovered.
- [ ] Acceptance: < 4h from cluster-creation to first agent run.

---

## Section D — 30-day soak

### P7-012 — Run 30-day soak test on staging cluster with realistic load

**Size:** XL → split into setup + monitoring + reporting | **Labels:** test, observability

- [ ] Staging cluster runs for 30 days.
- [ ] Realistic load (mix of compile/deploy/run/admin actions).
- [ ] Zero unhandled exceptions; all SLOs met.
- [ ] Memory growth < 10 % over 30 days per service.

---

## Phase 7 acceptance gate (v1 GA)

- [ ] All P7 stories `Done`.
- [ ] Fresh installs on AWS EKS, GCP GKE, on-prem K3s, on-prem
  vanilla k8s all reach green state.
- [ ] Restore drill documented + executed.
- [ ] 30-day soak passes.
- [ ] Helm chart published to a public OCI registry as `builder@1.0.0`.
- [ ] Three reference customers running self-hosted in production
  (or designated dogfood environments).

> When all boxes ticked, **the v1 GA release is shipped.** Tag the
> repo `v1.0.0`, publish images, announce.
