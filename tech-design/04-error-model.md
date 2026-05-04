# 04 — Error Model

> **Purpose:** Every exception in the codebase descends from a single
> root, `BuilderError`. This file defines the full hierarchy as Python
> code that compiles and runs (no pseudo-code). When you add an
> exception, you put it here first, then mirror it in the relevant
> package's `errors.py`.

---

## 1. The root

```python
# packages/core_types/src/core_types/errors.py
"""
core_types.errors
=================
Root of the platform exception hierarchy. Every package's errors.py
defines a `<PackageName>Error` subclass of `BuilderError`. Every concrete
error in the codebase descends from one of those package roots.

Catch rules (enforced by code review, not the linter):

  - In service code: catch the package's root error
    (e.g., LlmGatewayError) when handling a domain-level failure.
  - At process boundaries (FastAPI exception handlers, NATS message
    handlers): catch BuilderError to convert any platform error into
    a structured response.
  - NEVER catch bare Exception except in:
      - Top-level handlers that log + re-raise.
      - DLQ push paths that explicitly cannot raise.
"""

from __future__ import annotations

from typing import Any


class BuilderError(Exception):
    """Root of the entire platform exception hierarchy.

    Subclass per-package as ``<PackageName>Error``. Never raise this
    directly — always raise a concrete subclass.

    Attributes:
        message: Human-readable summary (set via ``__init__``).
        context: Optional structured context dict for logging / tracing.
        correlation_id: Optional request correlation id (set by middleware).
    """

    def __init__(
        self,
        message: str,
        *,
        context: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.context = context or {}
        self.correlation_id = correlation_id

    def to_dict(self) -> dict[str, Any]:
        """Structured form for HTTP responses, logs, and audit events."""
        return {
            "type": type(self).__name__,
            "message": self.message,
            "context": self.context,
            "correlation_id": self.correlation_id,
        }
```

---

## 2. Package-rooted error classes

Every package's `errors.py` follows this exact template:

```python
# packages/<pkg>/src/<pkg>/errors.py
from __future__ import annotations

from core_types.errors import BuilderError


class <Pkg>Error(BuilderError):
    """Base class for all <pkg> errors."""


# ── Concrete errors below ──────────────────────────────────────────────
```

The package root error class is the **only** thing exported from
`__init__.py` for catching purposes. Concrete subclasses are public for
**raising** but tend to be caught via the root.

---

## 3. Full hierarchy by package

The classes below are the full set as of v1. Each class has its raise
conditions documented.

### `core_types`

```python
# core_types.errors

class BuilderError(Exception): ...

class CorruptArtifactError(BuilderError):
    """An expected artifact (IR snapshot, generated file) is missing or malformed."""
    def __init__(self, artifact_id: str, reason: str) -> None:
        super().__init__(f"Artifact {artifact_id!r} is corrupt: {reason}",
                         context={"artifact_id": artifact_id, "reason": reason})
```

`CorruptArtifactError` is the only **non-package-rooted** concrete
error. It's a "data is broken regardless of which package noticed"
signal.

---

### `providify_extensions`

```python
# providify_extensions.errors

class ProvidifyExtensionsError(BuilderError):
    """Base class for providify-extensions errors."""

class InterceptorRegistrationError(ProvidifyExtensionsError):
    """An interceptor failed to register (missing target, duplicate marker, …)."""

class EventDispatchError(ProvidifyExtensionsError):
    """An @Observes handler raised; we wrap and re-raise to preserve trace."""
```

---

### `object_storage`

```python
# object_storage.errors

class ObjectStorageError(BuilderError):
    """Base class for object_storage errors."""

class ObjectNotFound(ObjectStorageError):
    """The requested key does not exist."""
    def __init__(self, key: str) -> None:
        super().__init__(f"Object not found: {key!r}", context={"key": key})
        self.key = key

class ObjectStoreUnavailable(ObjectStorageError):
    """Backend is unreachable or returned 5xx."""

class PresignedUrlInvalid(ObjectStorageError):
    """A presigned URL failed signature verification (LocalFsObjectStore)."""

class PresignedUrlExpired(ObjectStorageError):
    """A presigned URL is past its TTL."""

class IntegrityCheckFailed(ObjectStorageError):
    """ETag/SHA256 mismatch on read or migration verify."""
```

---

### `secrets_store`

```python
# secrets_store.errors

class SecretsStoreError(BuilderError): ...

class SecretNotFound(SecretsStoreError):
    def __init__(self, path: str) -> None:
        super().__init__(f"Secret not found: {path!r}", context={"path": path})
        self.path = path

class SecretsStoreUnavailable(SecretsStoreError): ...

class SecretAlreadyExists(SecretsStoreError): ...

class WorkspaceNamespaceError(SecretsStoreError):
    """Operation crossed a workspace namespace boundary (Vault namespaces)."""
```

---

### `kms`

```python
# kms.errors

class KmsError(BuilderError): ...

class KmsUnavailable(KmsError):
    """The KMS backend (Vault Transit, local age, etc.) is unreachable."""

class InvalidWrappedSecret(KmsError):
    """A wrapped blob failed unwrap (tampered, wrong key, version mismatch)."""

class KeyNotFoundError(KmsError):
    """Referenced key id does not exist (e.g., kid in JWT not in JWKS)."""

class SignatureVerificationFailed(KmsError): ...

class EncryptionFailed(KmsError): ...
class DecryptionFailed(KmsError): ...
```

---

### `messaging`

```python
# messaging.errors

class MessagingError(BuilderError): ...

class PublishFailed(MessagingError):
    """A publish to NATS / Redis / Kafka returned an error."""
    def __init__(self, topic: str, reason: str) -> None:
        super().__init__(f"Publish to {topic!r} failed: {reason}",
                         context={"topic": topic, "reason": reason})
        self.topic = topic

class SubscriptionFailed(MessagingError): ...

class ContractValidationError(MessagingError):
    """An incoming message did not match its expected envelope schema."""
```

---

### `observability`

```python
# observability.errors

class ObservabilityError(BuilderError): ...

class ExporterUnavailable(ObservabilityError): ...

class CircuitOpenError(ObservabilityError):
    """A CircuitBreaker rejected a call because the circuit is OPEN."""
    def __init__(self, name: str, state: str) -> None:
        super().__init__(f"Circuit {name!r} is {state}; call rejected.",
                         context={"name": name, "state": state})
        self.state = state

class BulkheadFullError(ObservabilityError):
    """A Bulkhead rejected a call because all permits are taken."""
    def __init__(self, name: str, max_concurrent: int) -> None:
        super().__init__(f"Bulkhead {name!r} full ({max_concurrent} permits).",
                         context={"name": name, "max_concurrent": max_concurrent})

class RetryExhausted(ObservabilityError):
    """A RetryInterceptor ran out of attempts."""
```

---

### `persistence`

```python
# persistence.errors

class PersistenceError(BuilderError): ...

class TenantSchemaMissing(PersistenceError):
    """Tried to operate on ws_<id> schema that doesn't exist."""

class TenantContextMissing(PersistenceError):
    """A query started without an active TenantContext (search_path unset)."""

class EntityNotFoundError(PersistenceError):
    def __init__(self, entity_type: type, pk: object) -> None:
        super().__init__(
            f"{entity_type.__name__} with pk={pk!r} not found",
            context={"entity_type": entity_type.__name__, "pk": str(pk)},
        )
        self.entity_type = entity_type
        self.pk = pk

class OptimisticLockError(PersistenceError):
    """An updated_at-based optimistic lock check failed."""

class IntegrityViolationError(PersistenceError):
    """Foreign key / unique / check constraint violation."""

class MigrationError(PersistenceError):
    """A migration failed to apply (shared or tenant scope)."""
```

---

### `auth`

Per **M3** [DECIDED] — OIDC-only authentication. `InvalidCredentials`
is removed (the IdP handles password mismatches; we never see them).
Several errors are added for OIDC-specific failure modes:

```python
# auth.errors

class AuthError(BuilderError): ...

# ── OIDC flow errors ────────────────────────────────────────────────
class OidcDiscoveryFailed(AuthError):
    """OIDC issuer's /.well-known/openid-configuration unreachable or malformed."""
    def __init__(self, issuer: str, reason: str) -> None:
        super().__init__(
            f"OIDC discovery failed for {issuer!r}: {reason}",
            context={"issuer": issuer, "reason": reason},
        )
        self.issuer = issuer

class IdpUnavailable(AuthError):
    """IdP is reachable for discovery but the token / userinfo endpoint failed."""

class OidcStateMismatch(AuthError):
    """The OIDC `state` parameter on callback didn't match the one we issued.
    Indicates either CSRF or browser-state corruption."""

class OidcNonceMismatch(AuthError):
    """The OIDC ID token's `nonce` claim didn't match. Replay-protection trip."""

class IdTokenInvalidError(AuthError):
    """ID token signature / aud / iss / exp / iat verification failed."""

# ── MFA — outsourced to the IdP, but we make policy decisions ────────
class MfaRequiredError(AuthError):
    """The action requires MFA but the OIDC `amr` claim doesn't include it.
    Caller redirects browser to /login with `acr_values=mfa` to step up."""

class MfaStaleError(AuthError):
    """OIDC `auth_time` is older than the policy threshold (default 5 min).
    Forces a re-authentication step-up."""

# ── Platform-side AuthN errors ──────────────────────────────────────
class TokenInvalidError(AuthError):
    """Our own access JWT signature, aud, or expiration check failed."""

class RefreshTokenReuseDetected(AuthError):
    """A refresh-token family detected reuse — the entire family is revoked.
    Standard rotation invariant; caller forces a fresh OIDC login."""

class UserSuspended(AuthError):
    """`users.status = 'suspended'` (platform-side OR detected via IdP 401)."""

class WorkspaceMembershipMissing(AuthError):
    """The verified user is not a member of the requested workspace.
    Returned when a JIT-provisioned user has no workspace yet OR when
    they explicitly request a workspace they don't belong to."""

# ── Bootstrap-flow errors ───────────────────────────────────────────
class BootstrapTokenInvalid(AuthError):
    """`builder bootstrap-owner` token doesn't match any pending row."""

class BootstrapTokenExpired(AuthError):
    """Bootstrap token TTL elapsed (default 24h)."""

class BootstrapTokenAlreadyConsumed(AuthError):
    """Bootstrap token was already used (single-use semantics)."""

class BootstrapEmailMismatch(AuthError):
    """The OIDC user's email doesn't match the bootstrap token's expected email."""

# ── API key / service token ─────────────────────────────────────────
class ApiKeyInvalid(AuthError):
    """`sk_live_...` API key not found or revoked."""

class ServiceTokenInvalid(AuthError):
    """Service-to-service JWT signature / aud failed verification."""
```

---

### `authz`

```python
# authz.errors

class AuthzError(BuilderError): ...

class AuthorizationDenied(AuthzError):
    """The check returned `allowed=False`. Subclasses below carry the why."""
    def __init__(
        self,
        subject_id: str,
        resource: str,
        action: str,
        reason: str,
        matched_rule_ids: tuple[int, ...],
    ) -> None:
        super().__init__(
            f"Subject {subject_id!r} not allowed to {action} on {resource!r}: {reason}",
            context={
                "subject_id": subject_id, "resource": resource,
                "action": action, "reason": reason,
                "matched_rule_ids": list(matched_rule_ids),
            },
        )
        self.subject_id = subject_id
        self.resource = resource
        self.action = action
        self.reason = reason
        self.matched_rule_ids = matched_rule_ids

class AbacConditionEvalError(AuthzError):
    """An ABAC condition expression failed to evaluate (syntax / unknown predicate)."""

class CasbinEnforcerLoadError(AuthzError):
    """Failed to materialize a workspace's Casbin enforcer."""

class AclGrantConflict(AuthzError):
    """An ACL grant conflicts with an existing one (same subject + resource + action)."""

class PolicySimulateError(AuthzError):
    """Simulate API received invalid input."""
```

---

### `audit`

```python
# audit.errors

class AuditError(BuilderError): ...

class AuditSinkUnavailable(AuditError): ...
class AuditEventValidationError(AuditError): ...
```

---

### `budget`

```python
# budget.errors

class BudgetError(BuilderError): ...

class BudgetExceededError(BudgetError):
    """Pre-call estimate or post-call account exceeded the policy."""
    def __init__(
        self,
        workspace_id: str,
        agent_version_id: str | None,
        limit_usd: float,
        spent_usd: float,
        policy_id: str,
    ) -> None:
        super().__init__(
            f"Budget exceeded: ${spent_usd:.4f} / ${limit_usd:.4f}",
            context={
                "workspace_id": workspace_id,
                "agent_version_id": agent_version_id,
                "limit_usd": limit_usd, "spent_usd": spent_usd,
                "policy_id": policy_id,
            },
        )
        self.workspace_id = workspace_id
        self.agent_version_id = agent_version_id
        self.limit_usd = limit_usd
        self.spent_usd = spent_usd
        self.policy_id = policy_id

class TokenEstimationFailed(BudgetError): ...
class BudgetStoreUnavailable(BudgetError): ...
```

---

### `credentials`

```python
# credentials.errors

class CredentialsError(BuilderError): ...

class CredentialNotFound(CredentialsError): ...
class CredentialAlreadyExists(CredentialsError): ...

class CredentialBootstrapError(CredentialsError):
    """The runner's bootstrap call failed; credentials unavailable for the agent."""

class CredentialExportNotAuthorized(CredentialsError):
    """ABAC / RBAC denied an export attempt at the credential level."""

class CredentialRotationInProgress(CredentialsError):
    """A rotation is already in progress; concurrent rotation rejected."""
```

---

### `dataset`

```python
# dataset.errors

class DatasetError(BuilderError): ...

class PiiRedactionFailed(DatasetError): ...
class DatasetWriteFailed(DatasetError): ...
class DatasetCaptureDisabled(DatasetError):
    """Capture path invoked but the agent has dataset_collection=False."""
```

---

### `guardrails`

```python
# guardrails.errors

class GuardrailsError(BuilderError): ...

class GuardrailViolation(GuardrailsError):
    """Input or output blocked by a guardrail."""
    def __init__(self, guard_kind: str, reason: str, payload_excerpt: str) -> None:
        super().__init__(
            f"Guardrail {guard_kind!r} blocked: {reason}",
            context={
                "guard_kind": guard_kind, "reason": reason,
                "payload_excerpt": payload_excerpt[:240],
            },
        )
        self.guard_kind = guard_kind
        self.reason = reason

class GuardrailTimeout(GuardrailsError):
    """A guardrail check exceeded its timeout (default 5s)."""
```

---

### `llm_gateway`

```python
# llm_gateway.errors

class LlmGatewayError(BuilderError): ...

class ProviderNotConfiguredError(LlmGatewayError):
    """A vendor is referenced but no AbstractLLMProvider is registered."""
    def __init__(self, vendor: str) -> None:
        super().__init__(f"LLM provider {vendor!r} not configured.",
                         context={"vendor": vendor})
        self.vendor = vendor

class VendorApiError(LlmGatewayError):
    """A vendor SDK returned a non-success response."""
    def __init__(self, vendor: str, status: int, body: str) -> None:
        super().__init__(
            f"{vendor!r} API error {status}: {body[:240]}",
            context={"vendor": vendor, "status": status, "body": body[:240]},
        )
        self.vendor = vendor
        self.status = status

class StreamInterruptedError(LlmGatewayError):
    """Streaming response disconnected before completion."""

class ModelNotSupportedError(LlmGatewayError):
    """Requested model id is not supported by the resolved provider."""
```

---

### `memory`

```python
# memory.errors

class MemoryError(BuilderError): ...

class VectorStoreUnavailable(MemoryError): ...
class EmbedderUnavailable(MemoryError): ...
class NamespaceNotFound(MemoryError): ...
class DimensionMismatch(MemoryError):
    """An incoming vector dimension doesn't match the namespace's embedder."""
```

---

### `mcp_client`

```python
# mcp_client.errors

class McpClientError(BuilderError): ...

class McpServerUnreachable(McpClientError): ...
class McpProtocolError(McpClientError):
    """The MCP server responded with a malformed Streamable HTTP frame."""
class McpToolNotFoundError(McpClientError):
    def __init__(self, server: str, tool: str) -> None:
        super().__init__(f"MCP server {server!r} has no tool {tool!r}.",
                         context={"server": server, "tool": tool})
class McpAuthError(McpClientError): ...
```

---

### `compiler`

```python
# compiler.errors

class CompilerError(BuilderError): ...

class CompileError(CompilerError):
    """A compile step produced one or more diagnostics with severity=error."""
    def __init__(self, diagnostics: list[CompilerDiagnostic]) -> None:
        super().__init__(
            f"Compile failed with {len(diagnostics)} error(s).",
            context={"diagnostics": [d.to_dict() for d in diagnostics]},
        )
        self.diagnostics = diagnostics

class CycleError(CompilerError):
    """A graph contains a cycle in its synchronous chain."""

class TypeMismatchError(CompilerError):
    """An edge's data type doesn't match the consumer port's schema."""

class ScopeLeakError(CompilerError):
    """A node references state owned by an unreachable scope."""

class UnknownCredentialReferenceError(CompilerError):
    """A node's credential_ref doesn't match any credential metadata row."""

class UnknownToolReferenceError(CompilerError): ...
```

`CompilerDiagnostic` is a frozen dataclass (defined in
`compiler.diagnostics`). The `CompileError` carries them as a list so
the caller can render all errors at once.

---

### `codegen`

```python
# codegen.errors

class CodegenError(BuilderError): ...

class BackendNotRegisteredError(CodegenError):
    def __init__(self, name: str) -> None:
        super().__init__(f"Codegen backend {name!r} is not registered.",
                         context={"name": name})
        self.name = name

class UnsupportedFeatureError(CodegenError):
    """The selected backend does not support a feature used by the IR."""
    def __init__(self, backend: str, feature: str) -> None:
        super().__init__(
            f"Backend {backend!r} does not support {feature!r}.",
            context={"backend": backend, "feature": feature},
        )

class TemplateRenderError(CodegenError): ...

class CodeExecuteUnsupportedError(CodegenError):
    """v1 stub: code_execute nodes raise this at codegen time."""
```

---

### `runner_core`

```python
# runner_core.errors

class RunnerCoreError(BuilderError): ...

class AgentNotLoadedError(RunnerCoreError):
    def __init__(self, agent_version_id: str) -> None:
        super().__init__(
            f"Agent {agent_version_id!r} not loaded by this runner.",
            context={"agent_version_id": agent_version_id},
        )

class ExecutionTimeoutError(RunnerCoreError): ...
class HitlTimeoutError(RunnerCoreError): ...
class CheckpointMissingError(RunnerCoreError):
    """A resume call referenced a checkpoint id that doesn't exist."""

class MediatedCallNotPermitted(RunnerCoreError):
    """The agent attempted a tool/sub-agent/MCP call not permitted by the IR or authz."""

class StateGraphBuildError(RunnerCoreError):
    """Constructing the LangGraph StateGraph from IR failed (programmer error or stale binding)."""
```

---

### `a2a`

```python
# a2a.errors

class A2aError(BuilderError): ...

class AgentCardFetchError(A2aError): ...
class AgentCardSignatureError(A2aError): ...
class TaskNotFound(A2aError): ...
class TaskExpiredError(A2aError): ...
class A2aProtocolError(A2aError):
    """Incoming JSON-RPC frame violates the spec."""
```

---

### `openai_compat`

```python
# openai_compat.errors

class OpenAiCompatError(BuilderError): ...

class InvalidChatRequest(OpenAiCompatError): ...
class StreamingNotSupported(OpenAiCompatError): ...
class ToolCallMappingError(OpenAiCompatError):
    """Could not map an incoming OpenAI tool_call into our IR tool format."""
```

---

## 4. Mapping to HTTP status codes

Service-level FastAPI exception handlers map errors to status codes.
The mapping is centralized in `services/<svc>/src/<svc>/exception_handlers.py`:

```python
ERROR_TO_STATUS: Final[dict[type[BuilderError], int]] = {
    # 400 — request shape problems
    InvalidChatRequest:               400,
    CompileError:                     400,
    AbacConditionEvalError:           400,
    AuditEventValidationError:        400,
    PolicySimulateError:              400,

    # 401 — not authenticated
    TokenInvalidError:                401,
    IdTokenInvalidError:              401,
    RefreshTokenReuseDetected:        401,
    OidcStateMismatch:                401,
    OidcNonceMismatch:                401,
    ApiKeyInvalid:                    401,
    ServiceTokenInvalid:              401,
    BootstrapTokenInvalid:            401,
    BootstrapTokenExpired:            401,
    BootstrapTokenAlreadyConsumed:    401,
    BootstrapEmailMismatch:           401,

    # 403 — authenticated but not allowed
    AuthorizationDenied:              403,
    MfaRequiredError:                 403,
    MfaStaleError:                    403,
    UserSuspended:                    403,
    WorkspaceMembershipMissing:       403,
    CredentialExportNotAuthorized:    403,
    GuardrailViolation:               403,
    MediatedCallNotPermitted:         403,

    # 404 — not found
    EntityNotFoundError:              404,
    ObjectNotFound:                   404,
    SecretNotFound:                   404,
    AgentNotLoadedError:              404,
    TaskNotFound:                     404,
    CheckpointMissingError:           404,
    NamespaceNotFound:                404,
    McpToolNotFoundError:             404,
    BackendNotRegisteredError:        404,

    # 409 — conflict
    OptimisticLockError:              409,
    AclGrantConflict:                 409,
    CredentialAlreadyExists:          409,
    SecretAlreadyExists:              409,
    CredentialRotationInProgress:     409,

    # 410 — gone
    TaskExpiredError:                 410,
    PresignedUrlExpired:              410,

    # 422 — semantically invalid
    DimensionMismatch:                422,
    UnsupportedFeatureError:          422,
    ContractValidationError:          422,
    ToolCallMappingError:             422,

    # 429 — rate limited
    BudgetExceededError:              429,
    BulkheadFullError:                429,

    # 502 — upstream
    VendorApiError:                   502,
    McpServerUnreachable:             502,
    StreamInterruptedError:           502,

    # 503 — temporarily unavailable
    ObjectStoreUnavailable:           503,
    SecretsStoreUnavailable:          503,
    KmsUnavailable:                   503,
    IdpUnavailable:                   503,
    OidcDiscoveryFailed:              503,
    AuditSinkUnavailable:             503,
    BudgetStoreUnavailable:           503,
    VectorStoreUnavailable:           503,
    EmbedderUnavailable:              503,
    ExporterUnavailable:              503,
    CircuitOpenError:                 503,

    # 504 — timeout
    ExecutionTimeoutError:            504,
    GuardrailTimeout:                 504,
    HitlTimeoutError:                 504,
    RetryExhausted:                   504,
}


@app.exception_handler(BuilderError)
async def builder_error_handler(request: Request, exc: BuilderError) -> JSONResponse:
    status = _resolve_status(type(exc))   # walks MRO to find best match
    body = exc.to_dict()
    body["error"] = type(exc).__name__   # alias for OpenAPI clients
    return JSONResponse(content=body, status_code=status)
```

The handler walks the MRO when an exact match isn't found, so a new
subclass automatically inherits its parent's status code. Subclasses
that need a different status add an explicit row.

---

## 5. Raise vs return — the rules

### Raise when:

- Domain invariant violated (`ScopeLeakError`, `OptimisticLockError`).
- External system failed (`McpServerUnreachable`, `KmsUnavailable`).
- Authentication / authorization rejected (`AuthorizationDenied`).
- A precondition failed at a service boundary (`InvalidChatRequest`).

### Return a Result-like value when:

- Operation is **inherently** allowed to fail and the caller wants
  both the "found" and "not found" branches in one path. Pattern:

  ```python
  async def lookup(self, key: str) -> Document | None: ...
  ```

  Don't raise `EntityNotFoundError` from a `lookup` method — that's
  for `get`/`fetch` semantics where "not found" is exceptional.

- The operation produces **multiple errors** the caller wants to render
  together. The compiler returns `CompileResult { ir, diagnostics }`
  rather than raising; the API endpoint then **decides** to raise
  `CompileError` if any are severity=error.

```python
@dataclass(frozen=True, slots=True)
class CompileResult:
    ir: IRAgentDefinition | None
    diagnostics: tuple[CompilerDiagnostic, ...]

    @property
    def has_errors(self) -> bool:
        return any(d.severity == "error" for d in self.diagnostics)

    def raise_if_errors(self) -> None:
        if self.has_errors:
            raise CompileError([d for d in self.diagnostics if d.severity == "error"])
```

---

## 6. Logging exceptions

Always log via the structured form:

```python
try:
    result = await provider.acomplete(messages, ...)
except VendorApiError as e:
    _logger.warning(
        "LLM vendor returned error",
        extra={"event": "vendor_api_error", **e.to_dict()},
    )
    raise
```

**Never** include the user's input in `extra` unless redacted — the
log pipeline doesn't know what's PII.

---

## 7. The audit boundary

Every `AuthorizationDenied`, `BudgetExceededError`, `GuardrailViolation`,
and `MediatedCallNotPermitted` is **automatically audited** by the
respective interceptors before it propagates. The audit row is the
single source of truth for security-relevant denials.

---

## 8. Adding a new error — checklist

```
1. Decide which package owns it.
2. Add the class to that package's `errors.py`.
3. Subclass the package's root error.
4. Provide structured `__init__` if there are useful attributes (set them
   on `self` AND in `context`).
5. Add it to `ERROR_TO_STATUS` if its status code differs from its parent.
6. Update this doc (§3 — package section).
7. If it's a domain-level error that observers need to react to, also
   define an `Event[T]` (e.g., `BudgetExceeded` event triggered by raising
   `BudgetExceededError`).
```
