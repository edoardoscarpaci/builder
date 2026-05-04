# `auth` — Tech Design

> **Layer 4.** OIDC-only authentication (M3). Verifies platform-issued
> tokens, runs the OIDC login dance, JIT-provisions users, mints +
> rotates refresh tokens, handles the first-owner bootstrap flow.

---

## 1. Purpose

- Run the OIDC code+PKCE flow against a configured issuer (Authelia /
  Keycloak / Dex / Auth0 / Okta — anything spec-compliant).
- JIT-create users on first successful OIDC callback.
- Mint platform-issued access JWTs (`aud=studio-api,runner`) and
  refresh tokens. **Verifying these on subsequent requests does NOT
  require an IdP roundtrip.**
- Rotate refresh tokens with reuse detection.
- Verify platform-issued API keys (`sk_live_...`).
- Verify service-to-service JWTs (`aud=internal`).
- Process `builder bootstrap-owner` tokens for first-install onboarding.
- Read OIDC `amr` / `acr` / `auth_time` claims and expose them in the
  `AuthenticatedSubject` for ABAC consumption.

What this package does **not** do (per M3):
- Store passwords. Authelia / Keycloak / etc. own those.
- Manage TOTP secrets.
- Run a forgot-password flow. The IdP handles account recovery.
- Implement SAML or SCIM (Phase 8 SaaS).
- Sync IdP groups to platform roles (Q53 — deferred to v1.1).

---

## 2. File layout

```
packages/auth/
├── pyproject.toml
├── README.md
└── src/auth/
    ├── __init__.py
    ├── abc.py                          ← AbstractAuthProvider
    ├── errors.py                       ← AuthError + concrete subclasses
    ├── types.py                        ← AuthenticatedSubject, OidcMetadata, JwksKey
    ├── settings.py                     ← AuthSettings (issuer, client id/secret, ...)
    ├── di.py                           ← AuthSettingsConfig + AuthConfig
    ├── jwt_signer.py                   ← Platform JWT signer (kid-rotated RS256)
    ├── jwks_cache.py                   ← OIDC JWKS cache (per issuer; TTL'd)
    ├── oidc_discovery.py               ← /.well-known/openid-configuration loader
    ├── pkce.py                         ← code_verifier / code_challenge helpers
    ├── claims.py                       ← claim extraction + amr/auth_time logic
    ├── bootstrap.py                    ← BootstrapManager (first-owner CLI flow)
    ├── api_keys.py                     ← ApiKeyVerifier
    ├── service_tokens.py               ← ServiceTokenSigner + ServiceTokenVerifier
    ├── middleware.py                   ← FastAPI middleware (verify access token)
    ├── jit_provisioner.py              ← Maps OIDC sub → platform user (creates if needed)
    ├── impl/
    │   ├── __init__.py
    │   └── oidc_provider.py            ← OidcAuthProvider — the only AbstractAuthProvider
    └── py.typed
└── tests/
    ├── unit/
    │   ├── test_jwt_signer.py
    │   ├── test_jwks_cache.py
    │   ├── test_pkce.py
    │   ├── test_claims.py
    │   ├── test_bootstrap.py
    │   ├── test_api_keys.py
    │   └── test_jit_provisioner.py
    └── integration/
        ├── test_authelia_round_trip.py     ← AutheliaContainer
        ├── test_keycloak_round_trip.py
        ├── test_dex_round_trip.py
        └── test_refresh_rotation.py
```

`★ Insight ─────────────────────────────────────`
Notice there's exactly one `impl/<x>.py` — `oidc_provider.py`. Per M3,
the provider-pattern doesn't carve auth into `LocalAuthProvider /
OidcAuthProvider / WorkOsAuthProvider` because **the IdP is a
deployment configuration, not a code variant**. Authelia, Keycloak, Dex,
Auth0, Okta all speak the same OIDC spec; there is one Python class
that talks to any of them. WorkOS / Clerk become **separate impl
files** in v1.1 only because their non-standard claim mappings make a
shared parent more painful than separate classes.
`─────────────────────────────────────────────────`

---

## 3. Public API

```python
# packages/auth/src/auth/__init__.py
"""auth — OIDC-only authentication."""

from auth.abc import AbstractAuthProvider
from auth.bootstrap import BootstrapManager, BootstrapToken
from auth.claims import ClaimsExtractor
from auth.errors import (
    ApiKeyInvalid, AuthError, BootstrapEmailMismatch,
    BootstrapTokenAlreadyConsumed, BootstrapTokenExpired,
    BootstrapTokenInvalid, IdTokenInvalidError, IdpUnavailable,
    MfaRequiredError, MfaStaleError, OidcDiscoveryFailed,
    OidcNonceMismatch, OidcStateMismatch, RefreshTokenReuseDetected,
    ServiceTokenInvalid, TokenInvalidError, UserSuspended,
    WorkspaceMembershipMissing,
)
from auth.jit_provisioner import JitProvisioner
from auth.jwt_signer import JwtSigner
from auth.middleware import auth_middleware
from auth.service_tokens import ServiceTokenSigner, ServiceTokenVerifier
from auth.settings import AuthSettings
from auth.types import AuthenticatedSubject, OidcMetadata

__all__ = [
    "AbstractAuthProvider", "ApiKeyInvalid", "AuthError",
    "AuthSettings", "AuthenticatedSubject", "BootstrapManager",
    "BootstrapToken", "BootstrapEmailMismatch",
    "BootstrapTokenAlreadyConsumed", "BootstrapTokenExpired",
    "BootstrapTokenInvalid", "ClaimsExtractor", "IdTokenInvalidError",
    "IdpUnavailable", "JitProvisioner", "JwtSigner", "MfaRequiredError",
    "MfaStaleError", "OidcDiscoveryFailed", "OidcMetadata",
    "OidcNonceMismatch", "OidcStateMismatch", "RefreshTokenReuseDetected",
    "ServiceTokenInvalid", "ServiceTokenSigner", "ServiceTokenVerifier",
    "TokenInvalidError", "UserSuspended", "WorkspaceMembershipMissing",
    "auth_middleware",
]
```

---

## 4. Value objects

```python
# packages/auth/src/auth/types.py
from __future__ import annotations
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from core_types.ids import UserId, WorkspaceId
from core_types.tenant import RbacRole, Region


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthenticatedSubject:
    """The verified identity behind a request.

    Populated either by `AbstractAuthProvider.verify_token` (Bearer JWT),
    `verify_api_key` (sk_live_...), or `verify_service_token` (aud=internal).

    Note: there is NO password_hash, NO mfa_secret. Identity comes from
    OIDC; we keep just enough to drive authz.
    """
    user_id: UserId
    workspace_id: WorkspaceId | None
    email: str
    display_name: str
    auth_method: str                                # 'oidc' | 'service' | 'api_key'
    idp_issuer: str | None = None                   # None for service / api_key
    idp_subject: str | None = None
    issued_at: int = 0
    expires_at: int = 0
    mfa_satisfied: bool = False                     # derived from `amr` / `acr`
    auth_time: int = 0                              # OIDC `auth_time` (epoch)
    region: Region = Region.US
    rbac_roles: tuple[RbacRole, ...] = field(default_factory=tuple)
    scopes: tuple[str, ...] = field(default_factory=tuple)
    raw_claims: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class OidcMetadata:
    """Discovered from /.well-known/openid-configuration."""
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    userinfo_endpoint: str
    jwks_uri: str
    end_session_endpoint: str | None
    response_types_supported: Sequence[str]
    grant_types_supported: Sequence[str]
    code_challenge_methods_supported: Sequence[str]
    discovered_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class TokenPair:
    """Returned from login / refresh."""
    access_token: str
    refresh_token: str
    expires_in: int                                 # seconds
    subject: AuthenticatedSubject
```

---

## 5. The Protocol

Already specified in `architecture/09-security.md` §2.1. Repeated here
as the canonical Python signature (this is what an engineer copies into
`abc.py`):

```python
# packages/auth/src/auth/abc.py
from __future__ import annotations

from abc import ABC, abstractmethod

from auth.types import AuthenticatedSubject, TokenPair


class AbstractAuthProvider(ABC):
    """OIDC-backed AuthN with platform-issued access/refresh tokens.

    Async safety:   ✅
    Thread safety:  ✅
    """

    @abstractmethod
    async def begin_login(self, *, redirect_uri: str, state: str) -> str:
        """Return the OIDC authorization URL to redirect the browser to.

        Generates PKCE code_verifier internally and stores it under the
        `state` key (Redis, 10-minute TTL). The browser submits `state`
        on callback; we look up the verifier to complete the exchange.

        Args:
            redirect_uri: must match a registered URI on the IdP.
            state: opaque CSRF token + optional bootstrap-token piggyback.
        """

    @abstractmethod
    async def complete_login(
        self, *, code: str, state: str,
    ) -> TokenPair:
        """Exchange OIDC code for tokens; verify ID token; mint platform tokens.

        Side effects:
            - Verifies ID token signature (JWKS-cached) + nonce + aud + iss.
            - JIT-creates `users` row if (idp_issuer, idp_subject) is new.
            - If state carries a bootstrap token → calls
              BootstrapManager.try_consume; on success the user gets
              `owner` membership in the bootstrap's workspace.
            - Inserts a `refresh_tokens` row in a fresh family.

        Raises:
            OidcStateMismatch, OidcNonceMismatch, IdTokenInvalidError,
            IdpUnavailable, OidcDiscoveryFailed.
        """

    @abstractmethod
    async def verify_token(self, token: str) -> AuthenticatedSubject:
        """Verify a platform-issued access JWT (does NOT call the IdP).

        Used on every API request. Expected aud is configurable per
        service ('studio-api', 'runner', 'hitl-gateway').

        Raises:
            TokenInvalidError.
        """

    @abstractmethod
    async def refresh_token(self, refresh_token: str) -> TokenPair:
        """Rotate refresh token + issue new access token.

        Side effects:
            - Re-checks `users.status`.
            - If last_idp_check_at > 5 min ago → calls IdP userinfo.
              On 401 from IdP → sets users.status = 'suspended' and raises.
            - Marks the old refresh-token row as `rotated_at = now`.
            - Inserts a new refresh-token row in the same family.

        Raises:
            RefreshTokenReuseDetected, UserSuspended, IdpUnavailable.
        """

    @abstractmethod
    async def logout(self, subject: AuthenticatedSubject) -> str:
        """Revoke server-side state and return the IdP's logout URL.

        Q59 [DECIDED] OIDC RP-Initiated Logout: revokes the refresh-
        token family then returns
        `<end_session_endpoint>?id_token_hint=<...>&post_logout_redirect_uri=<...>`.
        """

    @abstractmethod
    async def verify_api_key(self, key: str) -> AuthenticatedSubject:
        """Verify `sk_live_<32 chars>` API key.

        Raises:
            ApiKeyInvalid.
        """

    @abstractmethod
    async def verify_service_token(self, token: str) -> AuthenticatedSubject:
        """Verify a service-to-service JWT (aud=internal).

        Raises:
            ServiceTokenInvalid.
        """
```

---

## 6. The settings

```python
# packages/auth/src/auth/settings.py
from __future__ import annotations
from pydantic_settings import BaseSettings, SettingsConfigDict


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUILDER_AUTH__",
        env_nested_delimiter="__",
        frozen=True,
    )

    # ── OIDC issuer config (Q54: single per instance) ────────────────
    oidc_issuer: str                                # e.g. "https://auth.acme.example/"
    oidc_client_id: str
    oidc_client_secret: str | None = None           # public clients OK to leave null
    oidc_redirect_uri: str = "http://localhost:8080/auth/callback"
    oidc_scopes: str = "openid email profile"
    oidc_post_logout_redirect_uri: str = "http://localhost:8080/login"

    # ── Platform JWT signing ─────────────────────────────────────────
    jwt_signing_key_path: str = "./.builder-data/secrets/jwt-signing.age"
    access_token_ttl_seconds: int = 900             # 15 min
    refresh_token_ttl_seconds: int = 30 * 86400     # 30 days
    service_token_ttl_seconds: int = 300            # 5 min

    # ── MFA policy ───────────────────────────────────────────────────
    mfa_stale_after_seconds: int = 300              # auth_time threshold
    require_mfa_for_admin_actions: bool = True

    # ── Bootstrap ────────────────────────────────────────────────────
    bootstrap_token_ttl_seconds: int = 86400        # 24h
    enable_bootstrap_cli: bool = True

    # ── JWKS caching ─────────────────────────────────────────────────
    jwks_cache_ttl_seconds: int = 3600              # 1h; invalidate on kid miss

    # ── Refresh-token binding (Q37 default loose) ────────────────────
    refresh_strict_binding: bool = False            # bind to (IP/24, UA) when True
```

---

## 7. The OidcAuthProvider implementation skeleton

```python
# packages/auth/src/auth/impl/oidc_provider.py
from __future__ import annotations
import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import jwt
from providify import Inject, PostConstruct, Singleton

from auth.abc import AbstractAuthProvider
from auth.bootstrap import BootstrapManager
from auth.claims import ClaimsExtractor
from auth.errors import (
    IdpUnavailable, IdTokenInvalidError, OidcDiscoveryFailed,
    OidcNonceMismatch, OidcStateMismatch, RefreshTokenReuseDetected,
    TokenInvalidError, UserSuspended,
)
from auth.jit_provisioner import JitProvisioner
from auth.jwks_cache import JwksCache
from auth.jwt_signer import JwtSigner
from auth.oidc_discovery import OidcDiscoveryClient
from auth.pkce import PkceState, generate_pkce_pair
from auth.settings import AuthSettings
from auth.types import AuthenticatedSubject, OidcMetadata, TokenPair
from kms.abc import AbstractKmsEncryptor
from persistence.repositories.shared.refresh_token_repository import RefreshTokenRepository
from persistence.repositories.shared.user_repository import UserRepository
from providify_extensions.qualifiers import OidcAuth


_logger = logging.getLogger(__name__)


@Singleton(qualifier=OidcAuth)
class OidcAuthProvider(AbstractAuthProvider):
    """OIDC-only auth provider. Works against any OIDC-compliant IdP.

    DESIGN: platform tokens are NOT OIDC tokens
        ✅ verify_token() doesn't call the IdP — local JWT verification only.
        ✅ Access tokens have our own claims (wsp, wsp_role, scopes) baked in.
        ✅ TTL decoupled from IdP token TTL.
        ❌ A platform-side suspension only takes effect at the next
           refresh (≤ 15 min default).
        Alternative: pass-through OIDC tokens. Rejected because every
        request would need a JWKS fetch (expensive) and we couldn't
        embed our wsp/role claims.
    """

    def __init__(
        self,
        settings: Inject[AuthSettings],
        signer: Inject[JwtSigner],
        jwks: Inject[JwksCache],
        discovery: Inject[OidcDiscoveryClient],
        users: Inject[UserRepository],
        refresh_tokens: Inject[RefreshTokenRepository],
        bootstrap: Inject[BootstrapManager],
        jit: Inject[JitProvisioner],
        claims: Inject[ClaimsExtractor],
        pkce_store: Inject["PkceStore"],
    ) -> None:
        self._s = settings
        self._signer = signer
        self._jwks = jwks
        self._discovery = discovery
        self._users = users
        self._refresh = refresh_tokens
        self._bootstrap = bootstrap
        self._jit = jit
        self._claims = claims
        self._pkce_store = pkce_store
        self._http: httpx.AsyncClient | None = None
        self._metadata: OidcMetadata | None = None

    @PostConstruct
    async def initialize(self) -> None:
        self._http = httpx.AsyncClient(timeout=10.0)
        try:
            self._metadata = await self._discovery.fetch(self._s.oidc_issuer)
        except Exception as e:
            raise OidcDiscoveryFailed(self._s.oidc_issuer, str(e)) from e
        _logger.info("oidc provider initialized",
                     extra={"issuer": self._metadata.issuer})

    async def begin_login(self, *, redirect_uri: str, state: str) -> str:
        pair = generate_pkce_pair()
        await self._pkce_store.save(state, pair, ttl_seconds=600)
        params = {
            "client_id": self._s.oidc_client_id,
            "response_type": "code",
            "scope": self._s.oidc_scopes,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": pair.challenge,
            "code_challenge_method": "S256",
            "nonce": pair.nonce,
        }
        from urllib.parse import urlencode
        return f"{self._metadata.authorization_endpoint}?{urlencode(params)}"

    async def complete_login(self, *, code: str, state: str) -> TokenPair:
        pkce = await self._pkce_store.consume(state)
        if pkce is None:
            raise OidcStateMismatch("State not found in PKCE store.")
        token_response = await self._exchange_code(code, pkce)
        id_claims = await self._verify_id_token(token_response["id_token"], pkce.nonce)
        # JIT user provisioning
        user_row = await self._jit.provision_or_update(
            issuer=self._metadata.issuer,
            id_token_claims=id_claims,
        )
        # Bootstrap consumption (if state carries a bootstrap token)
        if pkce.bootstrap_token is not None:
            await self._bootstrap.try_consume(
                token=pkce.bootstrap_token,
                expected_email=user_row.email,
                idp_subject=id_claims["sub"],
                user_id=user_row.id,
            )
        # Re-fetch the user with their workspace memberships
        subject = await self._build_subject(user_row, id_claims)
        access = self._signer.sign_access_token(subject, ttl=self._s.access_token_ttl_seconds)
        refresh = await self._mint_refresh_token(user_row.id)
        return TokenPair(
            access_token=access, refresh_token=refresh.token,
            expires_in=self._s.access_token_ttl_seconds, subject=subject,
        )

    async def verify_token(self, token: str) -> AuthenticatedSubject:
        try:
            payload = self._signer.verify(token)
        except jwt.PyJWTError as e:
            raise TokenInvalidError(str(e)) from e
        # Construct subject from payload (sync, no DB hit)
        return self._claims.subject_from_platform_jwt(payload)

    async def refresh_token(self, refresh_token: str) -> TokenPair:
        token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
        row = await self._refresh.find_by_hash(token_hash)
        if row is None or row.revoked:
            raise TokenInvalidError("Refresh token unknown or revoked.")
        if row.rotated_at is not None:
            # Reuse detected — burn the family
            await self._refresh.revoke_family(row.family_id)
            raise RefreshTokenReuseDetected(
                f"Refresh family {row.family_id} reused; revoking all tokens.",
            )
        if row.expires_at < datetime.now(timezone.utc):
            raise TokenInvalidError("Refresh token expired.")
        # Verify user is still active (platform AND IdP side)
        user = await self._users.get(row.user_id)
        if user.status != "active":
            raise UserSuspended(f"User {user.id} is {user.status}.")
        if (datetime.now(timezone.utc) - (user.last_idp_check_at or datetime.min.replace(tzinfo=timezone.utc))
                > timedelta(seconds=300)):
            await self._call_userinfo_or_suspend(user)
        # Rotate
        new_token = await self._refresh.rotate(row)
        subject = await self._build_subject(user, raw_claims={})
        access = self._signer.sign_access_token(subject, ttl=self._s.access_token_ttl_seconds)
        return TokenPair(
            access_token=access, refresh_token=new_token.token,
            expires_in=self._s.access_token_ttl_seconds, subject=subject,
        )

    async def logout(self, subject: AuthenticatedSubject) -> str:
        # Revoke entire refresh family (safe: we don't know which family
        # without the original token; revoke all for this user_id).
        await self._refresh.revoke_all_for_user(subject.user_id)
        if self._metadata.end_session_endpoint:
            from urllib.parse import urlencode
            params = {
                "post_logout_redirect_uri": self._s.oidc_post_logout_redirect_uri,
                "client_id": self._s.oidc_client_id,
            }
            return f"{self._metadata.end_session_endpoint}?{urlencode(params)}"
        return self._s.oidc_post_logout_redirect_uri

    async def verify_api_key(self, key: str) -> AuthenticatedSubject:
        # Delegated to ApiKeyVerifier — see api_keys.py
        from auth.api_keys import ApiKeyVerifier
        return await ApiKeyVerifier(...).verify(key)

    async def verify_service_token(self, token: str) -> AuthenticatedSubject:
        from auth.service_tokens import ServiceTokenVerifier
        return await ServiceTokenVerifier(...).verify(token)

    # ── helpers ─────────────────────────────────────────────────────
    async def _exchange_code(self, code: str, pkce: "PkceState") -> dict[str, Any]: ...
    async def _verify_id_token(self, token: str, expected_nonce: str) -> dict[str, Any]: ...
    async def _build_subject(self, user, raw_claims) -> AuthenticatedSubject: ...
    async def _mint_refresh_token(self, user_id) -> "RefreshTokenRow": ...
    async def _call_userinfo_or_suspend(self, user) -> None: ...
```

---

## 8. The JWT signer

```python
# packages/auth/src/auth/jwt_signer.py
from __future__ import annotations
import time
from typing import Any

import jwt
from providify import Inject, Singleton

from auth.settings import AuthSettings
from auth.types import AuthenticatedSubject
from kms.abc import AbstractKmsSigner


@Singleton
class JwtSigner:
    """Signs platform-issued JWTs with a kid-rotated RS256 key.

    The signing key is held by the KMS package (see `packages/kms`).
    JwtSigner just composes claims and asks KMS to sign.

    DESIGN: kid rotation
        ✅ Old kids stay in JWKS for grace period (default 24h)
        ✅ New tokens use the active kid only
        ✅ verify() walks JWKS to find the matching kid
    """

    def __init__(
        self, settings: Inject[AuthSettings], kms: Inject[AbstractKmsSigner],
    ) -> None:
        self._s = settings
        self._kms = kms

    def sign_access_token(
        self, subject: AuthenticatedSubject, *, ttl: int,
    ) -> str:
        now = int(time.time())
        payload = {
            "iss": "builder",
            "sub": str(subject.user_id),
            "aud": ["studio-api", "runner"],
            "iat": now,
            "exp": now + ttl,
            "jti": _new_jti(),
            "wsp": str(subject.workspace_id) if subject.workspace_id else None,
            "wsp_role": subject.rbac_roles[0].value if subject.rbac_roles else None,
            "auth_method": subject.auth_method,
            "idp_issuer": subject.idp_issuer,
            "idp_subject": subject.idp_subject,
            "auth_time": subject.auth_time,
            "amr": list(subject.raw_claims.get("amr", [])),
            "scopes": list(subject.scopes),
        }
        return self._kms.sign_jwt(payload, kid=self._kms.active_kid())

    def verify(self, token: str) -> dict[str, Any]:
        """Verify our own JWT against the local JWKS.

        Raises:
            jwt.PyJWTError on signature / aud / exp failures.
        """
        return self._kms.verify_jwt(token, audience=["studio-api", "runner"])
```

---

## 9. The JIT provisioner

```python
# packages/auth/src/auth/jit_provisioner.py
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any

from providify import Inject, Singleton

from persistence.repositories.shared.user_repository import UserRepository


@Singleton
class JitProvisioner:
    """Maps an OIDC ID token's claims to a platform `users` row.

    On first encounter of (idp_issuer, idp_subject), creates the row.
    On subsequent encounters, updates email / display_name / last_login_at.
    """

    def __init__(self, users: Inject[UserRepository]) -> None:
        self._users = users

    async def provision_or_update(
        self, *, issuer: str, id_token_claims: dict[str, Any],
    ) -> "UserRow":
        sub = id_token_claims["sub"]
        email = id_token_claims["email"]
        existing = await self._users.find_by_idp(issuer=issuer, subject=sub)
        if existing is not None:
            await self._users.update(
                existing.id,
                email=email,
                email_verified=bool(id_token_claims.get("email_verified", False)),
                display_name=id_token_claims.get("name") or existing.display_name,
                last_login_at=datetime.now(timezone.utc),
                last_idp_check_at=datetime.now(timezone.utc),
            )
            return existing
        return await self._users.insert(
            idp_issuer=issuer,
            idp_subject=sub,
            email=email,
            email_verified=bool(id_token_claims.get("email_verified", False)),
            display_name=id_token_claims.get("name") or "",
            avatar_url=id_token_claims.get("picture"),
            status="active",
            last_login_at=datetime.now(timezone.utc),
            last_idp_check_at=datetime.now(timezone.utc),
        )
```

---

## 10. The bootstrap manager

```python
# packages/auth/src/auth/bootstrap.py
from __future__ import annotations
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from providify import Inject, Singleton

from auth.errors import (
    BootstrapEmailMismatch, BootstrapTokenAlreadyConsumed,
    BootstrapTokenExpired, BootstrapTokenInvalid,
)
from core_types.ids import UserId, WorkspaceId
from persistence.repositories.shared.bootstrap_token_repository import (
    BootstrapTokenRepository,
)
from persistence.repositories.shared.workspace_member_repository import (
    WorkspaceMemberRepository,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BootstrapToken:
    workspace_id: WorkspaceId
    email: str
    token_plain: str                                # only at creation; never stored
    expires_at: datetime


@Singleton
class BootstrapManager:
    """Implements the `builder bootstrap-owner` flow.

    Workflow:
        1. CLI calls create() with workspace_name + owner_email.
        2. Returns a BootstrapToken; caller prints / emails it.
        3. User clicks the link, OIDC login carries token in `state`.
        4. complete_login calls try_consume() which verifies email match
           and inserts workspace_membership(role=owner).
    """

    def __init__(
        self,
        bootstraps: Inject[BootstrapTokenRepository],
        members: Inject[WorkspaceMemberRepository],
    ) -> None:
        self._bootstraps = bootstraps
        self._members = members

    async def create(
        self, *, workspace_id: WorkspaceId, email: str,
        ttl_seconds: int = 86400, created_by: UserId | None = None,
    ) -> BootstrapToken:
        token_plain = "bs_" + secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token_plain.encode()).hexdigest()
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
        await self._bootstraps.insert(
            workspace_id=workspace_id, email=email,
            token_hash=token_hash, expires_at=expires_at,
            created_by=created_by,
        )
        return BootstrapToken(
            workspace_id=workspace_id, email=email,
            token_plain=token_plain, expires_at=expires_at,
        )

    async def try_consume(
        self, *,
        token: str,
        expected_email: str,
        idp_subject: str,
        user_id: UserId,
    ) -> None:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        row = await self._bootstraps.find_by_hash(token_hash)
        if row is None:
            raise BootstrapTokenInvalid()
        if row.consumed_at is not None:
            raise BootstrapTokenAlreadyConsumed()
        if row.expires_at < datetime.now(timezone.utc):
            raise BootstrapTokenExpired()
        if row.email.lower() != expected_email.lower():
            raise BootstrapEmailMismatch(
                f"Token expects {row.email!r}, OIDC returned {expected_email!r}.",
            )
        # Atomic: mark consumed + insert membership
        await self._bootstraps.mark_consumed(
            row.id, idp_subject=idp_subject, user_id=user_id,
        )
        await self._members.insert(
            workspace_id=row.workspace_id, user_id=user_id, role="owner",
        )
```

---

## 11. The middleware

```python
# packages/auth/src/auth/middleware.py
from __future__ import annotations
import logging
from typing import Awaitable, Callable

from fastapi import Request, Response

from auth.abc import AbstractAuthProvider
from auth.errors import ApiKeyInvalid, ServiceTokenInvalid, TokenInvalidError
from authz.types import AuthzSubject
from core_types.tenant import TenantContext


_logger = logging.getLogger(__name__)


async def auth_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Verifies the inbound credential (Bearer JWT, API key, or service token).

    Sets `request.state.subject` (AuthzSubject) and opens the
    @RequestScoped scope with TenantContext bound. Skips entirely for
    `/auth/*` and `/health` routes (configurable).
    """
    if _is_public_route(request.url.path):
        return await call_next(request)

    auth_header = request.headers.get("authorization", "")
    api_key = request.headers.get("x-api-key", "")
    container = request.app.state.container
    provider = container.get(AbstractAuthProvider)

    try:
        if api_key:
            subject = await provider.verify_api_key(api_key)
        elif auth_header.lower().startswith("bearer "):
            token = auth_header[7:]
            # Check audience: 'internal' = service token; else = user token
            if _is_service_token(token):
                subject = await provider.verify_service_token(token)
            else:
                subject = await provider.verify_token(token)
        else:
            return _unauthorized()
    except (TokenInvalidError, ApiKeyInvalid, ServiceTokenInvalid) as e:
        return _unauthorized(reason=e.message)

    # Build AuthzSubject + TenantContext
    authz_subject, tenant_ctx = _to_authz_and_tenant(subject)
    request.state.subject = authz_subject
    async with container.arequest():
        container.set_scoped(TenantContext, tenant_ctx)
        # apply search_path via TenantSchemaRouter (per persistence pkg)
        return await call_next(request)
```

---

## 12. The DI Configuration

```python
# packages/auth/src/auth/di.py
from providify import Configuration, Inject, PostConstruct, Provider, Singleton

from auth.abc import AbstractAuthProvider
from auth.bootstrap import BootstrapManager
from auth.claims import ClaimsExtractor
from auth.impl.oidc_provider import OidcAuthProvider
from auth.jit_provisioner import JitProvisioner
from auth.jwks_cache import JwksCache
from auth.jwt_signer import JwtSigner
from auth.oidc_discovery import OidcDiscoveryClient
from auth.service_tokens import ServiceTokenSigner, ServiceTokenVerifier
from auth.settings import AuthSettings
from kms.abc import AbstractKmsSigner
from persistence.repositories.shared.bootstrap_token_repository import (
    BootstrapTokenRepository,
)
from persistence.repositories.shared.refresh_token_repository import RefreshTokenRepository
from persistence.repositories.shared.user_repository import UserRepository
from persistence.repositories.shared.workspace_member_repository import (
    WorkspaceMemberRepository,
)
from settings.loader import load_settings


@Configuration
class AuthSettingsConfig:
    @Provider(singleton=True)
    def settings(self) -> AuthSettings:
        import os
        return load_settings(AuthSettings, profile=os.environ["BUILDER_PROFILE"])


@Configuration
class AuthConfig:
    """OIDC-only AuthN wiring."""

    def __init__(
        self,
        settings: Inject[AuthSettings],
        kms: Inject[AbstractKmsSigner],
        users: Inject[UserRepository],
        refresh_tokens: Inject[RefreshTokenRepository],
        bootstraps: Inject[BootstrapTokenRepository],
        members: Inject[WorkspaceMemberRepository],
    ) -> None:
        self._s = settings
        self._kms = kms
        self._users = users
        self._refresh = refresh_tokens
        self._bootstraps = bootstraps
        self._members = members

    @Provider(singleton=True)
    def jwt_signer(self) -> JwtSigner:
        return JwtSigner(self._s, self._kms)

    @Provider(singleton=True)
    def jwks_cache(self) -> JwksCache:
        return JwksCache(ttl_seconds=self._s.jwks_cache_ttl_seconds)

    @Provider(singleton=True)
    def oidc_discovery(self, jwks: Inject[JwksCache]) -> OidcDiscoveryClient:
        return OidcDiscoveryClient(jwks=jwks)

    @Provider(singleton=True)
    def jit_provisioner(self) -> JitProvisioner:
        return JitProvisioner(self._users)

    @Provider(singleton=True)
    def claims_extractor(self) -> ClaimsExtractor:
        return ClaimsExtractor(self._s)

    @Provider(singleton=True)
    def bootstrap_manager(self) -> BootstrapManager:
        return BootstrapManager(self._bootstraps, self._members)

    @Provider(singleton=True)
    def service_token_signer(self) -> ServiceTokenSigner:
        return ServiceTokenSigner(self._s, self._kms)

    @Provider(singleton=True)
    def service_token_verifier(self) -> ServiceTokenVerifier:
        return ServiceTokenVerifier(self._s, self._kms)

    @Provider(singleton=True)
    def auth_provider(
        self,
        signer: Inject[JwtSigner],
        jwks: Inject[JwksCache],
        discovery: Inject[OidcDiscoveryClient],
        bootstrap: Inject[BootstrapManager],
        jit: Inject[JitProvisioner],
        claims: Inject[ClaimsExtractor],
    ) -> AbstractAuthProvider:
        # PkceStore is per-process; backed by Redis.
        from auth.pkce import PkceStore
        pkce_store = PkceStore(...)   # Redis-backed
        return OidcAuthProvider(
            self._s, signer, jwks, discovery,
            self._users, self._refresh, bootstrap, jit, claims, pkce_store,
        )
```

---

## 13. Connection points

| Imported by | Uses |
|---|---|
| `studio-api` (every route via middleware) | `auth_middleware`, `verify_token`, `verify_api_key` |
| `runner` (every endpoint) | `auth_middleware`, `verify_service_token` |
| `hitl-gateway` | `auth_middleware`, `verify_token` |
| `authz` | `AuthenticatedSubject` (consumed via `current_subject`) |
| `audit` | `AuthenticatedSubject` (subject identity in audit events) |
| `tools/cli` (`builder bootstrap-owner`) | `BootstrapManager.create` |

| Imports | Purpose |
|---|---|
| `core_types` | `UserId`, `WorkspaceId`, `TenantContext`, `RbacRole` |
| `kms` | JWT signing key (RS256), kid rotation |
| `persistence` | `UserRepository`, `RefreshTokenRepository`, `BootstrapTokenRepository` |
| `secrets_store` | JWKS local-cache fallback (when offline) |

`auth` imports from: `core_types`, `providify_extensions`, `kms`,
`persistence`, `secrets_store`. Plus `pyjwt`, `httpx` (third-party).

---

## 14. Tests

| File | Asserts |
|---|---|
| `unit/test_jwt_signer.py` | sign + verify round-trip; aud check; expired token rejected |
| `unit/test_jwks_cache.py` | TTL eviction; kid miss triggers refetch |
| `unit/test_pkce.py` | code_verifier → S256 challenge canonical |
| `unit/test_claims.py` | OIDC `amr` → `mfa_satisfied`; `auth_time` extraction |
| `unit/test_bootstrap.py` | create + consume; email mismatch raises; expired raises; double-consume raises |
| `unit/test_api_keys.py` | sk_live verification; revoked rejected |
| `unit/test_jit_provisioner.py` | first encounter creates; second updates; idempotent |
| `integration/test_authelia_round_trip.py` | full OIDC code+PKCE flow against real Authelia |
| `integration/test_keycloak_round_trip.py` | same against Keycloak |
| `integration/test_dex_round_trip.py` | same against Dex |
| `integration/test_refresh_rotation.py` | rotate succeeds; reuse detected; family revoked |

The Authelia / Keycloak / Dex containers are the **conformance suite**
for the OIDC provider — every spec-compliant IdP must round-trip
identically through `OidcAuthProvider`.

---

## 15. Operational notes

- **JWKS caching:** TTL 1h; on `kid` miss we re-fetch immediately
  (handles IdP key rotation gracefully).
- **OIDC discovery caching:** fetched once at `@PostConstruct`; refreshed
  every 24h via a small background task. If discovery fails at startup,
  the service refuses to boot (fail loud).
- **Time skew:** we apply ±60s leeway when verifying `iat`/`exp` to
  tolerate clock drift between the IdP and platform pods.
- **State store TTL:** PKCE state lives in Redis with 10-minute TTL.
  If the user takes longer than 10 minutes to log in, `OidcStateMismatch`
  with a friendly "session expired" message.
- **Signing key rotation:** annual default; kid rotates without
  downtime (old kid retained 7 days for in-flight tokens).

---

## 16. Adding a new IdP

The whole point of OIDC is that you don't add code to support a new
IdP — you change configuration:

```bash
BUILDER_AUTH__OIDC_ISSUER=https://login.acme.example/
BUILDER_AUTH__OIDC_CLIENT_ID=builder-platform
BUILDER_AUTH__OIDC_CLIENT_SECRET=...
```

If a vendor has non-standard claims (e.g., WorkOS `organization_id` for
SaaS), then in v1.1+ you create a separate impl:

```
packages/auth/src/auth/impl/workos_provider.py
```

…that subclasses `OidcAuthProvider` and overrides `_build_subject` to
read vendor-specific claims. The `@Qualifier` mechanism (`WorkOsAuth`)
selects it at deploy time. This is the only reason vendor-specific
classes exist.
