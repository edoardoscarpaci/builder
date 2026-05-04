# Phase 2 — IR + Compiler + LangGraph Codegen

**Goal:** a user can author an agent in YAML (no GUI yet), submit it
to the compiler, get back a typed IR, run codegen, and end up with a
runnable LangGraph project that imports + smoke-runs locally.

**Duration target:** 8 weeks. Phase 2 is mostly *deterministic compute*
— easier to test than Phase 1's auth flows, but the design surface
(IR + codegen) is bigger.

> All stories inherit the
> [Definition of Done](./00-conventions.md#5-definition-of-done---applies-to-every-story).

---

## Section A — Compiler pipeline phases

### P2-001 — Implement compiler.parse phase

**Epic:** P2 — Compiler & Codegen
**Size:** S
**Labels:** compiler, backend
**Depends on:** P0-009
**Touches:** `packages/compiler/src/compiler/phases/parse.py`
**References:** [tech-design/packages/compiler.md](../tech-design/packages/compiler.md), [arch/04-domain-model.md](../architecture/04-domain-model.md)

**Goal:** raw YAML/JSON input is parsed into a syntactic AST with line/column tracking for error reporting.

**Description:** Use `ruamel.yaml` to preserve source positions.
`ParseError` includes a `Span(line, col, length)` for every error so
the Studio can highlight the offending region. Reject duplicate keys
(YAML default merges them — we want strict).

**Acceptance criteria:**
- [ ] Valid YAML parses; the result is a typed AST node with span info.
- [ ] Duplicate keys → `DuplicateKeyError` with span of the second.
- [ ] Invalid YAML → `ParseError` with span at the syntax error.
- [ ] mypy strict passes.

---

### P2-002 — Implement compiler.schema_validate phase

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** compiler, backend
**Depends on:** P2-001
**Touches:** `packages/compiler/src/compiler/phases/schema_validate.py`
**References:** [tech-design/packages/compiler.md](../tech-design/packages/compiler.md), [arch/04-domain-model.md](../architecture/04-domain-model.md)

**Goal:** the parsed AST is validated against `core_types/yaml_schema/v1alpha1.json` with span-aware errors.

**Description:** JSON Schema validation using `jsonschema` (Draft
2020-12). Map each schema error to a `Span` from P2-001. Bundle all
errors per pass (don't fail-fast — return up to N errors at once).

**Acceptance criteria:**
- [ ] Schema-valid input passes.
- [ ] Schema-invalid input returns ≥ 1 error with field path + span.
- [ ] Multiple errors are returned together (no fail-fast).
- [ ] Test against 5 deliberately-broken fixture files.

---

### P2-003 — Implement compiler.resolve_refs phase

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** compiler, backend
**Depends on:** P2-002
**Touches:** `packages/compiler/src/compiler/phases/resolve_refs.py`
**References:** [tech-design/packages/compiler.md](../tech-design/packages/compiler.md)

**Goal:** `$ref` and node-id references in the YAML are resolved to concrete IR nodes.

**Description:** The YAML allows `from_node_id` references in edges,
`tool_ref`, `mcp_tool_ref` etc. This phase walks the AST, resolves
each ref, and rejects dangling refs with `DanglingReferenceError`.
Cycle detection on node references (not data flow — that's later).

**Acceptance criteria:**
- [ ] Valid refs resolve.
- [ ] Dangling ref → typed error with span.
- [ ] Self-referential node → `CircularReferenceError`.
- [ ] Multi-hop ref chain (`a → b → c`) resolves correctly.

---

### P2-004 — Implement compiler.type_check phase (port type compatibility)

**Epic:** P2 — Compiler & Codegen
**Size:** L
**Labels:** compiler, backend, types
**Depends on:** P2-003
**Touches:** `packages/compiler/src/compiler/phases/type_check.py`, `packages/core_types/src/core_types/ir/ports.py`
**References:** [tech-design/packages/compiler.md §type-check](../tech-design/packages/compiler.md), [arch/04-domain-model.md §ports](../architecture/04-domain-model.md)

**Goal:** edges between node ports are type-compatible; mismatches are reported.

**Description:** Each node declares `inputs` and `outputs` with type
tags (`String`, `Number`, `Json[Schema]`, `LlmMessage`, `ToolCall`,
`Embedding`, `Custom["x"]`). Type compatibility rules: covariant
where safe, exact match elsewhere. `Json[A] -> Json[B]` only allowed
if A is a structural subtype of B.

**Acceptance criteria:**
- [ ] Compatible edge passes.
- [ ] `String -> Number` rejected with `TypeMismatchError(from, to)`.
- [ ] Subtype `Json[{x: int}] -> Json[{}]` allowed (widening).
- [ ] Subtype `Json[{}] -> Json[{x: int}]` rejected (narrowing).
- [ ] At least one custom-type round trip works.

---

### P2-005 — Implement compiler.scope_check phase (variable visibility)

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** compiler, backend
**Depends on:** P2-004
**Touches:** `packages/compiler/src/compiler/phases/scope_check.py`
**References:** [tech-design/packages/compiler.md §scope](../tech-design/packages/compiler.md), [arch/04-domain-model.md](../architecture/04-domain-model.md)

**Goal:** variables referenced in templates / conditions / transforms are defined in the visible scope.

**Description:** Build a scope tree following the IR graph topology.
Templates use `{{ var.name }}` syntax (Jinja-like, but evaluated by
us, not Jinja). Reject template references to undefined vars.

**Acceptance criteria:**
- [ ] In-scope reference passes.
- [ ] Out-of-scope reference → `UndefinedVariableError(var, span)`.
- [ ] Variables defined in fan-out branches are visible in fan-in.
- [ ] Sub-agent isolation verified: outer scope is not visible inside.

---

### P2-006 — Implement compiler.resolve_credentials phase

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** compiler, backend, security
**Depends on:** P2-005
**Touches:** `packages/compiler/src/compiler/phases/resolve_credentials.py`
**References:** [tech-design/packages/compiler.md §credentials](../tech-design/packages/compiler.md), [tech-design/packages/credentials.md](../tech-design/packages/credentials.md) (write if missing), [arch/09-security.md](../architecture/09-security.md)

**Goal:** every `credential_ref` in the IR is checked against the workspace's credential store and tagged with the credential's purpose at compile time.

**Description:** This phase needs DB access; it queries the credential
store via the Protocol from P0-012 (`packages/credentials`). Reject
references to non-existent credentials. Reject references whose
declared purpose doesn't match the consumer (`OpenAI` cred used by an
`Anthropic` LLM node).

**Acceptance criteria:**
- [ ] Valid credential_ref passes.
- [ ] Missing credential → `CredentialNotFoundError`.
- [ ] Type mismatch (purpose vs consumer) → `CredentialTypeMismatchError`.
- [ ] Phase is idempotent on the same workspace state.
- [ ] No credential *value* leaves the credential store; only the
  ref + purpose are returned.

---

### P2-007 — Implement compiler.emit_ir phase

**Epic:** P2 — Compiler & Codegen
**Size:** S
**Labels:** compiler, backend
**Depends on:** P2-006
**Touches:** `packages/compiler/src/compiler/phases/emit_ir.py`
**References:** [tech-design/packages/compiler.md](../tech-design/packages/compiler.md)

**Goal:** the validated AST is emitted as a frozen `AgentGraph` IR root.

**Description:** Walk the validated AST, build the typed IR. Strip
source positions for the persisted form (they're for error reporting
only). Compute a content hash for caching/audit.

**Acceptance criteria:**
- [ ] IR round-trips through JSON serialization byte-equivalently.
- [ ] Content hash is stable across runs.
- [ ] Hash differs for trivial mutations (whitespace, key order
  preserved by AST stripped here).
- [ ] mypy strict passes.

---

### P2-008 — Implement compiler.pipeline orchestrator + DI

**Epic:** P2 — Compiler & Codegen
**Size:** S
**Labels:** compiler, backend, di
**Depends on:** P2-007
**Touches:** `packages/compiler/src/compiler/pipeline.py`, `packages/compiler/src/compiler/di.py`
**References:** [tech-design/packages/compiler.md](../tech-design/packages/compiler.md), [tech-design/02-di-wiring-map.md](../tech-design/02-di-wiring-map.md)

**Goal:** `CompilerPipeline.compile(yaml_text, tenant_ctx)` runs all phases in order, returning IR or a list of typed errors.

**Description:** Each phase is a `@Component`; pipeline injects them
via providify. Errors short-circuit the pipeline only when a downstream
phase couldn't run; otherwise errors accumulate. Return type:
`CompileResult = Ok[AgentGraph] | Err[list[CompileError]]`.

**Acceptance criteria:**
- [ ] Pipeline DI wiring discoverable via container.
- [ ] Successful path returns `Ok` with IR.
- [ ] Failure path returns `Err` with all errors from earliest failed
  phase (no cascading noise).
- [ ] Pipeline span includes per-phase sub-spans (telemetry).

---

### P2-009 — Bundle 5 fixture agents covering IR coverage matrix

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** compiler, test
**Depends on:** P2-008
**Touches:** `packages/compiler/tests/fixtures/`
**References:** [arch/11-testing-strategy.md](../architecture/11-testing-strategy.md), [arch/04-domain-model.md](../architecture/04-domain-model.md)

**Goal:** 5+ end-to-end YAML fixtures exercise every node type at least once.

**Description:** Fixtures: `triage_with_router.yaml` (LLM + router),
`tool_use.yaml` (HTTP-call tool + function tool), `fan_out_in.yaml`,
`hitl_gate.yaml`, `sub_agent_compose.yaml`. Plus 2–3 deliberately-
broken variants (one per error kind).

**Acceptance criteria:**
- [ ] All 5 valid fixtures compile cleanly.
- [ ] Each broken fixture produces the expected typed error.
- [ ] Coverage report shows ≥ 1 fixture exercises every node type
  declared in `04-domain-model.md`.

---

## Section B — Codegen pipeline (LangGraph backend)

### P2-010 — Define CodegenBackend Protocol + plugin registry

**Epic:** P2 — Compiler & Codegen
**Size:** S
**Labels:** codegen, backend, di
**Depends on:** P0-007, P0-012
**Touches:** `packages/codegen/src/codegen/protocol.py`, `…/registry.py`
**References:** [tech-design/packages/codegen.md](../tech-design/packages/codegen.md), [arch/15-open-questions.md Q17](../architecture/15-open-questions.md)

**Goal:** any future framework (CrewAI, AutoGen, DSPy) can plug in by registering a `CodegenBackend` via Python entry points.

**Description:** `CodegenBackend.generate(ir: AgentGraph,
options: BackendOptions) -> GeneratedProject` returns a virtual
filesystem (`dict[str, bytes]`) of files. Registry discovers entry
points at boot. `select_backend(name)` raises if not registered.

**Acceptance criteria:**
- [ ] Protocol has clear semantics for `BackendOptions` (LLM provider
  routing, output dir naming, etc.).
- [ ] Registry discovery uses `importlib.metadata.entry_points`.
- [ ] mypy strict passes.
- [ ] A test backend `EchoBackend` verifies the registry surfaces.

---

### P2-011 — Implement LangGraph backend: project skeleton emitter

**Epic:** P2 — Compiler & Codegen
**Size:** L
**Labels:** codegen, backend
**Depends on:** P2-010
**Touches:** `packages/codegen/src/codegen/backends/langgraph/project.py`
**References:** [tech-design/packages/codegen.md §LangGraph](../tech-design/packages/codegen.md)

**Goal:** for any IR, the LangGraph backend emits the project shell: `pyproject.toml`, `README.md`, `Makefile`, `tests/conftest.py`.

**Description:** Templates rendered via `jinja2` (or hand-rolled
strings if jinja is overkill). The `pyproject.toml` declares
`langgraph`, `langchain-core`, the routed LLM provider's package.
The README explains how to run.

**Acceptance criteria:**
- [ ] Emitted `pyproject.toml` parses with `tomli`.
- [ ] `uv pip install -e <emitted-project>` succeeds in a clean venv.
- [ ] README contains the agent name + a "Running locally" section.
- [ ] `Makefile` has `run`, `test`, `lint` targets.

---

### P2-012 — Implement LangGraph backend: state.py emitter (TypedDict)

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** codegen, backend
**Depends on:** P2-011
**Touches:** `packages/codegen/src/codegen/backends/langgraph/state.py`
**References:** [tech-design/packages/codegen.md](../tech-design/packages/codegen.md)

**Goal:** the IR's union of variable types is emitted as a TypedDict for the LangGraph state.

**Description:** Walk the IR, collect every variable declaration into
a flat TypedDict (LangGraph's state model). Type tags map to Python
types: `String→str`, `Number→float`, `Json[T]→dict`, `LlmMessage→list[BaseMessage]`,
etc. Reducer functions for accumulating fields are emitted as
type annotations.

**Acceptance criteria:**
- [ ] Emitted state file `mypy --strict` passes.
- [ ] Reducer hints (`Annotated[list, add]`) are emitted where
  appropriate.
- [ ] Unused-variable error if a state key is never read.

---

### P2-013 — Implement LangGraph backend: nodes/*.py emitter (per IR node)

**Epic:** P2 — Compiler & Codegen
**Size:** XL  → split into P2-013a (LLM node) and P2-013b (other nodes) if exceeded.
**Labels:** codegen, backend
**Depends on:** P2-012
**Touches:** `packages/codegen/src/codegen/backends/langgraph/nodes/`
**References:** [tech-design/packages/codegen.md §nodes](../tech-design/packages/codegen.md)

**Goal:** each IR node maps to a generated function in `nodes/<id>.py` with stable shape.

**Description:** Per-node-type renderers: LLM (calls an injected
provider), Router (LangGraph conditional edge), Transform (pure
function), HITL (yields a checkpoint event — runtime-coupled,
generates a stub for now), Memory read/write, FanOut/FanIn (LangGraph
parallel).

**Acceptance criteria:**
- [ ] One file per IR node generated.
- [ ] Each file `import` block lists only what's used.
- [ ] LLM node respects the `credential_ref` (env var injection at
  runtime).
- [ ] Router node emits a `Literal[...]` return type matching its
  branches.

**Notes:** This is the largest single emit-related story. Split if it
exceeds 5 days, with the LLM node as the first sub-story.

---

### P2-014 — Implement LangGraph backend: agent.py emitter (StateGraph wiring)

**Epic:** P2 — Compiler & Codegen
**Size:** L
**Labels:** codegen, backend
**Depends on:** P2-013
**Touches:** `packages/codegen/src/codegen/backends/langgraph/agent.py`
**References:** [tech-design/packages/codegen.md §agent](../tech-design/packages/codegen.md)

**Goal:** `agent.py` declares a `build_graph()` factory returning a compiled `StateGraph`.

**Description:** Imports nodes from P2-013, instantiates the
`StateGraph(State)`, adds nodes + edges + conditional edges, sets the
entry/finish points, returns `graph.compile(checkpointer=...)`.

**Acceptance criteria:**
- [ ] Generated `build_graph()` runs without import errors.
- [ ] Calling `graph.invoke({...})` returns expected output on the
  triage fixture (mocked LLM).
- [ ] Generated code passes `ruff check` and `mypy --strict`.

---

### P2-015 — Implement LangGraph backend: tools/*.py emitter

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** codegen, backend
**Depends on:** P2-014
**Touches:** `packages/codegen/src/codegen/backends/langgraph/tools/`
**References:** [tech-design/packages/codegen.md §tools](../tech-design/packages/codegen.md)

**Goal:** HTTP-call tools and function tools are generated as importable Python objects compatible with LangChain's tool calling.

**Description:** HTTP-call tool: generated as a function with
`@tool`-decorated wrapper that does requests + JSON-schema validation
on response. Function tool: a stub that raises until the user fills
in the body (with a clear `TODO:` linking back to the IR node).

**Acceptance criteria:**
- [ ] HTTP-call tool with the JSON-placeholder fixture works against
  a `mockserver`.
- [ ] Function-tool stub raises `NotImplementedError` with the IR
  node id in the message.
- [ ] `tools/__init__.py` exports each tool by name.

---

### P2-016 — Implement LangGraph backend: tests/*.py emitter (stub test cases)

**Epic:** P2 — Compiler & Codegen
**Size:** S
**Labels:** codegen, backend, test
**Depends on:** P2-014
**Touches:** `packages/codegen/src/codegen/backends/langgraph/tests/`
**References:** [tech-design/packages/codegen.md §tests](../tech-design/packages/codegen.md)

**Goal:** generated projects come with a smoke test that proves the graph wires up.

**Description:** Emit one `test_smoke.py` that imports `build_graph`,
patches the LLM provider with a deterministic stub, and runs an
invoke + asserts state shape.

**Acceptance criteria:**
- [ ] `pytest` in the generated project passes.
- [ ] Stub LLM is provided via a `pytest fixture`.
- [ ] Test does not require network access.

---

### P2-017 — Implement codegen.pipeline (IR → backend → bundle)

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** codegen, backend
**Depends on:** P2-014, P2-015, P2-016
**Touches:** `packages/codegen/src/codegen/pipeline.py`, `…/di.py`
**References:** [tech-design/packages/codegen.md](../tech-design/packages/codegen.md)

**Goal:** `CodegenPipeline.generate(ir, backend_name)` returns a `GeneratedProject` (file map) ready to write or upload.

**Description:** Pipeline picks backend from registry, runs
`backend.generate(ir)`, applies post-processors (formatting via
`ruff format`, sorting imports), returns the project. A separate
`PersistedProject` wrapper writes to object storage with a
content-hash key.

**Acceptance criteria:**
- [ ] Pipeline runs against all 5 fixtures.
- [ ] Output is deterministic across runs (hash stable).
- [ ] Post-format produces lint-green output.
- [ ] Pipeline span emits per-step timing.

---

## Section C — Compiler service + codegen service

### P2-018 — Implement compiler service HTTP API

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** backend, compiler
**Depends on:** P2-008, P1-020
**Touches:** `services/compiler/src/compiler_service/main.py`, `…/routes/compile.py`
**References:** [tech-design/services/compiler.md](../tech-design/services/compiler.md) (write if missing), [arch/05-services/compiler.md](../architecture/05-services/compiler.md)

**Goal:** `POST /compile` accepts YAML, returns IR or errors.

**Description:** Single endpoint, requires `agent:compile` permission,
streams progress via SSE for long compiles (>1s). Response: `{ ok:
true, ir: {...} } | { ok: false, errors: [...] }`.

**Acceptance criteria:**
- [ ] Authz enforced; viewer cannot compile.
- [ ] Errors include span info per error.
- [ ] SSE progress events fire on each pipeline phase.
- [ ] Audit log entry per compile attempt.

---

### P2-019 — Implement codegen service HTTP API

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** backend, codegen
**Depends on:** P2-017, P1-020
**Touches:** `services/codegen/src/codegen_service/main.py`, `…/routes/generate.py`
**References:** [arch/05-services/codegen.md](../architecture/05-services/codegen.md)

**Goal:** `POST /generate` accepts an IR (or compile-input), returns a project bundle URL or stream.

**Description:** Endpoint variants: synchronous (`return zip blob`)
or async (kick off, return job_id). Bundles persisted in object
storage; returned URL is signed.

**Acceptance criteria:**
- [ ] Sync mode returns a zip ≤ 1MB inline; over → falls back to
  async mode.
- [ ] Signed URL is workspace-scoped and expires in 1h.
- [ ] Generated project content hash is in the response.
- [ ] Audit log entry per generate.

---

### P2-020 — Implement studio-api compile-and-generate route (BFF)

**Epic:** P2 — Compiler & Codegen
**Size:** S
**Labels:** backend, studio
**Depends on:** P2-018, P2-019
**Touches:** `services/studio-api/src/studio_api/routes/build.py`
**References:** [tech-design/services/studio-api.md](../tech-design/services/studio-api.md) (write if missing)

**Goal:** the Studio frontend calls one endpoint that fan-outs to compiler + codegen.

**Description:** `POST /api/v1/build` orchestrates: 1) compile YAML to
IR, 2) on success, generate via codegen, 3) return both IR + bundle
URL. Failures bubble through with phase-tagged errors.

**Acceptance criteria:**
- [ ] Single endpoint that the frontend can call.
- [ ] Errors clearly indicate which phase failed.
- [ ] OTel span shows the cross-service trace.

---

## Section D — Test gates

### P2-021 — Author golden-file snapshot tests for codegen output

**Epic:** P2 — Compiler & Codegen
**Size:** L
**Labels:** test, codegen
**Depends on:** P2-017, P2-009
**Touches:** `packages/codegen/tests/golden/`, `tools/regen-golden.py`
**References:** [arch/11-testing-strategy.md §codegen](../architecture/11-testing-strategy.md)

**Goal:** every fixture's generated output has a checked-in snapshot; PRs that change codegen surface a diff.

**Description:** Each fixture → a directory tree under `golden/<name>/`
with the expected file contents. Test compares byte-by-byte. Mismatch
prints a unified diff. `tools/regen-golden.py` is the official rebase
tool — running it requires explicit operator confirmation in the PR.

**Acceptance criteria:**
- [ ] All 5 fixtures have golden directories.
- [ ] Failure shows file path + line-level diff.
- [ ] CI job `codegen-golden` runs only on `packages/codegen/**`
  changes.
- [ ] Regenerate script is documented in `CONTRIBUTING.md`.

---

### P2-022 — E2E test: compile + generate + import + smoke-run

**Epic:** P2 — Compiler & Codegen
**Size:** M
**Labels:** e2e, test
**Depends on:** P2-020, P2-021
**Touches:** `tests/e2e/test_compile_generate_run.py`
**References:** [arch/13-roadmap.md Phase 2 acceptance](../architecture/13-roadmap.md)

**Goal:** the full path from YAML to executable agent works in one test.

**Description:** Test takes the `triage_with_router` fixture, calls
`/api/v1/build`, downloads the bundle, extracts to a temp dir, runs
`uv pip install -e .`, imports `agent`, invokes with mocked LLM,
asserts a deterministic response.

**Acceptance criteria:**
- [ ] Test runs in CI under `make test-e2e` in < 3 minutes.
- [ ] Hash of the bundle matches the golden bundle hash.
- [ ] Imported agent runs and returns the expected mocked response.

---

## Phase 2 acceptance gate

Phase 2 is `Done` when:

- [ ] All 22 stories above show `Done`.
- [ ] Golden tests cover all 5 fixtures.
- [ ] Compile p95 < 500ms on the triage fixture.
- [ ] Generated projects pass `ruff` + `mypy --strict` without
  modification.
- [ ] At least one community-style fixture (provided by a
  non-engineer) compiles + runs successfully (dogfood).

When green, mark this file `STATUS: ✅ DONE` and refine
[`phase-4-visual-builder.md`](./phase-4-visual-builder.md).
