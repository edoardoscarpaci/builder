# Contributing to Builder

Thank you for contributing! This document explains the project conventions.
Read [`execution-plan/00-conventions.md`](execution-plan/00-conventions.md)
for the full Definition of Done and story lifecycle.

---

## Branch naming

Every branch must follow this pattern:

```
feat/P{phase}-{seq}-short-slug
fix/P{phase}-{seq}-short-slug
chore/P{phase}-{seq}-short-slug
```

Examples:
- `feat/P0-007-scaffold-packages`
- `fix/P1-042-auth-token-expiry`
- `chore/P0-001-init-workspace`

The `P{phase}-{seq}` prefix ties the branch directly to a story in the
execution plan, making it trivial to cross-reference work in progress.

---

## PR title format

```
P{phase}-{seq}: Verb subject
```

Examples:
- `P0-007: Scaffold all packages/* directories`
- `P1-002: Implement WorkOS OIDC token validation`
- `P2-015: Add LangGraph backend codegen`

The verb should be imperative present tense (`Add`, `Fix`, `Implement`,
`Remove`, `Refactor`) — not past tense (`Added`, `Fixed`).

---

## Definition of Done

A story is `Done` only when all items in the
[Definition of Done](execution-plan/00-conventions.md) are checked:

- [ ] Code passes `make lint` (ruff)
- [ ] Code passes `make types` (mypy)
- [ ] All unit tests pass (`make test`)
- [ ] Integration tests pass if the story touches external systems
- [ ] New public classes/functions have docstrings (Google style)
- [ ] Design decisions are documented with `DESIGN:` blocks
- [ ] PR title follows the format above
- [ ] CODEOWNERS review obtained

---

## Local setup

```bash
git clone <repo-url>
cd builder
make bootstrap      # uv sync + pre-commit install
make up             # docker compose up -d (dev stack)
make test           # run unit tests
```

---

## Commit style

Use conventional commits loosely — the PR title is authoritative for the
changelog. Individual commits can be squashed.

---

## Questions?

Open a discussion or ping `@builder-core` in your PR.
