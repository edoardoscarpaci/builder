---
name: pytest monorepo requires --import-mode=importlib
description: Multiple packages with same-named test files (test_smoke.py) collide without importlib mode
type: feedback
---

In a monorepo where many packages each have `tests/test_smoke.py`, pytest's default import mode causes "import file mismatch" errors — the first file wins and all subsequent ones fail to collect.

**Why:** Default pytest import mode uses sys.path, so all `test_smoke.py` files resolve to the same module name. importlib mode gives each file a unique identity.
**How to apply:** Always set `addopts = "--import-mode=importlib"` in `[tool.pytest.ini_options]` in the root pyproject.toml for monorepos with same-named test files across packages.
