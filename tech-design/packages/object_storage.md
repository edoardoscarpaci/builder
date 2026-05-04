# `object_storage` — Tech Design

> **Layer 3.** The provider-pattern exemplar — every external system
> behind a Protocol with multiple implementations. Other Layer 3
> packages (`secrets_store`, `kms`, `messaging`) follow the same shape
> point-for-point; if a question isn't answered there, look here.

---

## 1. Purpose

A storage abstraction for blob-like data:
- Generated agent code archives (`codegen/{ws}/{agent}/{version}.zip`).
- Audit log cold archives (`audit/{ws}/{yyyy}/{mm}/`).
- Dataset capture parquet files (`datasets/{ws}/{yyyy}/{mm}/{dd}/`).
- Workspace export bundles (`exports/{ws}/{export_id}.tar.age`).

Five backends in scope:
- `LocalFsObjectStore` — filesystem; default for `local-dev`.
- `MinioObjectStore` — S3-compatible self-hosted; default for `self-hosted`.
- `S3ObjectStore` — AWS S3.
- `GcsObjectStore` — Google Cloud Storage.
- `AzureBlobObjectStore` — Azure Blob Storage.

Selection is driven by `BUILDER_PROFILE` + `BUILDER_OBJECT_STORAGE__BACKEND`.

---

## 2. File layout

```
packages/object_storage/
├── pyproject.toml
├── README.md
└── src/object_storage/
    ├── __init__.py                     ← public exports
    ├── abc.py                          ← AbstractObjectStore
    ├── errors.py                       ← ObjectStorageError + concrete subclasses
    ├── types.py                        ← ObjectMetadata, PutOptions, ListOptions
    ├── settings.py                     ← ObjectStorageSettings (pydantic-settings)
    ├── di.py                           ← @Configuration: ObjectStorageSettingsConfig + ObjectStorageConfig
    ├── presigned.py                    ← PresignedUrlSigner Protocol + LocalHmacSigner
    ├── impl/
    │   ├── __init__.py
    │   ├── local_fs.py                 ← LocalFsObjectStore
    │   ├── minio.py                    ← MinioObjectStore (uses minio-py SDK)
    │   ├── s3.py                       ← S3ObjectStore (uses aioboto3)
    │   ├── gcs.py                      ← GcsObjectStore (uses google-cloud-storage async)
    │   └── azure_blob.py               ← AzureBlobObjectStore
    └── py.typed
└── tests/
    ├── conftest.py                     ← shared fixtures
    ├── unit/
    │   ├── test_local_fs.py            ← unit tests with tmp_path
    │   ├── test_presigned_url.py
    │   └── test_settings.py
    ├── integration/
    │   ├── test_minio_round_trip.py    ← MinioContainer fixture
    │   ├── test_s3_localstack.py       ← LocalStack fixture
    │   └── test_local_fs_concurrency.py
    └── contract/
        └── test_object_store_contract.py  ← parametrized over every impl
```

---

## 3. The Protocol

```python
# packages/object_storage/src/object_storage/abc.py
"""
object_storage.abc
==================
Abstract object store. All implementations live in `impl/`.

Thread safety:  ✅  per-instance, multi-coroutine safe.
Async safety:   ✅  all methods are coroutines.

DESIGN: presigned URLs are a Protocol method
    ✅ Cloud impls return real CDN/proxy URLs from the vendor SDK.
    ✅ LocalFsObjectStore returns a /api/v1/local-blobs/<key> URL backed
       by a HMAC-signed, TTL-bounded token; the studio-api re-checks
       authorization on every fetch.
    ❌ Two ways to get a URL inflate the API surface; mitigated by a
       single named method.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import timedelta

from object_storage.types import ListOptions, ObjectMetadata, PutOptions


class AbstractObjectStore(ABC):
    """Storage abstraction for blob-like data."""

    @abstractmethod
    async def put(
        self,
        key: str,
        data: bytes | AsyncIterator[bytes],
        *,
        options: PutOptions | None = None,
    ) -> ObjectMetadata:
        """Write a blob; returns the persisted metadata.

        Args:
            key: forward-slash-pathed key. Convention: prefix with
                `workspaces/<ws>/<purpose>/...` for tenant-scoped data.
            data: bytes or an async iterator of byte chunks.
            options: content type, cache, custom metadata, encryption.

        Raises:
            ObjectStoreUnavailable: backend unreachable.
            IntegrityCheckFailed: write succeeded but read-back hash mismatch.
        """

    @abstractmethod
    async def get(self, key: str) -> bytes:
        """Fetch a blob in full. Use stream() for large objects.

        Raises:
            ObjectNotFound: key does not exist.
            ObjectStoreUnavailable: backend unreachable.
        """

    @abstractmethod
    async def stream(self, key: str) -> AsyncIterator[bytes]:
        """Stream a blob in chunks. Caller must close (use `aclosing()`).

        Raises:
            ObjectNotFound: key does not exist.
        """

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Idempotent delete; missing key is not an error.

        Raises:
            ObjectStoreUnavailable: backend unreachable.
        """

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """Cheap existence check. Should be a HEAD-equivalent."""

    @abstractmethod
    async def stat(self, key: str) -> ObjectMetadata | None:
        """Return metadata or None if missing."""

    @abstractmethod
    def list(self, prefix: str, *, options: ListOptions | None = None
             ) -> AsyncIterator[ObjectMetadata]:
        """Async-iterate keys matching `prefix`. Pagination handled internally."""

    @abstractmethod
    async def presigned_url(
        self,
        key: str,
        *,
        expires_in: timedelta,
        method: str = "GET",
    ) -> str:
        """Return a URL the client can use directly to read/write the key.

        For LocalFsObjectStore, returns a URL pointing at studio-api.
        For cloud impls, returns a CDN-signed URL.
        """

    @abstractmethod
    async def copy(self, src_key: str, dst_key: str) -> ObjectMetadata:
        """Server-side copy where supported; falls back to read+write."""
```

---

## 4. Value objects

```python
# packages/object_storage/src/object_storage/types.py
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ObjectMetadata:
    key: str
    size_bytes: int
    etag: str                                     # sha256 hex (canonical) or vendor etag
    content_type: str
    last_modified: datetime
    custom_metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class PutOptions:
    content_type: str = "application/octet-stream"
    custom_metadata: Mapping[str, str] = field(default_factory=dict)
    cache_control: str | None = None
    encryption: str | None = None                 # "AES256" | "aws:kms" | "age"
    encryption_kms_key_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ListOptions:
    delimiter: str | None = None                  # for hierarchical listing
    max_keys: int = 1000
    cursor: str | None = None                     # opaque pagination token
```

---

## 5. Errors — see `04-error-model.md`

```python
# packages/object_storage/src/object_storage/errors.py
class ObjectStorageError(BuilderError): ...
class ObjectNotFound(ObjectStorageError): ...
class ObjectStoreUnavailable(ObjectStorageError): ...
class PresignedUrlInvalid(ObjectStorageError): ...
class PresignedUrlExpired(ObjectStorageError): ...
class IntegrityCheckFailed(ObjectStorageError): ...
```

---

## 6. Settings

```python
# packages/object_storage/src/object_storage/settings.py
from __future__ import annotations

from enum import StrEnum
from pydantic_settings import BaseSettings, SettingsConfigDict


class BackendKind(StrEnum):
    LOCAL_FS = "local_fs"
    MINIO = "minio"
    S3 = "s3"
    GCS = "gcs"
    AZURE_BLOB = "azure_blob"


class ObjectStorageSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUILDER_OBJECT_STORAGE__",
        env_nested_delimiter="__",
        frozen=True,
    )
    backend: BackendKind = BackendKind.LOCAL_FS
    bucket: str = "builder"

    # local_fs
    local_root: str = "./.builder-data/blobs"
    public_base_url: str = "http://localhost:8080"
    local_signing_secret_path: str = "./.builder-data/secrets/blob-signer.age"

    # minio / s3 (compatible)
    s3_endpoint: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "us-east-1"
    s3_use_tls: bool = True
    s3_path_style: bool = False                   # True for MinIO

    # gcs
    gcp_project: str = ""
    gcp_credentials_path: str | None = None

    # azure_blob
    azure_account: str = ""
    azure_account_key: str | None = None
    azure_connection_string: str | None = None
```

---

## 7. The DI Configuration

This is the **template every Layer 3 package follows** — a settings
config and an impl-selecting config.

```python
# packages/object_storage/src/object_storage/di.py
from __future__ import annotations

from pathlib import Path

from providify import Configuration, Inject, PostConstruct, Provider

from kms.abc import AbstractKmsSigner
from object_storage.abc import AbstractObjectStore
from object_storage.impl.azure_blob import AzureBlobObjectStore
from object_storage.impl.gcs import GcsObjectStore
from object_storage.impl.local_fs import LocalFsObjectStore
from object_storage.impl.minio import MinioObjectStore
from object_storage.impl.s3 import S3ObjectStore
from object_storage.settings import BackendKind, ObjectStorageSettings
from providify_extensions.qualifiers import (
    AzureBlobStore, GcsStore, LocalFsStore, MinioStore, S3Store,
)
from providify_extensions.runtime_default import _maybe_default
from settings.loader import load_settings


@Configuration
class ObjectStorageSettingsConfig:
    """Standalone settings config (frozen pydantic instance)."""

    @Provider(singleton=True)
    def settings(self) -> ObjectStorageSettings:
        from deployment.profiles import PROFILES_BY_NAME
        import os
        profile_name = os.environ["BUILDER_PROFILE"]
        profile = PROFILES_BY_NAME[profile_name]
        return load_settings(ObjectStorageSettings, profile=profile.name)


@Configuration
class ObjectStorageConfig:
    """
    Registers ALL backend impls under their qualifier. Marks the active
    one (per settings.backend) as @Default so unqualified `get(AbstractObjectStore)`
    resolves it.

    DESIGN: register all, default one
        ✅ Service code resolves the active impl unqualified.
        ✅ A test or migration can ask for any specific impl via qualifier.
        ❌ All impls are constructed at warm-up time (most are cheap; only
           cloud SDK clients are heavier — they connect lazily).
    """

    def __init__(
        self,
        settings: Inject[ObjectStorageSettings],
        signer: Inject[AbstractKmsSigner],
    ) -> None:
        self._s = settings
        self._signer = signer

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
        if self._s.s3_endpoint is None and self._s.backend == BackendKind.MINIO:
            raise ObjectStoreUnavailable("MinIO endpoint not configured")
        impl = MinioObjectStore(
            endpoint=self._s.s3_endpoint or "http://minio:9000",
            access_key=self._s.s3_access_key or "",
            secret_key=self._s.s3_secret_key or "",
            bucket=self._s.bucket,
            secure=self._s.s3_use_tls,
        )
        return _maybe_default(impl, self._s.backend == BackendKind.MINIO)

    @Provider(singleton=True, qualifier=S3Store)
    def s3(self) -> AbstractObjectStore:
        impl = S3ObjectStore(region=self._s.s3_region, bucket=self._s.bucket)
        return _maybe_default(impl, self._s.backend == BackendKind.S3)

    @Provider(singleton=True, qualifier=GcsStore)
    def gcs(self) -> AbstractObjectStore:
        impl = GcsObjectStore(project=self._s.gcp_project, bucket=self._s.bucket)
        return _maybe_default(impl, self._s.backend == BackendKind.GCS)

    @Provider(singleton=True, qualifier=AzureBlobStore)
    def azure_blob(self) -> AbstractObjectStore:
        impl = AzureBlobObjectStore(
            account=self._s.azure_account,
            account_key=self._s.azure_account_key,
            connection_string=self._s.azure_connection_string,
            bucket=self._s.bucket,
        )
        return _maybe_default(impl, self._s.backend == BackendKind.AZURE_BLOB)
```

`@Default` is providify's marker for "this binding wins on unqualified
resolution." `_maybe_default` from `providify_extensions` flips the
marker on whichever impl matches the active backend.

---

## 8. Implementation skeleton — `LocalFsObjectStore`

The most-load-bearing impl (it's the default for local-dev). Full
class signature an engineer can fill in directly:

```python
# packages/object_storage/src/object_storage/impl/local_fs.py
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiofiles
import aiofiles.os

from kms.abc import AbstractKmsSigner
from object_storage.abc import AbstractObjectStore
from object_storage.errors import (
    IntegrityCheckFailed, ObjectNotFound, PresignedUrlInvalid,
)
from object_storage.types import ListOptions, ObjectMetadata, PutOptions


_logger = logging.getLogger(__name__)


class LocalFsObjectStore(AbstractObjectStore):
    """
    Filesystem-backed object store.

    DESIGN: presigned URLs via internal proxy
        ✅ Returns a URL like
           ``{base_url}/api/v1/local-blobs/{key}?exp=...&sig=...&m=GET``
        ✅ Token = signer.sign(b"{method}:{key}:{expiry}") — tamperproof
        ✅ ACL re-check on every access — no leak via shared link

    DESIGN: atomic writes via tempfile + rename
        ✅ Crash-safe: never partial files
        ❌ Requires temp file on the same filesystem as target

    Thread safety:  ✅  per-key lock map (lazy)
    Async safety:   ✅  all I/O via aiofiles

    Example::
        store = LocalFsObjectStore(
            root=Path("./blobs"),
            signer=local_kms,
            base_url="http://localhost:8080",
        )
        meta = await store.put("key", b"hello")
    """

    def __init__(
        self,
        root: Path,
        signer: AbstractKmsSigner,
        base_url: str,
    ) -> None:
        self._root = root
        self._signer = signer
        self._base_url = base_url.rstrip("/")
        self._locks: dict[str, asyncio.Lock] = {}
        self._locks_meta: asyncio.Lock | None = None

    # --- public api ---

    async def put(
        self,
        key: str,
        data: bytes | AsyncIterator[bytes],
        *,
        options: PutOptions | None = None,
    ) -> ObjectMetadata: ...

    async def get(self, key: str) -> bytes: ...

    async def stream(self, key: str) -> AsyncIterator[bytes]: ...

    async def delete(self, key: str) -> None: ...

    async def exists(self, key: str) -> bool: ...

    async def stat(self, key: str) -> ObjectMetadata | None: ...

    async def list(
        self, prefix: str, *, options: ListOptions | None = None
    ) -> AsyncIterator[ObjectMetadata]: ...

    async def presigned_url(
        self, key: str, *, expires_in: timedelta, method: str = "GET",
    ) -> str:
        expiry = int((datetime.now(timezone.utc) + expires_in).timestamp())
        payload = f"{method}:{key}:{expiry}".encode()
        sig = (await self._signer.sign(payload)).hex()
        # URL-encode the key path
        from urllib.parse import quote
        return (f"{self._base_url}/api/v1/local-blobs/{quote(key, safe='/')}"
                f"?exp={expiry}&m={method}&sig={sig}")

    async def copy(self, src_key: str, dst_key: str) -> ObjectMetadata: ...

    # --- helpers ---

    def _key_to_path(self, key: str) -> Path:
        # Reject path traversal at the boundary
        if ".." in key or key.startswith("/"):
            raise ValueError(f"Invalid key: {key!r}")
        return self._root / key

    async def _get_key_lock(self, key: str) -> asyncio.Lock:
        if self._locks_meta is None:
            self._locks_meta = asyncio.Lock()
        async with self._locks_meta:
            if key not in self._locks:
                self._locks[key] = asyncio.Lock()
            return self._locks[key]

    async def _write_meta(self, meta_path: Path, ct: str, custom: dict) -> None:
        ...

    @staticmethod
    def verify_presigned(
        signer: AbstractKmsSigner, *, key: str, method: str, expiry: int, sig: str,
    ) -> None:
        """Used by the studio-api proxy endpoint to validate inbound URLs.

        Raises:
            PresignedUrlInvalid: signature mismatch.
            PresignedUrlExpired: expiry < now.
        """
        ...
```

The proxy endpoint at studio-api uses `verify_presigned` then dispatches
to `get` / `stream` / `put` based on the method.

---

## 9. The S3-compatible impls (MinIO + S3)

`MinioObjectStore` and `S3ObjectStore` share most code via composition:

```python
# packages/object_storage/src/object_storage/impl/_s3_compat.py
class _S3CompatBase(AbstractObjectStore):
    """Shared base for any S3-compatible client.

    Subclasses provide the constructor and any vendor-specific overrides.
    Cloud SDK calls are awaited via aioboto3 / minio-py async.
    """
    def __init__(self, *, client_factory, bucket: str) -> None: ...
    async def put(self, key, data, *, options=None) -> ObjectMetadata: ...
    async def get(self, key: str) -> bytes: ...
    async def stream(self, key: str) -> AsyncIterator[bytes]: ...
    async def delete(self, key: str) -> None: ...
    async def exists(self, key: str) -> bool: ...
    async def stat(self, key: str) -> ObjectMetadata | None: ...
    async def list(self, prefix, *, options=None) -> AsyncIterator[ObjectMetadata]: ...
    async def presigned_url(self, key, *, expires_in, method="GET") -> str: ...
    async def copy(self, src_key, dst_key) -> ObjectMetadata: ...


class MinioObjectStore(_S3CompatBase):
    def __init__(self, *, endpoint, access_key, secret_key, bucket, secure=True) -> None:
        super().__init__(
            client_factory=lambda: minio.Minio(
                endpoint, access_key=access_key, secret_key=secret_key, secure=secure,
            ),
            bucket=bucket,
        )


class S3ObjectStore(_S3CompatBase):
    def __init__(self, *, region: str, bucket: str) -> None:
        super().__init__(
            client_factory=lambda: aioboto3.Session().client("s3", region_name=region),
            bucket=bucket,
        )
```

`_S3CompatBase` is allowed to live in the package because:
- Its name is `_`-prefixed (private).
- It's only imported by sibling impls inside `impl/`.
- It's not exported.

---

## 10. Connection points

### Imports

```
object_storage
├── core_types        (BuilderError)
├── providify         (DI primitives)
├── providify_extensions (qualifiers, _maybe_default)
├── kms               (AbstractKmsSigner — for LocalFsObjectStore presigned)
└── settings          (load_settings helper)
```

### Imported by

| Caller | Purpose |
|---|---|
| `dataset` | Write parquet files for chat capture |
| `audit` | Write daily Parquet archives |
| `codegen` | Upload generated `.zip` archives |
| `credential-store` | Write encrypted export bundles |
| `studio-api` | Proxy `/api/v1/local-blobs/*` endpoint |
| `runner` | Read codegen archives at deploy time (rare; usually IR is pulled from registry) |

### DI binding sequence

```
1. ObjectStorageSettingsConfig.settings()           → ObjectStorageSettings
2. KmsConfig.signer() → AbstractKmsSigner          (Layer 3 dep)
3. ObjectStorageConfig                              installs all impls
4. The active impl is resolved by `Inject[AbstractObjectStore]`
```

---

## 11. The conformance test suite

Q48 [DECIDED] mandates a contract suite that every impl must pass.

```python
# packages/object_storage/tests/contract/test_object_store_contract.py
"""
Contract suite for AbstractObjectStore.
Parameterized over every implementation. New impls must be added to
the @pytest.fixture(params=...) list.
"""

import pytest

from object_storage.abc import AbstractObjectStore
from object_storage.errors import ObjectNotFound


@pytest.fixture(
    params=[
        "local_fs",
        pytest.param("minio", marks=pytest.mark.integration),
        pytest.param("s3_localstack", marks=pytest.mark.integration),
        pytest.param("gcs_emulator", marks=pytest.mark.integration),
        pytest.param("azure_emulator", marks=pytest.mark.integration),
    ],
)
async def store(request) -> AbstractObjectStore:
    """Every parametrized impl is wired up via its corresponding fixture."""
    impl_factory = request.getfixturevalue(f"_make_store_{request.param}")
    return await impl_factory()


class TestObjectStoreContract:
    async def test_put_and_get_round_trip(self, store):
        meta = await store.put("k1", b"hello")
        assert meta.key == "k1"
        assert meta.size_bytes == 5
        assert (await store.get("k1")) == b"hello"

    async def test_get_missing_raises(self, store):
        with pytest.raises(ObjectNotFound):
            await store.get("missing")

    async def test_exists(self, store):
        assert (await store.exists("k1")) is False
        await store.put("k1", b"data")
        assert (await store.exists("k1")) is True

    async def test_stream_chunks(self, store): ...

    async def test_delete_idempotent(self, store): ...

    async def test_list_prefix_filters(self, store): ...

    async def test_presigned_url_valid(self, store): ...

    async def test_presigned_url_expired(self, store): ...

    async def test_concurrent_writes_to_same_key(self, store):
        """Last-write-wins semantics; never partial. Critical for LocalFs."""
        ...

    async def test_large_object_stream(self, store):
        """1MB+ object via streaming; backend never loads in memory."""
        ...

    async def test_custom_metadata_round_trip(self, store): ...

    async def test_copy_server_side(self, store): ...
```

The **same test class** runs against each impl. If a new impl can't
pass, it's not merge-eligible.

---

## 12. Test fixtures (shared across packages)

Lives in `packages/testing/src/testing/fakes/object_storage.py`:

```python
class InMemoryObjectStore(AbstractObjectStore):
    """In-memory fake; used by ANY package's unit tests."""
    def __init__(self) -> None:
        self._data: dict[str, tuple[bytes, ObjectMetadata]] = {}
    # ... full impl (~80 lines)
```

Activated in tests via providify `@Alternative`:

```python
@pytest.fixture
def container_with_in_memory_store():
    container = DIContainer()
    container.enable_alternative(InMemoryObjectStore)
    yield container
```

---

## 13. Adding a new backend

```
1. Add the qualifier to providify_extensions.qualifiers.
2. Create `impl/<backend>.py` implementing AbstractObjectStore.
3. Add a @Provider method to ObjectStorageConfig with @Provider(qualifier=<X>).
4. Add the backend to BackendKind StrEnum.
5. Add the column to the matrix in `architecture/16-deployment-flexibility-and-providers.md`.
6. Run the contract suite: every test must pass.
7. Update this doc (this file) §1 backend list.
```

---

## 14. Operational notes

- **Quotas:** per-workspace key-prefix scan + size cap is enforced by a
  `QuotaInterceptor` (in the audit package); the object store itself is
  unaware of tenants.
- **Encryption at rest:** clouds use SSE-S3 / SSE-KMS by default;
  LocalFsObjectStore wraps "sensitive" prefixes (`secrets/`, `audit/`,
  `exports/`) via the KMS package's envelope encryption, applied as a
  `@Decorator` (`EncryptedAtRestObjectStoreDecorator`).
- **Lifecycle policies:** clouds run vendor-side lifecycle (90-day glacier,
  etc.); LocalFs has a small sweeper job in `tools/` that respects
  `expires_at` keys.
