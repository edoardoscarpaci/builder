# 05 — Compiler

> Library, not a service in v1 — runs inside studio-api. Pipeline: YAML →
> SyntaxTree → IR.

---

## 1. Pipeline phases

```
YAML string
   │
   ▼ [parse]                         ──▶ SyntaxTree (loose dataclasses, raw refs)
   ▼ [schema_validate]               ──▶ same; emits SCHEMA_INVALID issues
   ▼ [resolve_refs]                  ──▶ same; resolves McpToolRef, CredentialRef
   ▼ [type_check]                    ──▶ same; verifies port type compat
   ▼ [scope_check]                   ──▶ same; verifies entry/exit, no orphan nodes
   ▼ [resolve_credentials]           ──▶ same; verifies referenced creds exist in workspace
   ▼ [emit_ir]                       ──▶ AgentGraph (frozen)
```

Each phase is a `@Component` (DEPENDENT scope) implementing `AbstractCompilerPhase`:

```python
# packages/compiler/src/compiler/phases/base.py
from abc import ABC, abstractmethod
from dataclasses import dataclass

from core_types.identifiers import AgentId, WorkspaceId
from compiler.errors import CompileIssue
from compiler.syntax_tree import SyntaxTree

@dataclass(frozen=True, slots=True)
class PhaseContext:
    workspace_id: WorkspaceId
    agent_id: AgentId
    yaml: str

@dataclass(frozen=True, slots=True)
class PhaseResult:
    tree: SyntaxTree | None
    issues: tuple[CompileIssue, ...]

class AbstractCompilerPhase(ABC):
    name: str
    @abstractmethod
    async def run(self, ctx: PhaseContext, tree: SyntaxTree | None) -> PhaseResult: ...
```

Wiring:

```python
# packages/compiler/src/compiler/di.py
@Configuration
class CompilerConfig:

    @Provider(singleton=False)            # phase instances are cheap
    def parse_phase(self) -> AbstractCompilerPhase:
        return ParsePhase()

    # … one provider per phase …

    @Provider(singleton=True)
    def compiler(
        self,
        phases: InjectInstances[AbstractCompilerPhase],
    ) -> Compiler:
        # Order matters; we sort by a static phase_order class var.
        return Compiler(sorted(phases, key=lambda p: p.phase_order))
```

---

## 2. `Compiler` orchestrator

```python
# packages/compiler/src/compiler/pipeline.py
from __future__ import annotations
from providify import Singleton

@Singleton
class Compiler:
    """
    Runs phases in order. A phase that produces errors prevents subsequent
    phases from running, **unless** it produces only warnings.

    DESIGN: short-circuit on first hard error
        ✅ Avoid downstream phases generating noise from incomplete tree
        ✅ Errors from later phases (e.g., scope_check) are usually misleading
           when earlier phases (e.g., schema_validate) have already failed
        ❌ Users see fewer simultaneous errors per compile run
        Alternative considered: run all phases regardless — rejected because
        cascading errors confused users in early UX testing.
    """

    def __init__(self, phases: list[AbstractCompilerPhase]) -> None:
        self._phases = phases

    async def compile(self, ctx: PhaseContext) -> CompileResult:
        all_issues: list[CompileIssue] = []
        tree: SyntaxTree | None = None
        for phase in self._phases:
            res = await phase.run(ctx, tree)
            all_issues.extend(res.issues)
            tree = res.tree
            if any(i.severity == "error" for i in res.issues):
                return CompileResult(success=False, ir=None, issues=tuple(all_issues))

        ir = await self._emit_ir(tree, ctx)
        return CompileResult(success=True, ir=ir, issues=tuple(all_issues))
```

---

## 3. Phase details

### 3.1 ParsePhase
- Uses `ruamel.yaml` (preserves source positions for `yaml_pointer`).
- Builds a loose `SyntaxTree` (dict-of-dicts wrapped in dataclasses).
- Errors: `E_SCHEMA_INVALID` (top-level YAML parse error).

### 3.2 SchemaValidatePhase
- Validates `SyntaxTree` against `v1alpha1.json` JSON Schema (jsonschema lib,
  Draft 2020-12).
- Errors: `E_SCHEMA_INVALID`, `E_UNKNOWN_NODE_KIND`.

### 3.3 ResolveRefsPhase
- For every `McpToolRef`, looks up `mcp_tool_catalog` (workspace-scoped).
  Missing → `E_UNRESOLVED_MCP_TOOL`.
- For every `CredentialRef`, no DB lookup yet (deferred to `resolve_credentials`).

### 3.4 TypeCheckPhase
- For each edge `(src, src_port, dst, dst_port)`, verifies that `src.outputs[src_port].type.schema`
  is JSON-Schema compatible with `dst.inputs[dst_port].type.schema`.
- Errors: `E_PORT_TYPE_MISMATCH`.

### 3.5 ScopeCheckPhase
- Single entry node (exactly one `__start__`).
- At least one exit node (`__end__`).
- No orphan nodes (every non-start reachable from start; every non-end reaches some end).
- Cycles allowed only when topology=`swarm` (LangGraph supports cycles); the
  validator checks: per `topology`, are cycles allowed?
- Errors: `E_NO_ENTRY_NODE`, `E_NO_EXIT_NODE`, `E_DANGLING_EDGE`,
  `E_CYCLE_FORBIDDEN_HERE`, `E_DUPLICATE_NODE_ID`.

### 3.6 ResolveCredentialsPhase
- For every `CredentialRef`, verifies `credential_refs` table has a row with
  `(workspace_id, key)`. Does **not** read the secret value.
- Errors: `E_UNRESOLVED_CREDENTIAL`.

### 3.7 EmitIRPhase
- Walks the SyntaxTree and constructs frozen IR dataclasses.
- Computes `version_id = compute_version_id(graph)` (see `04-domain-model.md §8`).

---

## 4. Public API

```python
# Used by services/studio-api/src/studio_api/services/definition_service.py
from compiler.pipeline import Compiler

result = await compiler.compile(PhaseContext(
    workspace_id=ctx.workspace_id,
    agent_id=agent_id,
    yaml=yaml_text,
))

if not result.success:
    return CompileFailedResponse(issues=result.issues)
```

---

## 5. Error model — see `04-domain-model.md §7`

---

## 6. Tests

- Unit: one test class per phase (`TestParsePhase`, `TestSchemaValidatePhase`, …).
- Golden: `tests/golden/` of YAML fixtures with expected `CompileResult`s
  (success and various failure modes).
- Property: hypothesis-driven generation of mutated YAML to fuzz the schema validator.
