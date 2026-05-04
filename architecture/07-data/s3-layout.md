# 07 — S3 / Object-Store Layout

> Two regional buckets (`us`, `eu`) + per-workspace prefix isolation.
> Encrypted at rest with workspace-scoped KMS keys (AWS) or per-bucket
> CMEK (GCP).

---

## 1. Buckets

| Bucket | Purpose | Public? | Lifecycle |
|---|---|---|---|
| `builder-codegen-{region}` | generated zip artifacts | private (presigned) | 30-day expiry |
| `builder-datasets-{region}` | chat I/O capture (parquet) | private | tiered to Glacier after 90d |
| `builder-audit-{region}` | archived `audit_log` partitions | private | retained 7 years (compliance) |
| `builder-uploads-{region}` | user-uploaded assets (e.g., RAG corpus) | private | per-workspace lifecycle |
| `builder-public-{region}` | shareable agent demos (post-v1) | public | none |

---

## 2. Codegen artifacts

```
s3://builder-codegen-us/
└── workspace={ws_id}/
    └── version={version_id}/
        ├── langgraph.zip
        ├── crewai.zip          ← when stub fleshed out
        └── manifest.json       ← { sha256, files, size, generated_at }
```

Object metadata:
- `x-amz-meta-workspace-id`
- `x-amz-meta-version-id`
- `x-amz-meta-backend`
- `Content-Type: application/zip`

Presigned URL TTL: 15 minutes (download endpoint regenerates as needed).

---

## 3. Dataset capture

```
s3://builder-datasets-us/
└── workspace={ws_id}/
    └── year={YYYY}/month={MM}/day={DD}/
        ├── part-{HHMMSS}-{sha8}.parquet
        └── _manifest.json
```

Parquet schema (Arrow-defined; matches `ChatTurnCaptured`):

| Column | Type | Notes |
|---|---|---|
| workspace_id | string (uuid) | |
| agent_id | string (uuid) | |
| agent_version_id | string | |
| correlation_id | string | |
| role | string (enum) | user / assistant / tool |
| content | string | PII-redacted text |
| tool_name | string (nullable) | |
| tool_args | string (json) (nullable) | |
| tool_result | string (json) (nullable) | |
| ts | timestamp(ns, UTC) | |
| region | string | |

Partitioning: by `workspace_id`, `year`, `month`, `day`. Files rolled at
5-minute or 64 MiB boundary.

Encryption: SSE-KMS with key `alias/builder-datasets-{region}`. Per-workspace
DEK derivation via Vault Transit (the platform encrypts in-process before
upload, and SSE-KMS provides defence in depth).

---

## 4. Audit archive

The hot audit_log table retains 90 days. A daily job archives partitions
older than 90 days to:

```
s3://builder-audit-us/
└── workspace={ws_id}/
    └── year={YYYY}/month={MM}/
        └── audit-{ws_id}-{YYYY-MM}.parquet
```

Required for SOC 2 evidence. Object lock (governance mode) prevents
deletion until the 7-year retention expires.

---

## 5. EU residency

When workspace `region == eu`, all dataset / audit / uploads buckets are
the `eu` variant; the `us` variants must reject writes for that workspace
(enforced by signed-URL minting plus bucket policies).

```hcl
# Bucket policy on builder-datasets-us
{
  "Effect": "Deny",
  "Action": "s3:PutObject",
  "Resource": "arn:aws:s3:::builder-datasets-us/workspace=*/*",
  "Condition": {
    "StringEquals": { "s3:RequestObjectTag/region": "eu" }
  }
}
```

---

## 6. Access patterns

| Caller | Operations |
|---|---|
| studio-api | PUT codegen artifacts (presigned), GET signed URLs |
| runner | PUT dataset (NATS-mediated; never direct) |
| telemetry-collector | PUT dataset, audit archives |
| user (browser) | GET via short-lived presigned URLs only |

Direct user access to S3 is forbidden; all reads go through signed URLs
issued by studio-api with audit logging.

---

## 7. Cost guards

- Lifecycle: codegen 30d, dataset transitions to STANDARD-IA at 30d, Glacier
  at 90d.
- Replication: cross-region replication off by default (data residency).
- Inventory: weekly S3 Inventory CSV → studio-api triggers a cleanup job.
