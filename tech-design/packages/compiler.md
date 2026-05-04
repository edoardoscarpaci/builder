# `compiler` — Tech Design

> **Layer 4.** YAML → IR pipeline. The compiler is a chain of phases,
> each consuming the output of the previous. Phases produce
> `CompilerDiagnostic`s; the orchestrator collects them and decides
> whether to emit the IR.

---

## 1. Purpose

- Parse the YAML agent definition.
- Validate it against the platform's schema (api_version-aware).
- Type-check edges against ports' JSON Schemas.
- Detect scope leaks and graph cycles.
- Resolve credential references against the workspace's credentials
  metadata.
- Resolve sub-agent / MCP / tool references.
- Emit the canonical `IRAgentDefinition`.
- Serialize/deserialize IR ↔ JSON for storage.

---

## 2. File layout

```
packages/compiler/
├── pyproject.toml
├── README.md
└── src/compiler/
    ├── __init__.py
    ├── abc.py                          ← AbstractCompilerPhase
    ├── errors.py                       ← CompilerError + subclasses
    ├── diagnostics.py                  ← CompilerDiagnostic, Severity
    ├── result.py                       ← CompileResult (ir + diagnostics)
    ├── settings.py                     ← CompilerSettings
    ├── di.py                           ← CompilerConfig
    ├── compiler.py                     ← Compiler orchestrator
    ├── serialization.py                ← ir_to_json, ir_from_json
    ├── phases/
    │   ├── __init__.py
    │   ├── parse.py                    ← YamlParsePhase
    │   ├── validate.py                 ← SchemaValidatePhase
    │   ├── typecheck.py                ← TypeCheckPhase
    │   ├── scope_check.py              ← ScopeCheckPhase
    │   ├── resolve_credentials.py      ← ResolveCredentialsPhase
    │   ├── resolve_references.py       ← ResolveReferencesPhase (tools, sub-agents, MCP)
    │   └── emit_ir.py                  ← EmitIrPhase
    ├── graph/
    │   ├── __init__.py
    │   ├── topo_sort.py                ← topological_sort()
    │   ├── cycle_detect.py             ← detect_cycles()
    │   └── reachability.py             ← unreachable_nodes()
    ├── schemas/                        ← JSON Schemas for the YAML format
    │   ├── v1alpha1/
    │   │   ├── agent.json
    │   │   ├── nodes/
    │   │   │   ├── llm.json
    │   │   │   ├── router.json
    │   │   │   └── …
    │   │   └── tools.json
    │   └── loader.py
    └── py.typed
└── tests/
    ├── unit/
    │   ├── test_phases_parse.py
    │   ├── test_phases_validate.py
    │   ├── test_typecheck.py
    │   ├── test_scope_check.py
    │   ├── test_resolve_credentials.py
    │   ├── test_resolve_references.py
    │   ├── test_topo_sort.py
    │   ├── test_cycle_detect.py
    │   └── test_serialization.py
    └── integration/
        └── test_compiler_full.py
```

---

## 3. Public API

```python
# packages/compiler/src/compiler/__init__.py
"""compiler — YAML → IR."""

from compiler.abc import AbstractCompilerPhase
from compiler.compiler import Compiler
from compiler.diagnostics import CompilerDiagnostic, Severity
from compiler.errors import (
    CompileError, CompilerError, CycleError, ScopeLeakError,
    TypeMismatchError, UnknownCredentialReferenceError,
    UnknownToolReferenceError,
)
from compiler.result import CompileResult
from compiler.serialization import ir_from_json, ir_to_json
from compiler.settings import CompilerSettings

__all__ = [
    "AbstractCompilerPhase",
    "CompileError", "CompileResult", "Compiler", "CompilerDiagnostic",
    "CompilerError", "CompilerSettings",
    "CycleError", "ScopeLeakError", "Severity", "TypeMismatchError",
    "UnknownCredentialReferenceError", "UnknownToolReferenceError",
    "ir_from_json", "ir_to_json",
]
```

---

## 4. The diagnostic model

```python
# packages/compiler/src/compiler/diagnostics.py
from __future__ import annotations
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    ERROR   = "error"
    WARNING = "warning"
    INFO    = "info"


@dataclass(frozen=True, slots=True, kw_only=True)
class Suggestion:
    """A 'quick fix' the canvas can apply."""
    kind: str                                       # "wrap_in_live" | "set_default" | …
    payload: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    description: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class CompilerDiagnostic:
    """One issue produced by a phase.

    Carries node_id / port_id / edge_id so the canvas can highlight.
    """
    severity: Severity
    code: str                                       # 'compiler.scope_leak', 'compiler.type_mismatch', …
    message: str
    node_id: str | None = None
    port_id: str | None = None
    edge_id: str | None = None
    line: int | None = None                         # YAML source line
    column: int | None = None
    suggestion: Suggestion | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity.value,
            "code": self.code,
            "message": self.message,
            "node_id": self.node_id,
            "port_id": self.port_id,
            "edge_id": self.edge_id,
            "line": self.line,
            "column": self.column,
            "suggestion": (
                {"kind": self.suggestion.kind,
                 "payload": dict(self.suggestion.payload),
                 "description": self.suggestion.description}
                if self.suggestion else None
            ),
        }
```

---

## 5. The result type

```python
# packages/compiler/src/compiler/result.py
from __future__ import annotations
from dataclasses import dataclass, field

from compiler.diagnostics import CompilerDiagnostic, Severity
from compiler.errors import CompileError
from core_types.ir import IRAgentDefinition


@dataclass(frozen=True, slots=True, kw_only=True)
class CompileResult:
    """The compiler's output.

    Even on failure, partial diagnostics are returned so the canvas can
    show every issue at once.
    """
    ir: IRAgentDefinition | None
    diagnostics: tuple[CompilerDiagnostic, ...]

    @property
    def has_errors(self) -> bool:
        return any(d.severity == Severity.ERROR for d in self.diagnostics)

    @property
    def errors(self) -> tuple[CompilerDiagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == Severity.ERROR)

    @property
    def warnings(self) -> tuple[CompilerDiagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == Severity.WARNING)

    def raise_if_errors(self) -> None:
        if self.has_errors:
            raise CompileError(list(self.errors))
```

---

## 6. The phase abstraction

```python
# packages/compiler/src/compiler/abc.py
from __future__ import annotations
from abc import ABC, abstractmethod

from compiler.diagnostics import CompilerDiagnostic
from compiler.phase_state import PhaseState


class AbstractCompilerPhase(ABC):
    """One step in the compile pipeline.

    Phases don't raise on user errors — they emit CompilerDiagnostics.
    The orchestrator decides whether to abort based on the diagnostic
    list.

    Phases CAN raise BuilderError for genuine programmer / system errors
    (DB unavailable, etc.).
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """e.g. 'parse', 'validate', 'typecheck'."""

    @abstractmethod
    async def run(self, state: PhaseState) -> tuple[CompilerDiagnostic, ...]:
        """Mutate `state` (its mutable fields) and return diagnostics for THIS phase."""
```

The `PhaseState` is a small mutable workspace that flows through the
pipeline:

```python
# packages/compiler/src/compiler/phase_state.py
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any

from core_types.ir import IRAgentDefinition


@dataclass
class PhaseState:
    """Mutable state that phases read from / write to.

    DESIGN: mutable to avoid reconstructing immutable models per phase
        ✅ Phases stay simple and fast
        ✅ Final IR is built in EmitIrPhase from the populated fields
        ❌ Phases must respect ownership (each phase writes a defined slice)
    """
    yaml_text: str
    yaml_doc: dict[str, Any] | None = None          # parsed YAML
    api_version: str | None = None
    workspace_id: str | None = None
    parsed_nodes: list[dict] = field(default_factory=list)
    parsed_edges: list[dict] = field(default_factory=list)
    typed_ports: dict[str, dict] = field(default_factory=dict)  # node_id → port_id → schema
    resolved_credentials: list = field(default_factory=list)
    resolved_tools: list = field(default_factory=list)
    resolved_sub_agents: list = field(default_factory=list)
    resolved_mcp_servers: list = field(default_factory=list)
    final_ir: IRAgentDefinition | None = None
    # Phase-specific scratch
    scratch: dict[str, Any] = field(default_factory=dict)
```

---

## 7. The orchestrator

```python
# packages/compiler/src/compiler/compiler.py
from __future__ import annotations
import logging
from collections.abc import Sequence

from providify import InjectInstances, Singleton

from compiler.abc import AbstractCompilerPhase
from compiler.diagnostics import CompilerDiagnostic, Severity
from compiler.phase_state import PhaseState
from compiler.result import CompileResult
from core_types.ids import WorkspaceId


_logger = logging.getLogger(__name__)


@Singleton
class Compiler:
    """Orchestrates phases in declared order.

    DESIGN: phases as InjectInstances ordered by priority
        ✅ A new phase is one new @Component class.
        ✅ Order is enforced by providify priority (lower = earlier).
        ❌ Order changes require touching priority across phase classes.
    """

    def __init__(self, phases: InjectInstances[AbstractCompilerPhase]) -> None:
        # InjectInstances returns sorted by priority ascending; lowest first.
        self._phases = list(phases)
        _logger.info("compiler initialized",
                     extra={"phases": [p.name for p in self._phases]})

    async def compile(
        self, *, yaml_text: str, workspace_id: WorkspaceId,
    ) -> CompileResult:
        state = PhaseState(yaml_text=yaml_text, workspace_id=workspace_id)
        all_diagnostics: list[CompilerDiagnostic] = []
        for phase in self._phases:
            diagnostics = await phase.run(state)
            all_diagnostics.extend(diagnostics)
            # Abort on phase that produced an error (don't emit IR with
            # broken inputs feeding later phases).
            if any(d.severity == Severity.ERROR for d in diagnostics):
                _logger.info(
                    "compiler aborted at phase",
                    extra={"phase": phase.name, "errors": len(diagnostics)},
                )
                break
        return CompileResult(
            ir=state.final_ir,
            diagnostics=tuple(all_diagnostics),
        )
```

---

## 8. Phases — one file each

### 8.1 ParsePhase

```python
# packages/compiler/src/compiler/phases/parse.py
from __future__ import annotations

import yaml
from providify import Component, Priority

from compiler.abc import AbstractCompilerPhase
from compiler.diagnostics import CompilerDiagnostic, Severity
from compiler.phase_state import PhaseState
from providify_extensions.qualifiers import ParsePhase as ParseQ


@Component(priority=10)        # lowest = first
class YamlParsePhase(AbstractCompilerPhase):
    @property
    def name(self) -> str:
        return "parse"

    async def run(self, state: PhaseState) -> tuple[CompilerDiagnostic, ...]:
        try:
            doc = yaml.safe_load(state.yaml_text)
        except yaml.YAMLError as e:
            line = getattr(getattr(e, "problem_mark", None), "line", None)
            return (CompilerDiagnostic(
                severity=Severity.ERROR,
                code="compiler.parse.yaml_error",
                message=f"YAML parse error: {e}",
                line=(line + 1) if line is not None else None,
            ),)
        if not isinstance(doc, dict):
            return (CompilerDiagnostic(
                severity=Severity.ERROR,
                code="compiler.parse.not_mapping",
                message="Top-level YAML must be a mapping.",
            ),)
        state.yaml_doc = doc
        state.api_version = doc.get("apiVersion")
        return ()
```

### 8.2 SchemaValidatePhase

Validates the parsed dict against the JSON Schema for the declared
`apiVersion`. Schemas live at `compiler/schemas/v1alpha1/agent.json`.

### 8.3 TypeCheckPhase

Walks edges; for each, fetches the source port's `schema` (JSON Schema)
and the destination port's `schema`. Asserts the source is a subtype.

```python
@Component(priority=30)
class TypeCheckPhase(AbstractCompilerPhase):
    @property
    def name(self) -> str:
        return "typecheck"

    async def run(self, state: PhaseState) -> tuple[CompilerDiagnostic, ...]:
        diagnostics: list[CompilerDiagnostic] = []
        # state.parsed_nodes and parsed_edges populated by previous phases
        port_index = self._index_ports(state.parsed_nodes)
        for edge in state.parsed_edges:
            ok, why = self._check_edge_types(edge, port_index)
            if not ok:
                diagnostics.append(CompilerDiagnostic(
                    severity=Severity.ERROR,
                    code="compiler.typecheck.mismatch",
                    message=f"Type mismatch on edge {edge['id']}: {why}",
                    edge_id=edge["id"],
                ))
        return tuple(diagnostics)

    def _index_ports(self, nodes): ...
    def _check_edge_types(self, edge, port_index) -> tuple[bool, str]: ...
```

### 8.4 ScopeCheckPhase

Detects:
- Cycles in synchronous chains (LLM nodes feeding LLM nodes via deterministic edges).
- Unreachable nodes.
- HITL nodes as entrypoints (forbidden).
- Memory references to scopes the agent doesn't own.

```python
@Component(priority=40)
class ScopeCheckPhase(AbstractCompilerPhase):
    @property
    def name(self) -> str:
        return "scope_check"

    async def run(self, state: PhaseState) -> tuple[CompilerDiagnostic, ...]:
        diagnostics: list[CompilerDiagnostic] = []
        # Cycle detection
        from compiler.graph.cycle_detect import detect_cycles
        cycles = detect_cycles(state.parsed_nodes, state.parsed_edges)
        for cycle in cycles:
            diagnostics.append(CompilerDiagnostic(
                severity=Severity.ERROR,
                code="compiler.cycle",
                message=f"Cycle detected: {' → '.join(cycle)}",
            ))
        # Reachability
        from compiler.graph.reachability import unreachable_nodes
        unreachable = unreachable_nodes(state.parsed_nodes, state.parsed_edges,
                                        entrypoint=state.yaml_doc["entrypoint"])
        for node_id in unreachable:
            diagnostics.append(CompilerDiagnostic(
                severity=Severity.WARNING,
                code="compiler.unreachable",
                message=f"Node {node_id} is unreachable from entrypoint.",
                node_id=node_id,
            ))
        # HITL as entrypoint
        if any(n["id"] == state.yaml_doc["entrypoint"] and n["type"] == "hitl"
               for n in state.parsed_nodes):
            diagnostics.append(CompilerDiagnostic(
                severity=Severity.ERROR,
                code="compiler.hitl_entrypoint",
                message="HITL node cannot be an entrypoint.",
                node_id=state.yaml_doc["entrypoint"],
            ))
        return tuple(diagnostics)
```

### 8.5 ResolveCredentialsPhase

Validates every `credential_ref` against the workspace's credentials
metadata; populates `state.resolved_credentials` with full
`ResolvedCredential` records (vault_path + env_var_name, no secret).

```python
@Component(priority=50)
class ResolveCredentialsPhase(AbstractCompilerPhase):
    @property
    def name(self) -> str:
        return "resolve_credentials"

    def __init__(self, repo: Inject[CredentialRefRepository]) -> None:
        self._repo = repo

    async def run(self, state: PhaseState) -> tuple[CompilerDiagnostic, ...]:
        diagnostics: list[CompilerDiagnostic] = []
        refs_in_yaml = self._collect_refs(state.yaml_doc)
        seen: dict[str, ResolvedCredential] = {}
        for ref in refs_in_yaml:
            try:
                meta = await self._repo.find_by_name(name=ref.name)
            except EntityNotFoundError:
                diagnostics.append(CompilerDiagnostic(
                    severity=Severity.ERROR,
                    code="compiler.unknown_credential",
                    message=f"Unknown credential ref: {ref.name!r}",
                    node_id=ref.node_id,
                ))
                continue
            seen[ref.name] = ResolvedCredential(
                name=ref.name,
                vault_path=meta.vault_path,
                env_var_name=ref.env_var_name,
            )
        state.resolved_credentials = list(seen.values())
        return tuple(diagnostics)
```

### 8.6 ResolveReferencesPhase

Resolves tool, sub-agent, and MCP-server references. Sub-agents are
checked against the workspace's published agents; MCP servers against
the workspace's MCP catalog.

### 8.7 EmitIrPhase

The final phase: assembles a fully-resolved `IRAgentDefinition` from
`state`'s populated fields.

```python
@Component(priority=100)        # last
class EmitIrPhase(AbstractCompilerPhase):
    @property
    def name(self) -> str:
        return "emit_ir"

    async def run(self, state: PhaseState) -> tuple[CompilerDiagnostic, ...]:
        # If any prior phase emitted an error, the orchestrator already
        # aborted; this phase only runs on a clean state.
        ir = self._build_ir(state)
        state.final_ir = ir
        return ()

    def _build_ir(self, state: PhaseState) -> IRAgentDefinition: ...
```

---

## 9. Graph algorithms

```python
# packages/compiler/src/compiler/graph/cycle_detect.py
from __future__ import annotations
from collections.abc import Sequence


def detect_cycles(
    nodes: Sequence[dict], edges: Sequence[dict],
) -> list[list[str]]:
    """Tarjan's SCC; returns cycles (each is a list of node ids in order).

    Empty list = DAG.
    """
    ...


# packages/compiler/src/compiler/graph/topo_sort.py
def topological_sort(
    nodes: Sequence[dict], edges: Sequence[dict],
) -> list[str]:
    """Kahn's algorithm; raises if cycles exist."""
    ...


# packages/compiler/src/compiler/graph/reachability.py
def unreachable_nodes(
    nodes: Sequence[dict], edges: Sequence[dict], entrypoint: str,
) -> list[str]:
    """BFS from entrypoint; returns nodes not reachable."""
    ...
```

These algorithms are pure; they are unit-tested without DI.

---

## 10. Serialization

```python
# packages/compiler/src/compiler/serialization.py
from __future__ import annotations
import json
from typing import Any

from core_types.ir import IRAgentDefinition


def ir_to_json(ir: IRAgentDefinition) -> bytes:
    """IR → canonical JSON bytes (sorted keys, no whitespace)."""
    return json.dumps(_to_dict(ir), sort_keys=True, separators=(",", ":")).encode()


def ir_from_json(blob: bytes) -> IRAgentDefinition:
    """JSON bytes → IR.

    Raises:
        CorruptArtifactError: blob shape doesn't match current IR_API_VERSION.
    """
    ...


def _to_dict(ir: IRAgentDefinition) -> dict[str, Any]: ...
def _from_dict(data: dict[str, Any]) -> IRAgentDefinition: ...
```

The serialization is **deterministic** (sorted keys + content-hash
friendly). The `agent_versions.yaml_sha256` column is computed from
the YAML; the `agent_versions.ir_snapshot` column stores the
deterministic JSON for fast re-deployment.

---

## 11. The DI Configuration

```python
# packages/compiler/src/compiler/di.py
from providify import Configuration, Inject, Provider

from compiler.compiler import Compiler


@Configuration
class CompilerConfig:
    """Phases register themselves via @Component(priority=N).

    The Compiler injects them via InjectInstances ordered by priority.
    """

    @Provider(singleton=True)
    def compiler(self) -> Compiler:
        # InjectInstances resolution happens at construction time;
        # providify scans the package via container.scan("compiler.phases").
        from providify import InjectInstances
        from compiler.abc import AbstractCompilerPhase
        return Compiler(phases=InjectInstances[AbstractCompilerPhase])  # placeholder
```

> The actual wiring uses `container.scan("compiler.phases", recursive=True)`
> in the service's `lifespan`. Phase discovery is automatic; new phases
> need only be added under `compiler/phases/` with `@Component(priority=N)`.

---

## 12. Connection points

| Imported by | Uses |
|---|---|
| `studio-api` (publish endpoint) | `Compiler.compile`, `CompileResult.raise_if_errors` |
| `codegen` | `IR types` (consumer of compile output) |
| `runner` | `ir_from_json` (load IR from registry) |
| `audit` | (logs CompileError events with diagnostics) |

`compiler` imports from: `core_types`, `providify`,
`providify_extensions`, `persistence` (credential metadata repo),
`audit`. Plus `pyyaml`, `jsonschema` (third-party).

---

## 13. Tests

| File | Asserts |
|---|---|
| `unit/test_phases_parse.py` | malformed YAML → diagnostic with line; valid → state populated |
| `unit/test_phases_validate.py` | every JSON Schema rule produces a diagnostic |
| `unit/test_typecheck.py` | mismatched ports → diagnostic; matched → none |
| `unit/test_scope_check.py` | cycles, unreachable, HITL-as-entrypoint all detected |
| `unit/test_resolve_credentials.py` | unknown credential → diagnostic; resolved → ResolvedCredential |
| `unit/test_resolve_references.py` | tool/agent/MCP refs resolved or diagnostic |
| `unit/test_topo_sort.py` | DAGs sorted; cyclic raises |
| `unit/test_cycle_detect.py` | detects single-node, two-node, complex cycles |
| `unit/test_serialization.py` | `ir_to_json` deterministic; round-trip preserves identity |
| `integration/test_compiler_full.py` | every fixture in `tests/fixtures/agents/*.yaml` compiles cleanly or with expected diagnostics |

The fixture corpus mirrors `packages/codegen/tests/golden/fixtures/`
so codegen and compiler share inputs.

---

## 14. Performance budget

| Operation | Target |
|---|---|
| Compile 50-node agent | < 200ms p99 |
| Validation phase alone | < 50ms |
| Cycle detection on 200-node DAG | < 10ms |

The compiler is synchronous from the API endpoint's perspective —
HTTP request waits.

---

## 15. Adding a new phase

```
1. Add a file `packages/compiler/src/compiler/phases/<name>.py`.
2. Subclass AbstractCompilerPhase.
3. Decorate with @Component(priority=<N>) — pick a priority that places
   the phase in the right order (between existing phases' priorities).
4. Update tech-design/packages/compiler.md (this file) §1 and §8.
5. Add unit tests in tests/unit/test_phases_<name>.py.
6. The Compiler.compile orchestrator picks it up automatically via
   InjectInstances.
```
