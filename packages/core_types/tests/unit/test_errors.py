"""Unit tests for core_types.errors.

Tests the BuilderError hierarchy: to_dict() structure, subclass attribute
preservation, and CorruptArtifactError specific behaviour.

Sections
--------
- BuilderError       — base class construction and to_dict() shape
- CorruptArtifactError — subclass attributes and context population

Test strategy
-------------
- Pure Python — no mocking, no I/O.
- All tests are synchronous (no async needed for pure data classes).
"""

from __future__ import annotations

from core_types.errors import BuilderError, CorruptArtifactError


class TestBuilderError:
    """Tests for BuilderError base class."""

    async def test_to_dict_shape(self) -> None:
        """to_dict() returns all required keys with correct values."""
        err = BuilderError("something went wrong", context={"key": "val"}, correlation_id="req-123")
        result = err.to_dict()

        assert result["type"] == "BuilderError"
        assert result["message"] == "something went wrong"
        assert result["context"] == {"key": "val"}
        assert result["correlation_id"] == "req-123"

    async def test_to_dict_without_optional_fields(self) -> None:
        """to_dict() with no context or correlation_id uses defaults."""
        err = BuilderError("bare error")
        result = err.to_dict()

        # context should default to empty dict, not None
        assert result["context"] == {}
        assert result["correlation_id"] is None

    async def test_message_attribute(self) -> None:
        """message attribute matches the string passed to __init__."""
        err = BuilderError("my message")
        assert err.message == "my message"
        # Also check that it is the same as what str() returns (via Exception.__str__)
        assert str(err) == "my message"

    async def test_context_defaults_to_empty_dict(self) -> None:
        """context is always a dict, never None, even without explicit kwarg."""
        err = BuilderError("no context")
        assert err.context == {}
        assert isinstance(err.context, dict)

    async def test_subclass_type_in_to_dict(self) -> None:
        """to_dict() uses the actual concrete subclass name in the 'type' field."""

        class MySpecificError(BuilderError):
            """A custom subclass for testing."""

        err = MySpecificError("specific error")
        assert err.to_dict()["type"] == "MySpecificError"


class TestCorruptArtifactError:
    """Tests for CorruptArtifactError."""

    async def test_attributes_set(self) -> None:
        """artifact_id and reason are set as instance attributes."""
        err = CorruptArtifactError("artifact-abc", "missing required field")
        assert err.artifact_id == "artifact-abc"
        assert err.reason == "missing required field"

    async def test_message_format(self) -> None:
        """Exception message includes both artifact_id and reason."""
        err = CorruptArtifactError("ir-snapshot-01", "truncated JSON")
        assert "ir-snapshot-01" in str(err)
        assert "truncated JSON" in str(err)

    async def test_context_populated(self) -> None:
        """context dict contains artifact_id and reason for structured logging."""
        err = CorruptArtifactError("artifact-xyz", "bad schema")
        assert err.context["artifact_id"] == "artifact-xyz"
        assert err.context["reason"] == "bad schema"

    async def test_to_dict_type_field(self) -> None:
        """to_dict() uses CorruptArtifactError as the type name."""
        err = CorruptArtifactError("a", "b")
        assert err.to_dict()["type"] == "CorruptArtifactError"

    async def test_is_builder_error(self) -> None:
        """CorruptArtifactError is a BuilderError (inheritance check)."""
        err = CorruptArtifactError("a", "b")
        assert isinstance(err, BuilderError)
