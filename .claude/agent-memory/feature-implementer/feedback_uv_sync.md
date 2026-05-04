---
name: uv sync requires --all-packages for workspace members
description: uv sync without --all-packages does not install workspace member packages into the venv
type: feedback
---

`uv sync` alone only syncs the root virtual environment — it does NOT install the individual workspace member packages (packages/*, services/*) into the venv.

**Why:** uv workspace members are not installed by default sync — you must explicitly request all packages.
**How to apply:** Always use `uv sync --all-packages` in Makefile bootstrap target and CI workflows. Without this, imports like `import core_types` will fail even after `uv sync` exits 0.
