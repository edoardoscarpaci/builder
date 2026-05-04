# 05 — Credential Store

> Sidecar service that wraps Vault. The studio-api **never** touches
> secret values; it only manages references. The runner pulls values via
> the bootstrap protocol.

---

## 1. Process

```
credential-store on :8085
├── /v1/credentials/{key}             ← write/read/delete (mTLS, studio-api only)
├── /v1/bootstrap/{agent_id}          ← runner pulls all secrets for an agent
├── /v1/bundles/{agent_id}            ← signed encrypted export bundle
└── healthz / readyz / metrics
```

Trust boundary: **only** studio-api's SPIFFE SVID may call write endpoints.
Runner's SVID may call `bootstrap` and `bundles`. Frontend never talks to
this service directly.

---

## 2. Vault layout

```
secret/                                     ← KV v2
├── workspaces/
│   └── {workspace_id}/
│       └── credentials/
│           └── {key}                       ← stored as { value, type, metadata }

transit/                                    ← envelope encryption keys (rotated)
├── keys/
│   ├── workspaces/{workspace_id}/dek       ← per-workspace data-encryption key
│   └── exports/global                      ← signing key for export bundles

auth/                                       ← per-region path
└── kubernetes/
    └── role/
        ├── studio-api                      ← write policy
        ├── runner                          ← read policy (bootstrap only)
        └── credential-store                ← admin-of-the-paths-above
```

Per-workspace policy template (HCL):

```hcl
path "secret/data/workspaces/{workspace_id}/credentials/*" {
  capabilities = ["create","read","update","delete"]
}
path "transit/encrypt/workspaces/{workspace_id}/dek" {
  capabilities = ["update"]
}
path "transit/decrypt/workspaces/{workspace_id}/dek" {
  capabilities = ["update"]
}
```

The credential-store operator dynamically materialises a policy per workspace
on first credential write.

---

## 3. Bootstrap protocol

### Endpoint

```
POST /v1/bootstrap/{agent_id}
Authorization: SPIFFE-X-509-SVID
Headers:
  X-Workspace-Id: <wsid>
  X-Version-Id: <vid>           ← which agent_version to bootstrap
Body: {}                        ← may include caller hints in future

200 Response:
{
  "agent_id": "...",
  "version_id": "...",
  "credentials": {
    "openai_api_key":   { "value": "sk-...", "kind": "string" },
    "salesforce_token": { "value": "00D...", "kind": "string" }
  },
  "expires_at": "2026-05-02T12:30:00Z"
}
```

The runner caches the bootstrap result in process; on `expires_at` it re-bootstraps.

### Internal flow

1. Authenticate caller (SPIFFE).
2. Verify `(workspace_id, agent_id)` exists.
3. Look up referenced credential keys via the studio-api's `agent_versions`
   table (refs only — credential-store reads this directly via Postgres
   read replica; OR studio-api passes refs in a signed payload).
   [ASSUMPTION] Read replica path — credential-store has read-only access to
   `agent_versions` and `credential_refs` tables.
4. For each ref, fetch from Vault `secret/data/workspaces/{wsid}/credentials/{key}`.
5. Return aggregated map; emit audit event.

---

## 4. Export bundle (air-gapped runs)

```
POST /v1/bundles/{agent_id}
Body:
{
  "recipient_pubkey": "age1...",       ← age-encryption public key
  "expires_in_hours": 24
}

200 Response:
{
  "bundle_id": "b_...",
  "ciphertext": "<base64 age-encrypted bytes>",
  "signature":  "<base64 ed25519 signature over ciphertext>",
  "signed_by":  "credstore-pubkey-id-2026-04",
  "expires_at": "..."
}
```

The plaintext that gets encrypted is:

```json
{
  "agent_id": "...",
  "version_id": "...",
  "ir": {...},                  ← optional, can be omitted
  "credentials": { ... },
  "issued_at": "...",
  "expires_at": "..."
}
```

Crypto: **age** (X25519+ChaCha20-Poly1305) for encryption, **ed25519** for
signing. Keys live under Vault Transit. The runner-edge image (customer-hosted)
ships with the credstore signing public key bundled.

---

## 5. providify wiring

```python
# services/credential-store/src/credential_store/di.py
@Configuration
class CredStoreConfig:
    def __init__(
        self,
        observability: Inject[ObservabilityConfig],
        persistence: Inject[PersistenceConfig],
        vault: Inject[VaultClientConfig],
        crypto: Inject[CryptoConfig],
    ) -> None: ...

@Singleton
class VaultClient:
    @PostConstruct
    async def auth_with_kubernetes(self) -> None: ...
    async def read_secret(self, path: str) -> dict: ...
    async def write_secret(self, path: str, data: dict) -> None: ...
    async def list_secrets(self, path: str) -> list[str]: ...
    async def transit_encrypt(self, key: str, plaintext: bytes) -> str: ...
    async def transit_decrypt(self, key: str, ciphertext: str) -> bytes: ...
```

The Vault client is `@Singleton` because Vault auth tokens are renewed in a
background task spawned in `@PostConstruct`.

---

## 6. Audit

Every read / write / bootstrap / export emits a row to `audit_log` AND a
NATS event on `studio.events.credential.*`:

| Subject | Payload |
|---|---|
| `credential.value.written` | `{ workspace_id, key, by_user_id, ts }` (no value) |
| `credential.value.read` | `{ workspace_id, key, by_actor, agent_id, ts }` |
| `credential.bootstrap` | `{ workspace_id, agent_id, version_id, key_count, ts }` |
| `credential.bundle.exported` | `{ workspace_id, agent_id, bundle_id, recipient_kid, ts }` |

Audit is mandatory and ungated — the auditor cannot skip rows.

---

## 7. Errors

`credentials.errors.CredentialError(BuilderCoreError)`:

| Class | HTTP |
|---|---|
| `CredentialKeyNotFoundError` | 404 |
| `VaultUnreachableError` | 503 |
| `UnauthorizedActorError` | 403 |
| `InvalidPublicKeyError` (export) | 400 |
| `ExpiredBundleError` | 410 |

---

## 8. Tests

Integration tests use the official Vault dev container:

```python
@pytest.fixture(scope="module")
def vault_container():
    with VaultContainer(VAULT_VERSION="1.18") as v:
        v.with_dev_token("root")
        yield v
```

Plus testcontainers Postgres for the `agent_versions` read replica.
