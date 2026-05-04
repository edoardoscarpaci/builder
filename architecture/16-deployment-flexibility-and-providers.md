# 16 — Deployment Flexibility & The Provider Pattern

> **Mandate (locked-in 2026-05-03):** The platform must be **fully self-deployable
> with zero hard dependencies on cloud SaaS**. Cloud services (S3, AWS KMS,
> Bedrock, etc.) are *optional providers*, never required. A user running
> `docker compose up` on a single laptop must get a working platform.
>
> This document defines the **Provider Pattern** that makes that possible and
> the **Deployment Profiles** that compose providers into shippable bundles.
> It supersedes any "[ASSUMPTION] AWS-first" tagged in earlier docs.
>
> **v1 ships three profiles**: `local-dev`, `self-hosted`, `saas` (latter is
> Phase 8+). Air-gapped is deferred (Q47) — future versions will ship
> *connectors only* (Ollama, OpenAI, LiteLLM, vLLM endpoints) without
> bundling model files; users configure model endpoints they already have.

---

## 1. Why a Provider Pattern

Every external system the platform touches falls into one of these categories:

| Category | Example responsibility |
|---|---|
| Object storage | Generated-code archives, dataset capture, audit archive |
| Secret store | Credentials, API keys, encryption keys |
| KMS / envelope encryption | Encrypting credential exports, signing JWTs |
| Authentication / IdP | User login, SSO, SCIM provisioning |
| LLM provider | Chat completions, embeddings |
| Vector store | Long-term memory, RAG |
| Key-value store | Cache, scoped budget counters, session state |
| Message bus | HITL events, telemetry, dataset capture |
| Email / SMS / push | HITL notifications |
| Telemetry sinks | Traces, metrics, logs export |

Hard-coding any of these to a specific vendor (S3, AWS KMS, WorkOS) breaks
the self-host story. The fix: **define each as an abstract interface, ship
multiple implementations, let deployment configuration pick which one is
active**.

`DESIGN: provider pattern over direct vendor SDKs`
✅ Self-host and SaaS share the same code; only DI bindings change
✅ New vendors added without touching service code (only `di.py`)
✅ Tests use in-memory implementations of the same Protocol
❌ Slightly thicker abstractions; one extra indirection per call
❌ Some vendor-specific features hide behind the lowest common denominator
   — mitigated by extension points on each Protocol where needed
Alternative considered: *direct SDK use with dependency-only swaps via env-
gated imports* — rejected because it leaks vendor types into service code
and makes testing in-memory difficult.

---

## 2. The Three Building Blocks

Every external system uses the same three-layer pattern:

```
┌──────────────────────────────────────────────────────────┐
│ 1. Protocol (abstract)         packages/<feature>/abc.py │  ← service code depends on this
├──────────────────────────────────────────────────────────┤
│ 2. Implementations             packages/<feature>/impl/  │  ← one per vendor
│    - LocalFsObjectStore                                   │
│    - MinioObjectStore                                     │
│    - S3ObjectStore                                        │
│    - GcsObjectStore                                       │
├──────────────────────────────────────────────────────────┤
│ 3. @Configuration              packages/<feature>/di.py  │  ← picks one based on settings
└──────────────────────────────────────────────────────────┘
```

### 2.1 The Protocol layer

```python
# packages/object_storage/src/object_storage/abc.py
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class ObjectMetadata:
    """Metadata returned for any stored object."""
    key: str
    size_bytes: int
    etag: str
    content_type: str
    last_modified: datetime
    custom_metadata: dict[str, str]


class AbstractObjectStore(ABC):
    """
    Storage abstraction for blob-like data.

    Thread safety:  ✅  Implementations must be safe across an event loop.
    Async safety:   ✅  All methods are coroutines.

    DESIGN: bucket = workspace × purpose
        ✅ Tenancy enforcement happens at the key prefix level
        ✅ Easy retention rules via lifecycle policies (where supported)
    """

    @abstractmethod
    async def put(self, key: str, data: bytes | AsyncIterator[bytes],
                  content_type: str = "application/octet-stream",
                  custom_metadata: dict[str, str] | None = None) -> ObjectMetadata: ...

    @abstractmethod
    async def get(self, key: str) -> bytes: ...

    @abstractmethod
    async def stream(self, key: str) -> AsyncIterator[bytes]: ...

    @abstractmethod
    async def delete(self, key: str) -> None: ...

    @abstractmethod
    async def exists(self, key: str) -> bool: ...

    @abstractmethod
    async def stat(self, key: str) -> ObjectMetadata | None: ...

    @abstractmethod
    async def list(self, prefix: str, *, max_keys: int = 1000) -> AsyncIterator[ObjectMetadata]: ...

    @abstractmethod
    async def presigned_url(self, key: str, *, expires_in: timedelta,
                            method: str = "GET") -> str:
        """
        Returns a URL the client can use directly without going through the API.

        Edge cases:
            - LocalFsObjectStore returns a `/api/v1/local-blobs/...` URL
              served by an internal proxy endpoint that re-checks ACLs.
        """
```

`★ Insight ─────────────────────────────────────`
The `presigned_url` method is the most subtle part of this abstraction. S3/GCS
return real CDN-direct URLs; the local-FS implementation can't, so it returns
a URL that points back to a **trusted proxy endpoint** in the studio-api
which re-checks authorization. This means even with a "local" object store,
the UI code that uses presigned URLs doesn't have to change — it just always
gets some URL that works.
`─────────────────────────────────────────────────`

### 2.2 The implementations

Each implementation is a `@Singleton` that registers under a `@Qualifier` from
`packages/providify_extensions/qualifiers.py`. Add these qualifiers (extending §3
of `03-providify-di-conventions.md`):

```python
# Object storage
@Qualifier
class LocalFsStore: ...

@Qualifier
class MinioStore: ...

@Qualifier
class S3Store: ...

@Qualifier
class GcsStore: ...

@Qualifier
class AzureBlobStore: ...

# Secret store
@Qualifier
class FileSecretStore: ...      # encrypted file (default for self-host)

@Qualifier
class VaultSecretStore: ...     # HashiCorp Vault

@Qualifier
class AwsSecretsManager: ...

@Qualifier
class GcpSecretManager: ...

# KMS
@Qualifier
class LocalKms: ...             # age + libsodium-backed local KMS

@Qualifier
class VaultTransit: ...

@Qualifier
class AwsKms: ...

@Qualifier
class GcpKms: ...

# Authentication — M3 [DECIDED] OIDC-only.
# `LocalAuth` is intentionally REMOVED. The IdP is a deployment-time
# concrete (Authelia / Keycloak / Dex / Auth0 / Okta), not a code-level
# qualifier. WorkOsAuth / ClerkAuth survive only because their
# non-standard claim mappings warrant separate impl classes in v1.1+.
@Qualifier
class OidcAuth: ...             # generic OIDC (Authelia, Keycloak, Dex, Auth0, Okta, ...)

@Qualifier
class WorkOsAuth: ...            # post-v1, Phase 8 SaaS

@Qualifier
class ClerkAuth: ...             # post-v1, Phase 8 SaaS

# Email / notification
@Qualifier
class SmtpEmail: ...            # works against any SMTP server (default)

@Qualifier
class SesEmail: ...

@Qualifier
class SendGridEmail: ...

# Telemetry sinks
@Qualifier
class OtlpHttpExporter: ...     # generic — works with self-hosted Tempo / Loki / Prometheus / Jaeger / SigNoz

@Qualifier
class StdoutExporter: ...       # always available; default in dev profile
```

Concrete implementation example:

```python
# packages/object_storage/src/object_storage/impl/local_fs.py
from __future__ import annotations

import os
import hashlib
import aiofiles
import aiofiles.os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from object_storage.abc import AbstractObjectStore, ObjectMetadata
from object_storage.errors import ObjectNotFound


class LocalFsObjectStore(AbstractObjectStore):
    """
    Filesystem-backed object store. Default in the `local` deployment profile.

    DESIGN: presigned URLs via internal proxy
        ✅ The studio-api exposes /api/v1/local-blobs/{token} that maps to a key
        ✅ Token is HMAC-signed with kms.sign() so URLs are tamperproof
        ✅ ACL re-check on every access — no leak via shared link

    DESIGN: atomic writes via tempfile + rename
        ✅ Crash-safe: never see partial files
        ❌ Requires the temp file to be on the same filesystem as the target

    Thread safety:  ✅  per-key locking via asyncio.Lock dict (lazy)
    Async safety:   ✅  uses aiofiles for non-blocking I/O
    """

    def __init__(self, root: Path, signer: AbstractKmsSigner,
                 base_url: str) -> None:
        self._root = root
        self._signer = signer
        self._base_url = base_url
        self._locks: dict[str, asyncio.Lock] = {}

    async def put(self, key: str, data: bytes | AsyncIterator[bytes],
                  content_type: str = "application/octet-stream",
                  custom_metadata: dict[str, str] | None = None) -> ObjectMetadata:
        path = self._key_to_path(key)
        await aiofiles.os.makedirs(path.parent, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        hasher = hashlib.sha256()
        size = 0
        async with aiofiles.open(tmp, "wb") as f:
            if isinstance(data, bytes):
                await f.write(data)
                hasher.update(data)
                size = len(data)
            else:
                async for chunk in data:
                    await f.write(chunk)
                    hasher.update(chunk)
                    size += len(chunk)
        await aiofiles.os.rename(tmp, path)
        # Sidecar metadata file
        meta_path = path.with_suffix(path.suffix + ".meta.json")
        await self._write_meta(meta_path, content_type, custom_metadata or {})
        return ObjectMetadata(
            key=key, size_bytes=size, etag=hasher.hexdigest(),
            content_type=content_type,
            last_modified=datetime.now(timezone.utc),
            custom_metadata=custom_metadata or {},
        )

    # ... (get, stream, delete, exists, stat, list omitted for brevity)

    async def presigned_url(self, key: str, *, expires_in: timedelta,
                            method: str = "GET") -> str:
        expiry = int((datetime.now(timezone.utc) + expires_in).timestamp())
        token = await self._signer.sign(f"{method}:{key}:{expiry}".encode())
        return (f"{self._base_url}/api/v1/local-blobs/{key}"
                f"?exp={expiry}&sig={token.hex()}&m={method}")
```

### 2.3 The `@Configuration` selector

The configuration module reads a frozen settings object and decides which
provider to bind. This is the **single switch** that flips between local
and cloud:

```python
# packages/object_storage/src/object_storage/di.py
from __future__ import annotations

from pathlib import Path

from providify import Configuration, Default, Inject, Provider, Singleton

from kms.abc import AbstractKmsSigner
from object_storage.abc import AbstractObjectStore
from object_storage.impl.local_fs import LocalFsObjectStore
from object_storage.impl.minio import MinioObjectStore
from object_storage.impl.s3 import S3ObjectStore
from object_storage.impl.gcs import GcsObjectStore
from object_storage.settings import ObjectStorageSettings, BackendKind
from providify_extensions.qualifiers import (
    LocalFsStore, MinioStore, S3Store, GcsStore,
)


@Configuration
class ObjectStorageConfig:
    """
    Selects exactly one AbstractObjectStore as @Default based on settings.backend.

    DESIGN: @Default for the active backend
        ✅ Service code resolves AbstractObjectStore unqualified — gets the active one
        ✅ All implementations stay registered under their qualifier so tests
           (or feature toggles) can ask for a specific one explicitly
    """

    def __init__(self,
                 settings: Inject[ObjectStorageSettings],
                 signer: Inject[AbstractKmsSigner]) -> None:
        self._s = settings
        self._signer = signer

    # All four backends are registered; only the matching one carries
    # the @Default marker so unqualified `get(AbstractObjectStore)` resolves it.

    @Provider(singleton=True, qualifier=LocalFsStore)
    def local_fs(self) -> AbstractObjectStore:
        impl = LocalFsObjectStore(
            root=Path(self._s.local_root),
            signer=self._signer,
            base_url=self._s.public_base_url,
        )
        return _maybe_default(impl, self._s.backend == BackendKind.LOCAL_FS)

    @Provider(singleton=True, qualifier=MinioStore)
    def minio(self) -> AbstractObjectStore:
        impl = MinioObjectStore(endpoint=self._s.minio_endpoint,
                                access_key=self._s.minio_access_key,
                                secret_key=self._s.minio_secret_key,
                                bucket=self._s.bucket,
                                secure=self._s.minio_tls)
        return _maybe_default(impl, self._s.backend == BackendKind.MINIO)

    @Provider(singleton=True, qualifier=S3Store)
    def s3(self) -> AbstractObjectStore:
        impl = S3ObjectStore(region=self._s.aws_region, bucket=self._s.bucket)
        return _maybe_default(impl, self._s.backend == BackendKind.S3)

    @Provider(singleton=True, qualifier=GcsStore)
    def gcs(self) -> AbstractObjectStore:
        impl = GcsObjectStore(project=self._s.gcp_project, bucket=self._s.bucket)
        return _maybe_default(impl, self._s.backend == BackendKind.GCS)
```

`_maybe_default` attaches a `@Default` qualifier dynamically when the impl
matches the active selection. The implementation is a small helper in
`providify_extensions`:

```python
# packages/providify_extensions/src/providify_extensions/runtime_default.py
from typing import TypeVar, cast
from providify.metadata import set_default_marker

_T = TypeVar("_T")

def _maybe_default(impl: _T, active: bool) -> _T:
    """Mark `impl` as the @Default-resolved binding if `active` is True."""
    if active:
        set_default_marker(type(impl))
    return impl
```

> *Note:* `set_default_marker` is a tiny helper we add to providify's metadata
> module (1-line patch). Since providify is a sibling project owned by the
> same user, this is acceptable — but the alternative (manually using
> `@Alternative` + `enable_alternative`) also works without any patch.

---

## 3. Deployment Profiles

A **deployment profile** is a named tuple of provider choices. Profiles are
the unit shipped to users — they bundle together a coherent set of providers
that work well together.

```python
# packages/deployment/src/deployment/profiles.py
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ObjectStoreKind(StrEnum):
    LOCAL_FS = "local_fs"
    MINIO = "minio"
    S3 = "s3"
    GCS = "gcs"
    AZURE_BLOB = "azure_blob"


class SecretStoreKind(StrEnum):
    FILE = "file"
    VAULT = "vault"
    AWS_SECRETS_MANAGER = "aws_secrets_manager"
    GCP_SECRET_MANAGER = "gcp_secret_manager"


class KmsKind(StrEnum):
    LOCAL = "local"
    VAULT_TRANSIT = "vault_transit"
    AWS_KMS = "aws_kms"
    GCP_KMS = "gcp_kms"


class AuthKind(StrEnum):
    LOCAL = "local"
    OIDC = "oidc"
    WORKOS = "workos"
    CLERK = "clerk"


class MessageBusKind(StrEnum):
    NATS = "nats"
    REDIS_STREAMS = "redis_streams"
    KAFKA = "kafka"


class TelemetryExporterKind(StrEnum):
    STDOUT = "stdout"
    OTLP_HTTP = "otlp_http"


@dataclass(frozen=True)
class DeploymentProfile:
    """A coherent set of provider choices for a target deployment."""
    name: str
    object_store: ObjectStoreKind
    secret_store: SecretStoreKind
    kms: KmsKind
    auth: AuthKind
    message_bus: MessageBusKind
    telemetry_exporter: TelemetryExporterKind
    # Explicit feature flags
    enable_dataset_capture: bool
    enable_cloud_llm_providers: bool   # OpenAI/Anthropic/Bedrock allowed?
    enable_local_llm_providers: bool   # Ollama/vLLM expected?
    notes: str = ""


# ── The four canonical profiles ─────────────────────────────────────────

LOCAL_DEV = DeploymentProfile(
    name="local-dev",
    object_store=ObjectStoreKind.LOCAL_FS,
    secret_store=SecretStoreKind.FILE,
    kms=KmsKind.LOCAL,
    auth=AuthKind.LOCAL,
    message_bus=MessageBusKind.NATS,
    telemetry_exporter=TelemetryExporterKind.STDOUT,
    enable_dataset_capture=False,
    enable_cloud_llm_providers=True,    # dev wants any provider with a key
    enable_local_llm_providers=True,
    notes="`docker compose up` on a laptop. No cloud account required.",
)

SELF_HOSTED = DeploymentProfile(
    name="self-hosted",
    object_store=ObjectStoreKind.MINIO,
    secret_store=SecretStoreKind.VAULT,
    kms=KmsKind.VAULT_TRANSIT,
    auth=AuthKind.OIDC,                  # Keycloak/Authelia/etc
    message_bus=MessageBusKind.NATS,
    telemetry_exporter=TelemetryExporterKind.OTLP_HTTP,
    enable_dataset_capture=True,
    enable_cloud_llm_providers=True,
    enable_local_llm_providers=True,
    notes="On-prem Helm chart. Single region. No cloud SaaS.",
)

# [DEFERRED — Q47] AIR_GAPPED is not a v1 profile. Future versions will
# ship connectors only (no bundled model files). The user configures
# whatever LLM endpoint they already have (Ollama instance, vLLM cluster,
# OpenAI key, LiteLLM proxy). The DeploymentProfile shape below is kept
# as a future-compatibility hint — DO NOT INSTALL.
# AIR_GAPPED = DeploymentProfile(
#     name="air-gapped",
#     ...
# )

SAAS = DeploymentProfile(
    name="saas",
    object_store=ObjectStoreKind.S3,
    secret_store=SecretStoreKind.VAULT,
    kms=KmsKind.AWS_KMS,                 # Vault auto-unseal via AWS KMS
    auth=AuthKind.WORKOS,                # B2B SSO/SAML/SCIM
    message_bus=MessageBusKind.NATS,     # JetStream cluster
    telemetry_exporter=TelemetryExporterKind.OTLP_HTTP,
    enable_dataset_capture=True,
    enable_cloud_llm_providers=True,
    enable_local_llm_providers=False,    # we don't run Ollama in SaaS pods
    notes="Multi-tenant. EKS. Vault HA. WorkOS for B2B onboarding.",
)


PROFILES_BY_NAME = {p.name: p for p in (LOCAL_DEV, SELF_HOSTED, SAAS)}
# Air-gapped deferred — see Q47 in 15-open-questions.md.
```

The profile is read from a single env var **at startup**:

```bash
BUILDER_PROFILE=local-dev    # or self-hosted | air-gapped | saas
```

A wiring guard runs in each service's `lifespan.py`:

```python
# services/runner/src/runner/lifespan.py
from deployment.profiles import PROFILES_BY_NAME, DeploymentProfile

PROFILE: DeploymentProfile = PROFILES_BY_NAME[os.environ["BUILDER_PROFILE"]]

# A guard that fails loudly on cloud providers when air-gapped
if PROFILE.name == "air-gapped":
    assert not PROFILE.enable_cloud_llm_providers
```

`★ Insight ─────────────────────────────────────`
Air-gapped is genuinely tricky: not only does it forbid SaaS dependencies,
it also forbids **cloud LLM providers**. We enforce this at the LLM gateway
level — the `LlmProvidersConfig.@Configuration` checks the profile and only
registers `OllamaProvider` / `VllmProvider` / `LangChainProvider`-with-local-
models. Calling `get(AbstractLLMProvider, qualifier=OpenAI)` in air-gapped
mode raises `BindingNotFoundError` at resolution time, which is what we
want — fail loud, not silently bypass.
`─────────────────────────────────────────────────`

---

## 4. The Provider Matrix

The full set of provider choices per profile:

| Component | local-dev | self-hosted | saas (Phase 8+) |
|---|---|---|---|
| **Postgres** | `postgres:16` container | CloudNativePG operator | RDS |
| **Tenant isolation** | schema-per-tenant + RLS | schema-per-tenant + RLS | schema-per-tenant + RLS |
| **Object store** | `LocalFsObjectStore` | MinIO | S3 (or other; profile-locked) |
| **Vector store** | pgvector | pgvector | pgvector + Qdrant (post-launch) |
| **KV store** | Redis container | Redis | ElastiCache |
| **Secret store** | encrypted file (age) | Vault | Vault (auto-unseal via cloud KMS) |
| **KMS** | local age key | Vault Transit | cloud KMS (AWS/GCP) |
| **Message bus** | NATS container | NATS JetStream | NATS JetStream cluster |
| **Auth** (M3) | OIDC via bundled Authelia | OIDC via Authelia / Keycloak / Dex (Helm choice) | OIDC + WorkOS/Clerk (Phase 8) |
| **First-owner bootstrap** | pre-seeded `admin@local` in Authelia + CLI | `builder bootstrap-owner` CLI (post-install Job) | sign-up flow at first invite |
| **LLM providers (BYO)** | any configurable | any configurable | any configurable |
| **Embeddings** | BYO with `text-embedding-3-small` fallback | same | same |
| **Telemetry** | stdout JSON | OTLP→Tempo+Loki+Prom | OTLP→Tempo+Loki+Prom |
| **Email/SMS** | mailpit container | SMTP | (TBD — SES in Phase 8) |
| **MCP server hosting** | local processes | k8s `Job`s | k8s `Job`s |

### What "local-dev" gets you

A single `docker-compose.yaml` brings up:

```yaml
# infra/compose/local-dev/docker-compose.yml  (concept)
services:
  postgres:           # pgvector enabled
  redis:
  nats:
  mailpit:            # SMTP catcher for HITL email
  ollama:             # default local LLM (optional)
  studio-api:
  compiler:
  codegen:
  runner:
  registry:
  credential-store:
  hitl-gateway:
  telemetry-collector:
  studio-frontend:    # nginx serving the React build
```

No MinIO, no Vault, no Keycloak, no IdP — files go to a host-mounted folder
(`./.builder-data/blobs/`), secrets to an encrypted local file
(`./.builder-data/secrets/store.age`), auth via the built-in local auth.

### What "saas" gets you

The same services, but every external system is a managed service:
EKS + RDS + S3 + ElastiCache + WorkOS + AWS KMS + a NATS cluster on EKS.
No code changes — just a different `BUILDER_PROFILE` value and a different
`infra/terraform/saas/` module.

---

## 5. Settings Layering

Settings are read from three sources in priority order:

```
  defaults (frozen dataclass)        ← lowest
       ↓
  config file (TOML)                 ← infra/config/{profile}.toml
       ↓
  environment variables              ← highest, for secrets
```

```python
# packages/settings/src/settings/loader.py
from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


_T = TypeVar("_T", bound=BaseSettings)

def load_settings(cls: type[_T], profile: str) -> _T:
    """
    Load settings in three layers: defaults (cls), TOML, env.

    Args:
        cls:     A pydantic-settings BaseSettings subclass.
        profile: One of local-dev, self-hosted, air-gapped, saas.

    Returns:
        Frozen settings instance.

    Edge cases:
        - Missing TOML file is OK in profiles where every value has a default
          or is supplied via env.
        - env var prefix is `BUILDER_` and double-underscore for nesting:
          BUILDER_OBJECT_STORAGE__BUCKET=my-bucket
    """
    toml_path = Path(f"infra/config/{profile}.toml")
    file_values = (tomllib.loads(toml_path.read_text())
                   if toml_path.exists() else {})
    return cls(**file_values)
```

Each subsystem has its own settings class:

```python
# packages/object_storage/src/object_storage/settings.py
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class ObjectStorageSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUILDER_OBJECT_STORAGE__",
        env_nested_delimiter="__",
        frozen=True,
    )
    backend: BackendKind = BackendKind.LOCAL_FS
    bucket: str = "builder"
    public_base_url: str = "http://localhost:8000"

    # local_fs
    local_root: str = "./.builder-data/blobs"

    # minio
    minio_endpoint: str = "http://minio:9000"
    minio_access_key: str = "minio"
    minio_secret_key: str = "minio123"
    minio_tls: bool = False

    # s3
    aws_region: str = "us-east-1"

    # gcs
    gcp_project: str = ""
```

Each settings class is registered as a `@Singleton` in its module's `di.py`:

```python
# packages/object_storage/src/object_storage/di.py (excerpt)

@Configuration
class ObjectStorageSettingsConfig:
    @Provider(singleton=True)
    def settings(self) -> ObjectStorageSettings:
        return load_settings(ObjectStorageSettings, profile=PROFILE.name)
```

---

## 6. Wire-up Per Service

Each service composes the configurations it needs. Here's the runner with
all the provider configs explicitly listed:

```python
# services/runner/src/runner/di.py
from __future__ import annotations

from providify import Configuration, Inject

from object_storage.di import ObjectStorageConfig, ObjectStorageSettingsConfig
from secrets_store.di import SecretsConfig, SecretsSettingsConfig
from kms.di import KmsConfig, KmsSettingsConfig
from messaging.di import MessagingConfig, MessagingSettingsConfig
from llm_gateway.providers.di import LlmProvidersConfig, LlmSettingsConfig
from memory.vector.di import VectorStoreConfig, VectorSettingsConfig
from observability.di import ObservabilityConfig, ObservabilitySettingsConfig
from authz.di import AuthzConfig                    # see 09-security.md
from credentials.di import CredentialsConfig
from runner_core.di import RunnerCoreConfig


@Configuration
class RunnerConfig:
    """Root DI for the runner service."""

    def __init__(
        self,
        # Settings first — they are dependencies of the impl-selecting modules
        obj_settings: Inject[ObjectStorageSettingsConfig],
        sec_settings: Inject[SecretsSettingsConfig],
        kms_settings: Inject[KmsSettingsConfig],
        msg_settings: Inject[MessagingSettingsConfig],
        llm_settings: Inject[LlmSettingsConfig],
        vec_settings: Inject[VectorSettingsConfig],
        obs_settings: Inject[ObservabilitySettingsConfig],
        # Implementation selectors
        objects: Inject[ObjectStorageConfig],
        secrets: Inject[SecretsConfig],
        kms: Inject[KmsConfig],
        messaging: Inject[MessagingConfig],
        llm: Inject[LlmProvidersConfig],
        vector: Inject[VectorStoreConfig],
        observability: Inject[ObservabilityConfig],
        # Domain configs
        authz: Inject[AuthzConfig],
        credentials: Inject[CredentialsConfig],
        runner_core: Inject[RunnerCoreConfig],
    ) -> None:
        # providify installs each subsystem in order; settings are guaranteed
        # to be available before their impl-selector runs.
        pass
```

---

## 7. Testing Implications

The Provider Pattern makes tests trivially simple:

```python
# tests/unit/test_archive_export.py
from providify import Alternative, DIContainer, Singleton
from object_storage.abc import AbstractObjectStore
from providify_extensions.qualifiers import LocalFsStore

@Alternative
@Singleton(qualifier=LocalFsStore, priority=100)
class InMemoryObjectStore(AbstractObjectStore):
    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}
    async def put(self, key, data, **_):
        self._data[key] = data if isinstance(data, bytes) else b"".join([c async for c in data])
        return ObjectMetadata(key=key, size_bytes=len(self._data[key]),
                              etag="x", content_type="x",
                              last_modified=datetime.now(timezone.utc),
                              custom_metadata={})
    async def get(self, key):
        if key not in self._data:
            raise ObjectNotFound(key)
        return self._data[key]
    # ... rest

# In a test:
async def test_archive_export_writes_to_object_store(container: DIContainer):
    container.enable_alternative(InMemoryObjectStore)
    ...
```

Integration tests use `testcontainers` for the **real** providers per profile:

| Profile under test | Testcontainers used |
|---|---|
| local-dev | postgres + redis + nats + mailpit |
| self-hosted | postgres + redis + nats + minio + vault |
| air-gapped | postgres + redis + nats + minio + vault + ollama (small model) |
| saas | postgres + redis + nats + (mocked S3/Vault via LocalStack) |

The test matrix ensures every profile boots end-to-end.

---

## 8. Migration Path: Local → Cloud

Because every external system is a Protocol with multiple implementations,
moving from `local-dev` to `saas` is **purely configuration**:

1. Run a one-off data migration:
   - `LocalFsObjectStore.list("/")` → stream into `S3ObjectStore.put(...)`
   - `FileSecretStore.list_metadata()` → recreate in `VaultSecretStore`
   - Postgres dump/restore
2. Switch `BUILDER_PROFILE=saas`.
3. Restart services.

A CLI tool ships with the platform to script the migration:

```bash
builder migrate object-store --from=local --to=s3 --bucket=my-prod-bucket
builder migrate secrets --from=file --to=vault --vault-addr=https://vault:8200
```

---

## 9. Documents Updated by This Mandate

The following docs in this repo had `[ASSUMPTION]` blocks that this mandate
overrides. Each must be amended:

| Doc | Section | Old assumption | New |
|---|---|---|---|
| `02-monorepo-layout.md` | infra/ | "AWS-first" | Profile-keyed: `infra/compose/{profile}/`, `infra/terraform/saas/`, `infra/helm/self-hosted/` |
| `05-services/credential-store.md` | backing store | "Vault required" | "Vault is the production default; FileSecretStore is the dev/local default. Both implement `AbstractSecretStore`." |
| `05-services/telemetry-collector.md` | dataset sink | "S3 partitioned by workspace" | "AbstractObjectStore partitioned by workspace; LocalFsObjectStore in dev, MinIO in self-hosted, S3 in SaaS." |
| `07-data/s3-layout.md` | Renamed | n/a | Renamed to `07-data/object-store-layout.md`; layout is provider-agnostic |
| `07-data/vault-layout.md` | scope | "Vault required" | "Document Vault layout; note that `FileSecretStore` mirrors the same hierarchy on disk under `secrets/`." |
| `15-open-questions.md` | Q1, Q2, Q5 | resolved as SaaS-first / WorkOS / AWS | Reframed: profile decides, defaults to `local-dev` for first-run, `self-hosted` is the recommended production default |

---

## 10. Summary

The **provider pattern + deployment profile** combination gives us:

✅ Self-hosted, air-gapped, hybrid, and SaaS deployments from a single codebase
✅ Tests that swap any provider for an in-memory fake
✅ Adding a new vendor = one new file in `impl/` + one new line in `di.py`
✅ Configuration-only migration between deployment models
✅ providify's `@Qualifier` + `@Default` make the wiring fully type-safe

The only thing the user must commit to per environment is **one env var**:
`BUILDER_PROFILE`. Everything else flows from there.
