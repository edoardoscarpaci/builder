"""core_types.pagination — Pagination and cursor value objects.

Used by all list endpoints to support keyset/cursor-based pagination.
Cursor tokens are opaque to the API caller — their internal structure
is determined by each repository implementation.

DESIGN: opaque Cursor over page/offset pagination
    ✅ Safe to use across database replicas — cursors point to a specific row.
    ✅ Consistent results even when new rows are inserted mid-session.
    ❌ Cannot jump to an arbitrary page number — only next/prev navigation.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class Cursor:
    """Opaque cursor token for page-based navigation.

    The internal structure of ``token`` is determined by each repository
    implementation (typically a base64-encoded JSON with sort key + row id).
    API callers treat it as an opaque string and pass it back verbatim.

    Attributes:
        token: The opaque string representation of this cursor position.

    Example::

        cursor = Cursor(token="eyJpZCI6IjAxSFhZWiJ9")
        next_page = Pagination(limit=25, cursor=cursor)
    """

    token: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Pagination:
    """Pagination parameters for list endpoints.

    Attributes:
        limit: Maximum number of items to return. Defaults to 50.
            Individual endpoints may enforce a lower ceiling.
        cursor: Opaque cursor from the previous page's response. ``None``
            means start from the beginning.

    Edge cases:
        - ``limit=0`` is technically valid but will return an empty page.
          Endpoints should validate and reject it.
        - A stale cursor (pointing to a deleted row) behaviour is
          repository-specific — implementations should return the next
          available row rather than raising.

    Example::

        # First page
        first = Pagination(limit=25)

        # Subsequent pages using cursor from previous response
        next_page = Pagination(limit=25, cursor=Cursor(token=response.next_cursor))
    """

    limit: int = 50
    cursor: Cursor | None = None
