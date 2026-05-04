"""Smoke tests for credentials package.

Sections
--------
- TestSmoke  — basic importability and sanity checks

Test strategy
-------------
These tests exist only to prove the package can be imported and is
wired into the workspace correctly. No business logic is tested here.
"""

from __future__ import annotations

import credentials


class TestSmoke:
    """Verify credentials package is importable and well-formed."""

    async def test_package_imports(self) -> None:
        """Package must be importable — fails if __init__ has syntax errors."""
        assert credentials is not None
