"""core_types.errors — Root of the platform exception hierarchy.

Every package's ``errors.py`` defines a ``<PackageName>Error`` subclass of
``BuilderError``. Every concrete error in the codebase descends from one of
those package roots.

Catch rules (enforced by code review, not the linter):
  - In service code: catch the package's root error (e.g., ``LlmGatewayError``)
    when handling a domain-level failure.
  - At process boundaries (FastAPI exception handlers, NATS message handlers):
    catch ``BuilderError`` to convert any platform error into a structured response.
  - NEVER catch bare ``Exception`` except in top-level handlers that log+re-raise
    or DLQ push paths that explicitly cannot raise.

DESIGN: single root exception class
    ✅ Callers at process boundaries need only one ``except BuilderError`` clause.
    ✅ Every exception carries structured context — usable in HTTP responses, logs,
       and audit events without extra transformation.
    ❌ Requires discipline: every raise site must use a concrete subclass, never
       the base directly.

Thread safety:  ✅ Exception instances are immutable once raised.
Async safety:   ✅ No shared state — safe from any coroutine.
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

    Example::

        try:
            result = await store.read(path)
        except SecretNotFound as e:
            logger.warning("Secret missing", extra=e.to_dict())
            raise
    """

    def __init__(
        self,
        message: str,
        *,
        context: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> None:
        """Initialise the error with a message and optional structured context.

        Args:
            message: Human-readable description of the error.
            context: Optional key/value pairs that provide structured context
                for logging, tracing, or HTTP error bodies.
            correlation_id: Optional request/workflow correlation id.
        """
        super().__init__(message)
        self.message = message
        # Normalise to an empty dict so callers can always safely iterate.
        self.context = context or {}
        self.correlation_id = correlation_id

    def to_dict(self) -> dict[str, Any]:
        """Return a structured representation for HTTP responses, logs, and audit events.

        Returns:
            A dict with keys ``type``, ``message``, ``context``, and
            ``correlation_id``. Always safe to serialise to JSON.
        """
        return {
            "type": type(self).__name__,
            "message": self.message,
            "context": self.context,
            "correlation_id": self.correlation_id,
        }


class CorruptArtifactError(BuilderError):
    """An expected artifact (IR snapshot, generated file) is missing or malformed.

    Raised when an artifact that is required by the system (e.g., an IR
    snapshot stored in Postgres or a generated Python file) cannot be loaded
    because it is absent, truncated, or fails schema validation.

    This is the only concrete error that is NOT rooted under a per-package
    base — it signals "data is broken regardless of which package noticed".

    Attributes:
        artifact_id: The id of the artifact that is corrupt.
        reason: Human-readable description of why it is considered corrupt.

    Example::

        ir_bytes = await store.get(f"ir/{agent_version_id}.json")
        if not ir_bytes:
            raise CorruptArtifactError(agent_version_id, "empty object in store")
    """

    def __init__(self, artifact_id: str, reason: str) -> None:
        """Initialise with the artifact id and reason.

        Args:
            artifact_id: The id of the artifact that is corrupt.
            reason: Human-readable explanation of the corruption.
        """
        super().__init__(
            f"Artifact {artifact_id!r} is corrupt: {reason}",
            context={"artifact_id": artifact_id, "reason": reason},
        )
        self.artifact_id = artifact_id
        self.reason = reason
