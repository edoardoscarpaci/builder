---
name: Builder monorepo — Phase 0 foundations
description: Status and key decisions from implementing Phase 0 of the builder AI agent workflow platform
type: project
---

Phase 0 foundations implemented 2026-05-04. Stories completed: P0-001 through P0-008 plus P0-022.

Key facts:
- uv workspace with `uv sync --all-packages` required to install all members
- 26 packages in packages/, 8 services in services/
- pytest uses `--import-mode=importlib` to handle same-named test files across packages
- mypy configured with explicit `mypy_path` listing all src/ directories
- budget package is special: directory is `packages/budget/`, python package is `builder_budget`
- Services avoid name collisions: compiler → compiler_svc, codegen → codegen_svc, runner → runner_svc, registry → registry_svc

**Why:** Phase 0 is the foundational scaffolding — all subsequent stories depend on this workspace being clean.
**How to apply:** When adding new packages/services, follow the same pattern and update pyproject.toml mypy_path.
