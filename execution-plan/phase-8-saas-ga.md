# Phase 8 — SaaS GA  (post-v1)

**Status:** SKELETON — post-v1, refine before sprint pull.

**Goal:** public SaaS launch on top of the proven self-hosted core.
Multi-tenant, billed, SOC2-ready posture.

**Duration target:** 10 weeks.

---

## Section A — Cloud infra

### P8-001 — Terraform module for AWS (EKS, RDS, ElastiCache, S3, KMS)

**Size:** L | **Labels:** infra, cloud

- [ ] Module deploys a complete environment idempotently.
- [ ] Per-environment workspaces (dev / staging / prod).
- [ ] Cost tagging enforced.

### P8-002 — Multi-AZ deployment with auto-failover

**Size:** L | **Labels:** infra, cloud

- [ ] 3 AZs minimum.
- [ ] AZ failure does not break running agents (≤ 30s blip).
- [ ] Demonstrated via chaos test.

### P8-003 — CDN for Studio frontend (CloudFront/Cloudflare)

**Size:** M | **Labels:** infra, frontend

- [ ] Static assets served via CDN.
- [ ] Cache invalidation on deploy.
- [ ] p95 page load < 1s in 3 regions.

---

## Section B — Identity for SaaS

### P8-004 — WorkOS integration for B2B SSO/SAML/SCIM

**Size:** XL → split per protocol | **Labels:** auth, backend

- [ ] WorkOS OIDC backend works behind the existing OidcAuthProvider.
- [ ] SAML federation works.
- [ ] SCIM user provisioning syncs.

### P8-005 — Implement domain-binding (workspace → DNS-verified domain)

**Size:** M | **Labels:** auth, backend

- [ ] Workspace owner adds a domain.
- [ ] DNS TXT record verifies ownership.
- [ ] Users from that domain JIT-provisioned to the workspace.

---

## Section C — Billing

### P8-006 — Implement Stripe billing integration

**Size:** L | **Labels:** backend, billing

- [ ] Plan creation in Stripe.
- [ ] Subscription lifecycle: trial → active → past_due → canceled.
- [ ] Webhook handler updates platform state.

### P8-007 — Implement usage-metering pipeline (token + tool + storage)

**Size:** L | **Labels:** backend, billing, observability

- [ ] Per-call cost recorded via TelemetryInterceptor.
- [ ] Daily aggregation job pushes usage records to Stripe.
- [ ] Dashboard shows current month's usage in Studio.

### P8-008 — Implement plan-based feature flags (max workspaces, deployments, budget)

**Size:** M | **Labels:** backend, billing

- [ ] Plan determines limits.
- [ ] Hitting limit shows upsell path; no silent failure.
- [ ] Audit log entry per limit hit.

---

## Section D — Compliance + ops

### P8-009 — Implement DSAR endpoints (GDPR data subject access requests)

**Size:** L | **Labels:** backend, compliance

- [ ] Export-my-data endpoint.
- [ ] Delete-my-data endpoint with cascade.
- [ ] 30-day retention of deletion record for compliance.

### P8-010 — Implement data-residency tagging + region pinning

**Size:** L | **Labels:** backend, compliance, infra

- [ ] Workspace can be pinned to a region.
- [ ] All data + compute stays in region (verified by audit).
- [ ] Cross-region access denied at infrastructure level.

### P8-011 — Public docs site + status page + changelog

**Size:** M | **Labels:** docs

- [ ] Docs site built from `docs/`.
- [ ] Status page connected to monitoring.
- [ ] Changelog auto-generated from PR labels.

### P8-012 — Workspace onboarding wizard (Studio)

**Size:** M | **Labels:** frontend, studio

- [ ] First-time user guided through workspace setup.
- [ ] Optional: connect SSO, invite team, add first credential.

---

## Section E — Launch readiness

### P8-013 — Pen test (third-party) on staging cluster + remediation

**Size:** L | **Labels:** security, test

- [ ] External firm engaged.
- [ ] All Critical + High findings fixed before launch.
- [ ] Mediums tracked with target resolution dates.

### P8-014 — Closed-beta with 5 design partners

**Size:** L | **Labels:** dogfood

- [ ] 5 partners onboarded.
- [ ] Weekly feedback rituals.
- [ ] Launch blockers resolved before public.

---

## Phase 8 acceptance gate (SaaS GA)

- [ ] All P8 stories `Done`.
- [ ] Pen test signed off.
- [ ] 5 design partners running in production.
- [ ] Stripe billing fully cycled (trial → paid → invoice issued).
- [ ] Public marketing launch executed.
