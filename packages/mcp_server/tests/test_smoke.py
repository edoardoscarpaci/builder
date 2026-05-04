"""Smoke tests for mcp_server package.

Sections
--------
- TestSmoke  — basic importability and sanity checks

Test strategy
-------------
These tests exist only to prove the package can be imported and is
wired into the workspace correctly. No business logic is tested here.
"""

from __future__ import annotations

import mcp_server


class TestSmoke:
    """Verify mcp_server package is importable and well-formed."""

    async def test_package_imports(self) -> None:
        """Package must be importable — fails if __init__ has syntax errors."""
        assert mcp_server is not None
