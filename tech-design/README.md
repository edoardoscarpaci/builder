# Tech Design — Engineering Blueprints

This folder is the **how-to-build** layer that sits between
`architecture/` (what & why) and the actual source code. Every doc here
is structured so an engineer can read it and **transpose directly to
Python files** with minimal interpretation.

If you need to know:
- *What does this system do?* → read `architecture/`
- *Why did we choose X over Y?* → read `architecture/15-open-questions.md`
- *Where does this class live, what does it depend on, what's its
  signature?* → read `tech-design/`

---

## How to use this folder

### When starting on a new feature

1. Read `00-conventions.md` once. Internalize naming, file layout,
   error patterns. This is the only doc that's "memorize it."
2. Find the package(s) you'll touch in `packages/`. Each doc lists:
   - Public API (every exported class/function with full signature)
   - Internal collaborators
   - File-by-file responsibility map
   - Connection points to other packages (imports + DI bindings)
   - Test obligations
3. If your feature crosses service boundaries, read the relevant
   sequence diagram in `03-data-flow.md`.
4. If you're touching DI wiring, read `02-di-wiring-map.md`.

### When adding a new abstraction

1. Update the relevant `packages/<x>.md` doc with the new Protocol or
   class signature **before** writing code. The PR includes both.
2. If it's a new external-system abstraction, also update
   `01-package-graph.md` and the qualifier table in
   `02-di-wiring-map.md`.

### When you find a discrepancy between the doc and the code

The doc is authoritative for the **contract**. The code is
authoritative for **what runs**. A discrepancy is a defect — either
the contract changed (update doc in the same PR) or the code drifted
(fix the code).

---

## Doc map

| File | Purpose |
|---|---|
| `00-conventions.md` | Naming, file structure, exports, exceptions, docstrings — universal rules |
| `01-package-graph.md` | The full DAG of package dependencies; rules about which layer can import which |
| `02-di-wiring-map.md` | Every `@Configuration`, every `@Qualifier`, every `@Interceptor`, every event topic, mapped |
| `03-data-flow.md` | Sequence diagrams for the six critical end-to-end flows |
| `04-error-model.md` | The `BuilderError` hierarchy as Python code; raise/handle conventions |
| `05-async-and-lifecycle.md` | Scope safety rules, lock placement, background-task lifecycle, shutdown ordering |
| `packages/<name>.md` | Per-package technical design: classes, files, integration points |
| `services/<name>.md` | Per-service technical design: handlers, lifespan, deployment surface |

---

## Status

The cross-cutting layer (00–05) and the highest-stakes package designs
(`core_types`, `authz`, `persistence`, `llm_gateway`, `object_storage`,
`compiler`, `codegen`, `runner_core`, `providify_extensions`) are the
first batch. Remaining packages and services follow the same template
and can be added incrementally without affecting earlier docs.

| Status | Meaning |
|---|---|
| ✅ Complete | Code-ready; an engineer can start typing |
| 🚧 Drafted | Skeleton in place; refinement may be needed |
| ⏳ Pending | Not yet written; use `00-conventions.md` + sibling docs as template |

| Doc | Status |
|---|---|
| `00-conventions.md` | ✅ |
| `01-package-graph.md` | ✅ |
| `02-di-wiring-map.md` | ✅ |
| `03-data-flow.md` | ✅ |
| `04-error-model.md` | ✅ |
| `05-async-and-lifecycle.md` | ✅ |
| `packages/core_types.md` | ✅ |
| `packages/providify_extensions.md` | ✅ |
| `packages/authz.md` | ✅ |
| `packages/persistence.md` | ✅ |
| `packages/llm_gateway.md` | ✅ |
| `packages/object_storage.md` | ✅ |
| `packages/compiler.md` | ✅ |
| `packages/codegen.md` | ✅ |
| `packages/runner_core.md` | ✅ |
| `packages/secrets_store.md` | ⏳ (template applies) |
| `packages/kms.md` | ⏳ |
| `packages/messaging.md` | ⏳ |
| `packages/observability.md` | ⏳ |
| `packages/budget.md` | ⏳ |
| `packages/memory.md` | ⏳ |
| `packages/mcp_client.md` | ⏳ |
| `packages/auth.md` | ⏳ |
| `packages/credentials.md` | ⏳ |
| `packages/a2a.md` | ⏳ |
| `packages/openai_compat.md` | ⏳ |
| `packages/audit.md` | ⏳ |
| `packages/dataset.md` | ⏳ |
| `packages/guardrails.md` | ⏳ |
| `packages/testing.md` | ⏳ |
| `packages/settings.md` | ⏳ |
| `services/studio-api.md` | ⏳ |
| `services/compiler.md` | ⏳ |
| `services/codegen.md` | ⏳ |
| `services/runner.md` | ⏳ |
| `services/credential-store.md` | ⏳ |
| `services/registry.md` | ⏳ |
| `services/hitl-gateway.md` | ⏳ |
| `services/telemetry-collector.md` | ⏳ |
