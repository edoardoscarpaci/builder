# 07 — Vault Layout

> HashiCorp Vault is the only place secret values live. Everything else
> stores **refs** (`vault://path`). Per-workspace isolation is enforced at
> the policy layer.

---

## 1. Engines mounted

| Mount | Engine | Purpose |
|---|---|---|
| `secret/` | KV v2 | actual credential values |
| `transit/` | Transit | per-workspace data-encryption keys (envelope), bundle signing |
| `auth/kubernetes` | Kubernetes Auth | service-account-based auth for studio-api, runner, credential-store |
| `auth/oidc` (studio plane) | OIDC | optional break-glass admin via WorkOS |
| `sys/policies` | (built-in) | per-workspace policies |

---

## 2. KV v2 layout

```
secret/
└── workspaces/
    └── {workspace_id}/
        ├── credentials/
        │   ├── openai_api_key
        │   ├── anthropic_api_key
        │   ├── salesforce_token
        │   ├── mcp_<server_id>_token       ← per-MCP-server auth tokens
        │   └── http_<credential_key>        ← arbitrary HTTP creds for HttpCallNode
        └── infra/                            ← workspace-owned infra creds (DB, S3 bucket key)
            ├── postgres_dsn                  ← only for self-hosted dataset bucket etc.
            └── s3_bucket_kms_key
```

Each KV v2 entry stores:

```json
{
  "value": "sk-...",
  "kind": "string",       // "string" | "json" | "binary_base64"
  "metadata": {
    "created_by": "<user_id>",
    "rotated_at": "<iso>",
    "labels": { "env": "prod" }
  }
}
```

---

## 3. Transit layout

```
transit/keys/
├── workspaces/{workspace_id}/dek         ← AES256-GCM, used for envelope encryption of dataset capture
├── exports/global                         ← ed25519 signing key for bundles
└── jwt-signer/studio                      ← RS256 for our own JWT signing
```

`workspace_id/dek` is auto-rotated every 90 days; older versions retained for
decrypt-only.

---

## 4. Policies (per workspace, dynamically created)

The credential-store materialises a per-workspace policy on first credential
write. Template:

```hcl
# policy: builder-workspace-{workspace_id}
path "secret/data/workspaces/{workspace_id}/credentials/*" {
  capabilities = ["create","read","update","delete","list"]
}
path "secret/metadata/workspaces/{workspace_id}/credentials/*" {
  capabilities = ["read","list","delete"]
}
path "transit/encrypt/workspaces/{workspace_id}/dek" {
  capabilities = ["update"]
}
path "transit/decrypt/workspaces/{workspace_id}/dek" {
  capabilities = ["update"]
}
```

This policy is bound to a Kubernetes service-account role
`builder-workspace-{workspace_id}` — used by studio-api when writing creds
on behalf of that workspace.

---

## 5. Service-account roles

| Vault role | k8s SA | Bound policies |
|---|---|---|
| `studio-api` | `builder/studio-api` | `builder-write-creds` (covers all workspaces but checks workspace_id in app layer) |
| `runner` | `builder/runner` | `builder-bootstrap-only` (read-only on credentials) |
| `credential-store` | `builder/credential-store` | `builder-credstore-admin` |
| `telemetry-collector` | `builder/telemetry-collector` | `builder-transit-readonly` for dataset DEK |

DESIGN choice: studio-api has app-layer checks for workspace_id rather than
distinct Vault tokens per workspace. Issuing a fresh token per request would
hit Vault auth rate limits. We accept that a buggy studio-api could write
to the wrong workspace; mitigated by request-scoped audit logging and
periodic Vault audit-log reconciliation against `audit_log` table.

---

## 6. Bundle export crypto

- **Encryption**: age (X25519+ChaCha20-Poly1305).
- **Signing**: ed25519 via Vault Transit `transit/exports/global`.

Recipient flow:
1. Recipient generates an age keypair (`age-keygen`).
2. Recipient gives studio the public key (`age1...`).
3. Studio calls credential-store `POST /v1/bundles/{agent_id}` with
   `recipient_pubkey`.
4. Credential-store assembles plaintext → age-encrypts → Transit-signs →
   returns ciphertext + signature.

Verification on the runner-edge side: ship the credential-store signing
public key with the Helm chart; runner-edge verifies signature, then
age-decrypts with the private key it generated.

---

## 7. Initial bootstrap (operator runbook)

1. Deploy Vault with `auto-unseal` via cloud KMS (AWS KMS / GCP KMS).
2. Enable engines: `vault secrets enable -path=secret kv-v2`,
   `vault secrets enable transit`.
3. Configure Kubernetes auth: `vault auth enable kubernetes`,
   `vault write auth/kubernetes/config kubernetes_host=...`.
4. Create transit keys: `vault write -f transit/keys/exports/global type=ed25519`.
5. Create root-policy + credstore admin role.
6. Helm chart provisions remaining policies on first deploy.

---

## 8. Audit

Vault's audit device is enabled and pipes to the same OTel collector via
`vault audit enable file file_path=/audit.log`; a sidecar tails it.
