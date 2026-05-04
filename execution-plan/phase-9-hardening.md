# Phase 9 — Hardening & v1 GA Polish

**Status:** SKELETON — refine before sprint pull.

**Goal:** post-Phase-7 polish for the v1 self-hosted GA — performance,
security, documentation, dogfood. This is the final pass before
declaring `builder@1.0.0`.

**Duration target:** 6 weeks.

> Per Q1 in `architecture/15-open-questions.md`, **v1 GA is the
> self-hosted profile** (Phase 7 + Phase 9). SaaS (Phase 8) is
> post-v1.

---

## Section A — Performance

### P9-001 — Locust load scenarios per service

**Size:** L | **Labels:** test, observability

- [ ] One scenario per service: studio-api, compiler, codegen,
  runner, hitl-gateway.
- [ ] Each scenario captures p50/p95/p99 + error rate.
- [ ] Baselines checked in to `tools/baselines/`.

### P9-002 — SLO targets + nightly perf job

**Size:** M | **Labels:** observability

- [ ] SLO doc lists targets per endpoint.
- [ ] Nightly job runs scenarios + diffs against baseline.
- [ ] Regressions trigger a GitHub issue.

### P9-003 — Profile hot paths + remediate top 3 bottlenecks

**Size:** L | **Labels:** observability, backend

- [ ] py-spy or scalene reports for compiler, codegen, runner.
- [ ] Top 3 bottlenecks identified + fixed.
- [ ] Improvements measured in baseline diff.

---

## Section B — Security

### P9-004 — Independent pen test on staging cluster + remediation

**Size:** XL | **Labels:** security

- [ ] Engagement scoped + external firm engaged.
- [ ] All Critical + High findings fixed.
- [ ] Mediums tracked.

### P9-005 — Threat model review

**Size:** M | **Labels:** security, docs

- [ ] STRIDE-style review of all auth + authz + IPC paths.
- [ ] Findings folded into `architecture/09-security.md`.

### P9-006 — Dependency vulnerability scan + auto-update policy

**Size:** S | **Labels:** security, infra

- [ ] Trivy / Snyk integrated in CI.
- [ ] Critical vulnerabilities block merge.
- [ ] Renovate auto-bumps non-breaking deps.

---

## Section C — Documentation

### P9-007 — Deployment guides (AWS / GCP / on-prem)

**Size:** L | **Labels:** docs

- [ ] One guide per platform with step-by-step + screenshots.
- [ ] Tested by a non-engineer reading from scratch.

### P9-008 — Runbooks for common operational scenarios

**Size:** M | **Labels:** docs

- [ ] Service-down troubleshooting.
- [ ] DB failover.
- [ ] Vault unseal.
- [ ] Disk-full recovery.

### P9-009 — Public docs site (mkdocs/docusaurus) deployed

**Size:** M | **Labels:** docs, infra

- [ ] Site live at a public URL.
- [ ] Search works.
- [ ] Docs pulled from `docs/` on push to main.

---

## Section D — GDPR + dogfood

### P9-010 — GDPR alignment audit (DSAR, purge, residency)

**Size:** L | **Labels:** compliance

- [ ] DSAR support tested end-to-end.
- [ ] Dataset purge tools verified.
- [ ] Data-residency tagging fully wired.

### P9-011 — 30-day dogfood with 3 reference customers

**Size:** XL | **Labels:** dogfood

- [ ] 3 customers running in production.
- [ ] Weekly check-ins.
- [ ] All blocker issues resolved before declaring GA.

---

## Phase 9 acceptance gate (v1 GA shipped)

- [ ] All P9 stories `Done`.
- [ ] `builder@1.0.0` Helm chart published.
- [ ] All Docker images tagged with `1.0.0`.
- [ ] Public docs site live.
- [ ] 3 reference customers in production.
- [ ] Pen test report green.
- [ ] CHANGELOG-1.0.0 published.

> When all boxes ticked, **declare v1.0.0 GA** and start refining
> [`backlog-icebox.md`](./backlog-icebox.md) for v1.1 planning.
