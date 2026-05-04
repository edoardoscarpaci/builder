# `codegen` — Tech Design

> **Layer 4.** IR → runnable Python project. Plugin architecture via
> Python entry points. v1 ships LangGraph; CrewAI / AutoGen / DSPy
> are stubs that raise `BackendNotRegisteredError` for now.

---

## 1. Purpose

- Define the `AbstractCodegenBackend` contract.
- Provide a registry that discovers backends via `entry_points`.
- Ship `LangGraphBackend` — a complete generator that produces a
  `uv`-buildable Python project.
- Use Jinja2 templates for code generation (one template per node kind).
- Provide golden-file tests so backend output is byte-stable.

---

## 2. File layout

```
packages/codegen/
├── pyproject.toml                       ← entry_points: builder.codegen_backends.langgraph
├── README.md
└── src/codegen/
    ├── __init__.py
    ├── abc.py                           ← AbstractCodegenBackend
    ├── errors.py                        ← CodegenError + subclasses
    ├── types.py                         ← GeneratedFile, CodegenOptions, BackendCapability
    ├── settings.py                      ← CodegenSettings
    ├── di.py                            ← CodegenConfig + CodegenBackendRegistry
    ├── registry.py                      ← CodegenBackendRegistry
    ├── packaging.py                     ← zip + manifest helpers (write to ObjectStore)
    ├── impl/
    │   ├── __init__.py
    │   └── langgraph/
    │       ├── __init__.py              ← LangGraphBackend (the entry-point class)
    │       ├── backend.py               ← class LangGraphBackend(AbstractCodegenBackend)
    │       ├── builder.py               ← per-IR file builder (orchestrates per-node renderers)
    │       ├── renderers/
    │       │   ├── __init__.py
    │       │   ├── llm_node.py
    │       │   ├── router_node.py
    │       │   ├── transform_node.py
    │       │   ├── hitl_node.py
    │       │   ├── memory_node.py
    │       │   ├── fan_out_node.py
    │       │   ├── fan_in_node.py
    │       │   ├── subagent_node.py
    │       │   ├── tool_node.py
    │       │   ├── http_call_node.py
    │       │   ├── code_execute_node.py        ← raises CodeExecuteUnsupportedError
    │       │   └── guardrail_node.py
    │       └── templates/
    │           ├── pyproject.toml.j2
    │           ├── env_example.j2
    │           ├── readme.md.j2
    │           ├── gitignore.j2
    │           ├── agent.py.j2
    │           ├── state.py.j2
    │           ├── server.py.j2                ← FastAPI server (A2A + MCP + OpenAI)
    │           ├── observability.py.j2         ← optional OTel wiring
    │           ├── nodes/
    │           │   ├── llm.py.j2
    │           │   ├── router.py.j2
    │           │   ├── …
    │           ├── tools/
    │           │   └── function_tool.py.j2
    │           └── tests/
    │               ├── conftest.py.j2
    │               └── test_unit.py.j2
    └── py.typed
└── tests/
    ├── unit/
    │   ├── test_registry.py
    │   ├── test_packaging.py
    │   └── test_renderers.py
    ├── integration/
    │   ├── test_generated_imports.py
    │   └── test_generated_runs.py
    └── golden/
        ├── fixtures/
        │   ├── hello_world/
        │   │   ├── ir.json
        │   │   └── expected/langgraph/...
        │   ├── triage_with_router/
        │   ├── hitl_with_timeout/
        │   ├── fan_out_fan_in/
        │   ├── memory_long_term/
        │   └── multi_agent_a2a/
        └── test_langgraph_golden.py
```

---

## 3. Public API

```python
# packages/codegen/src/codegen/__init__.py
"""codegen — IR → Python project (pluggable backends)."""

from codegen.abc import AbstractCodegenBackend, BackendCapability
from codegen.errors import (
    BackendNotRegisteredError, CodeExecuteUnsupportedError,
    CodegenError, TemplateRenderError, UnsupportedFeatureError,
)
from codegen.registry import CodegenBackendRegistry
from codegen.settings import CodegenSettings
from codegen.types import CodegenOptions, GeneratedFile

__all__ = [
    "AbstractCodegenBackend",
    "BackendCapability", "BackendNotRegisteredError",
    "CodegenBackendRegistry", "CodegenError", "CodegenOptions", "CodegenSettings",
    "CodeExecuteUnsupportedError",
    "GeneratedFile", "TemplateRenderError", "UnsupportedFeatureError",
]
```

---

## 4. The Backend Protocol

```python
# packages/codegen/src/codegen/abc.py
from __future__ import annotations
from abc import ABC, abstractmethod
from collections.abc import Sequence

from codegen.types import CodegenOptions, GeneratedFile
from core_types.ir import IRAgentDefinition, NodeKind


class BackendCapability(ABC):
    """Marker enum-like; a backend declares which features it supports."""
    HITL                = "hitl"
    MEMORY_VECTOR       = "memory_vector"
    MEMORY_EPISODIC     = "memory_episodic"
    SUBAGENT_INTERNAL   = "subagent_internal"
    SUBAGENT_A2A        = "subagent_a2a"
    MCP_TOOLS           = "mcp_tools"
    GUARDRAILS          = "guardrails"
    CODE_EXECUTE        = "code_execute"
    STREAMING           = "streaming"


class AbstractCodegenBackend(ABC):
    """Generates files from IR.

    Backends register via `entry_points`:

        # pyproject.toml of the backend package
        [project.entry-points."builder.codegen_backends"]
        langgraph = "codegen.impl.langgraph:LangGraphBackend"
        crewai    = "codegen_crewai:CrewAIBackend"
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """e.g. 'langgraph', 'crewai', 'autogen', 'dspy'."""

    @property
    @abstractmethod
    def supported_node_types(self) -> frozenset[NodeKind]:
        """The set of NodeKind this backend can compile."""

    @property
    @abstractmethod
    def capabilities(self) -> frozenset[str]:
        """BackendCapability values the backend supports."""

    @abstractmethod
    def validate(self, ir: IRAgentDefinition) -> Sequence[str]:
        """Return a list of human-readable warnings for unsupported features.

        Returns:
            Empty tuple if everything supported. Otherwise human-readable
            warnings (the studio shows these BEFORE the user clicks Publish).
        """

    @abstractmethod
    async def generate(
        self, ir: IRAgentDefinition, options: CodegenOptions,
    ) -> Sequence[GeneratedFile]:
        """Produce a list of files. The orchestrator zips them and uploads."""
```

---

## 5. Value objects

```python
# packages/codegen/src/codegen/types.py
from __future__ import annotations
from dataclasses import dataclass, field
from enum import StrEnum


class TelemetryMode(StrEnum):
    NONE   = "none"
    LOCAL  = "local"
    REMOTE = "remote"


@dataclass(frozen=True, slots=True, kw_only=True)
class CodegenOptions:
    """Per-generation options passed by the caller."""
    backend: str                                    # 'langgraph' | 'crewai' | …
    package_name: str                               # snake_case Python package
    telemetry: TelemetryMode = TelemetryMode.NONE
    include_tests: bool = True
    include_dockerfile: bool = True
    target_python: str = "3.12"
    license_text: str = "Apache-2.0"
    extra_template_vars: tuple[tuple[str, str], ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True, kw_only=True)
class GeneratedFile:
    """One file in the generated project.

    `path` is relative to the project root.
    """
    path: str
    content: str | bytes
    executable: bool = False
```

---

## 6. The registry

```python
# packages/codegen/src/codegen/registry.py
from __future__ import annotations
import logging
from importlib.metadata import entry_points

from providify import PostConstruct, Singleton

from codegen.abc import AbstractCodegenBackend
from codegen.errors import BackendNotRegisteredError


_logger = logging.getLogger(__name__)


@Singleton
class CodegenBackendRegistry:
    """Discovers backends via entry_points; serves them by name."""

    def __init__(self) -> None:
        self._backends: dict[str, AbstractCodegenBackend] = {}

    @PostConstruct
    def discover(self) -> None:
        eps = entry_points(group="builder.codegen_backends")
        for ep in eps:
            try:
                backend_cls = ep.load()
                instance = backend_cls()
                self._backends[instance.name] = instance
                _logger.info("codegen backend registered",
                             extra={"backend": instance.name})
            except Exception as e:
                _logger.exception(
                    "failed to load codegen backend",
                    extra={"entry_point": ep.name, "error": str(e)},
                )

    def get(self, name: str) -> AbstractCodegenBackend:
        try:
            return self._backends[name]
        except KeyError:
            raise BackendNotRegisteredError(name) from None

    def list(self) -> tuple[str, ...]:
        return tuple(self._backends.keys())
```

---

## 7. The LangGraph backend

```python
# packages/codegen/src/codegen/impl/langgraph/backend.py
from __future__ import annotations
from collections.abc import Sequence

from codegen.abc import AbstractCodegenBackend, BackendCapability
from codegen.errors import CodeExecuteUnsupportedError, UnsupportedFeatureError
from codegen.impl.langgraph.builder import LangGraphProjectBuilder
from codegen.types import CodegenOptions, GeneratedFile
from core_types.ir import IRAgentDefinition, NodeKind


class LangGraphBackend(AbstractCodegenBackend):
    """Generates a LangGraph-based agent project.

    Output structure::

        <package_name>/
        ├── pyproject.toml
        ├── .env.example
        ├── .gitignore
        ├── README.md
        ├── src/<package_name>/
        │   ├── __init__.py
        │   ├── agent.py            ← build_graph() returns a compiled StateGraph
        │   ├── state.py            ← TypedDict + reducers
        │   ├── server.py           ← FastAPI: /v1/chat/completions, /a2a, /mcp
        │   ├── observability.py    ← optional OTel
        │   ├── nodes/
        │   │   ├── __init__.py
        │   │   └── <one file per node>
        │   └── tools/
        │       └── <one file per function tool>
        └── tests/
            ├── conftest.py
            └── test_unit.py
    """

    @property
    def name(self) -> str:
        return "langgraph"

    @property
    def supported_node_types(self) -> frozenset[NodeKind]:
        return frozenset({
            NodeKind.LLM, NodeKind.ROUTER, NodeKind.TRANSFORM,
            NodeKind.HITL, NodeKind.MEMORY_READ, NodeKind.MEMORY_WRITE,
            NodeKind.FAN_OUT, NodeKind.FAN_IN, NodeKind.SUBGRAPH,
            NodeKind.SUBAGENT, NodeKind.TOOL, NodeKind.HTTP_CALL,
            NodeKind.GUARDRAIL,
            # CODE_EXECUTE intentionally absent — see Q4 [DECIDED]
        })

    @property
    def capabilities(self) -> frozenset[str]:
        return frozenset({
            BackendCapability.HITL, BackendCapability.MEMORY_VECTOR,
            BackendCapability.MEMORY_EPISODIC, BackendCapability.SUBAGENT_INTERNAL,
            BackendCapability.SUBAGENT_A2A, BackendCapability.MCP_TOOLS,
            BackendCapability.GUARDRAILS, BackendCapability.STREAMING,
        })

    def validate(self, ir: IRAgentDefinition) -> Sequence[str]:
        warnings: list[str] = []
        for node in ir.nodes:
            if node.kind not in self.supported_node_types:
                warnings.append(
                    f"Node {node.id!r} kind {node.kind!r} is not supported by langgraph; "
                    f"the generated agent will raise {node.kind!r}UnsupportedError at startup."
                )
            if node.kind == NodeKind.CODE_EXECUTE:
                warnings.append(
                    f"Code-execute node {node.id!r} is not supported in v1. "
                    f"The generated stub raises CodeExecuteUnsupportedError. "
                    f"Tracked in v1.1."
                )
        return tuple(warnings)

    async def generate(
        self, ir: IRAgentDefinition, options: CodegenOptions,
    ) -> Sequence[GeneratedFile]:
        builder = LangGraphProjectBuilder(ir, options)
        return await builder.build()
```

### The project builder

```python
# packages/codegen/src/codegen/impl/langgraph/builder.py
from __future__ import annotations
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from codegen.impl.langgraph.renderers import (
    llm_node, router_node, transform_node, hitl_node,
    memory_node, fan_out_node, fan_in_node, subagent_node,
    tool_node, http_call_node, code_execute_node, guardrail_node,
)
from codegen.types import CodegenOptions, GeneratedFile
from core_types.ir import IRAgentDefinition, NodeKind


_NODE_RENDERERS = {
    NodeKind.LLM: llm_node.render,
    NodeKind.ROUTER: router_node.render,
    NodeKind.TRANSFORM: transform_node.render,
    NodeKind.HITL: hitl_node.render,
    NodeKind.MEMORY_READ: memory_node.render_read,
    NodeKind.MEMORY_WRITE: memory_node.render_write,
    NodeKind.FAN_OUT: fan_out_node.render,
    NodeKind.FAN_IN: fan_in_node.render,
    NodeKind.SUBAGENT: subagent_node.render,
    NodeKind.TOOL: tool_node.render,
    NodeKind.HTTP_CALL: http_call_node.render,
    NodeKind.CODE_EXECUTE: code_execute_node.render,    # raises at codegen time
    NodeKind.GUARDRAIL: guardrail_node.render,
}


class LangGraphProjectBuilder:
    """Builds a generated project from an IR.

    Each method returns a list of GeneratedFile; the orchestrator
    concatenates them.
    """

    def __init__(self, ir: IRAgentDefinition, options: CodegenOptions) -> None:
        self._ir = ir
        self._options = options
        self._env = Environment(
            loader=PackageLoader("codegen.impl.langgraph", "templates"),
            autoescape=select_autoescape(),
            keep_trailing_newline=True,
            trim_blocks=True, lstrip_blocks=True,
        )

    async def build(self) -> list[GeneratedFile]:
        files: list[GeneratedFile] = []
        files += self._project_metadata()
        files += self._state_module()
        files += self._node_modules()
        files += self._tools_module()
        files += self._agent_module()
        files += self._server_module()
        files += self._observability_module()
        if self._options.include_tests:
            files += self._tests()
        if self._options.include_dockerfile:
            files += self._dockerfile()
        return files

    def _project_metadata(self) -> list[GeneratedFile]:
        ctx = self._common_context()
        return [
            GeneratedFile(path="pyproject.toml",
                          content=self._render("pyproject.toml.j2", ctx)),
            GeneratedFile(path=".env.example",
                          content=self._render("env_example.j2", ctx)),
            GeneratedFile(path=".gitignore",
                          content=self._render("gitignore.j2", ctx)),
            GeneratedFile(path="README.md",
                          content=self._render("readme.md.j2", ctx)),
        ]

    def _state_module(self) -> list[GeneratedFile]:
        ctx = self._common_context()
        return [GeneratedFile(
            path=f"src/{self._options.package_name}/state.py",
            content=self._render("state.py.j2", ctx),
        )]

    def _node_modules(self) -> list[GeneratedFile]:
        files: list[GeneratedFile] = [GeneratedFile(
            path=f"src/{self._options.package_name}/nodes/__init__.py",
            content="",
        )]
        for node in self._ir.nodes:
            renderer = _NODE_RENDERERS[node.kind]
            content = renderer(node, self._ir, self._env)
            files.append(GeneratedFile(
                path=f"src/{self._options.package_name}/nodes/{node.id}.py",
                content=content,
            ))
        return files

    def _tools_module(self) -> list[GeneratedFile]: ...
    def _agent_module(self) -> list[GeneratedFile]: ...
    def _server_module(self) -> list[GeneratedFile]: ...
    def _observability_module(self) -> list[GeneratedFile]: ...
    def _tests(self) -> list[GeneratedFile]: ...
    def _dockerfile(self) -> list[GeneratedFile]: ...

    def _render(self, template: str, ctx: dict) -> str:
        return self._env.get_template(template).render(**ctx)

    def _common_context(self) -> dict: ...
```

### One renderer example

```python
# packages/codegen/src/codegen/impl/langgraph/renderers/llm_node.py
from __future__ import annotations
from jinja2 import Environment

from core_types.ir import IRAgentDefinition, IRLlmNode


def render(
    node: IRLlmNode, ir: IRAgentDefinition, env: Environment,
) -> str:
    """Generate src/<pkg>/nodes/<node.id>.py for an LLM node."""
    template = env.get_template("nodes/llm.py.j2")
    return template.render(
        node=node,
        agent=ir,
        env_var=node.credential_ref.env_var_name,
        model=node.model,
        system_prompt=node.system_prompt,
        temperature=node.temperature,
        max_tokens=node.max_tokens,
        tool_refs=node.tool_refs,
        mcp_tool_refs=node.mcp_tool_refs,
    )
```

The corresponding template:

```python
# packages/codegen/src/codegen/impl/langgraph/templates/nodes/llm.py.j2
"""LLM node: {{ node.label }}"""
from __future__ import annotations
import os
from typing import Any

from langchain_openai import ChatOpenAI         # or whichever vendor
from langchain_core.messages import HumanMessage, SystemMessage

from {{ agent.package_name }}.state import State

_MODEL = ChatOpenAI(
    model="{{ model }}",
    temperature={{ temperature }},
    {% if max_tokens %}max_tokens={{ max_tokens }},{% endif %}
    api_key=os.environ["{{ env_var }}"],
)


async def {{ node.id }}(state: State) -> dict[str, Any]:
    """{{ node.description or "Generated LLM node." }}"""
    messages = [
        SystemMessage(content="""{{ system_prompt | replace("\"\"\"", "\\\"\\\"\\\"") }}"""),
        *state["messages"],
    ]
    response = await _MODEL.ainvoke(messages)
    return {"messages": state["messages"] + [response]}
```

(Templates use Jinja2; quote-escaping inside multiline system prompts
is the most common edge case.)

---

## 8. Packaging — write to ObjectStore

```python
# packages/codegen/src/codegen/packaging.py
from __future__ import annotations
import io
import zipfile
from collections.abc import Sequence

from codegen.types import GeneratedFile
from object_storage.abc import AbstractObjectStore
from object_storage.types import PutOptions


async def upload_archive(
    store: AbstractObjectStore,
    *,
    files: Sequence[GeneratedFile],
    key: str,
) -> str:
    """Zip the files in-memory and upload to the object store.

    Returns:
        The key (echo). Caller persists the metadata.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            content = f.content if isinstance(f.content, bytes) else f.content.encode()
            zinfo = zipfile.ZipInfo(filename=f.path)
            if f.executable:
                zinfo.external_attr = 0o755 << 16
            zf.writestr(zinfo, content)
    buf.seek(0)
    await store.put(
        key=key, data=buf.getvalue(),
        options=PutOptions(content_type="application/zip"),
    )
    return key
```

---

## 9. The DI Configuration

```python
# packages/codegen/src/codegen/di.py
from providify import Configuration, Inject, Provider, Singleton

from codegen.registry import CodegenBackendRegistry


@Configuration
class CodegenConfig:
    @Provider(singleton=True)
    def registry(self) -> CodegenBackendRegistry:
        return CodegenBackendRegistry()
        # @PostConstruct (in CodegenBackendRegistry) does the discovery.
```

---

## 10. Connection points

| Imported by | Uses |
|---|---|
| `studio-api` (publish endpoint) | `CodegenBackendRegistry.get('langgraph').generate(ir, options)` + `upload_archive` |
| Compiler | (none — codegen consumes IR; compiler produces it) |

`codegen` imports from: `core_types` (IR), `providify`,
`providify_extensions`, `object_storage`. Plus `jinja2` (third-party).

---

## 11. Tests

| File | Asserts |
|---|---|
| `unit/test_registry.py` | entry_points discovery; missing backend → BackendNotRegisteredError |
| `unit/test_packaging.py` | zip round-trip; executable bit preserved |
| `unit/test_renderers.py` | each renderer produces valid Python (parses with ast.parse) |
| `golden/test_langgraph_golden.py` | byte-stable output for every fixture |
| `integration/test_generated_imports.py` | uv install -e + import works for hello_world fixture |
| `integration/test_generated_runs.py` | run hello_world via subprocess; mocked OpenAI; assert output |

### Golden test pattern

```python
@pytest.mark.parametrize("fixture", _list_fixtures())
async def test_langgraph_golden(fixture: str, snapshot, container):
    ir_blob = (Path("golden/fixtures") / fixture / "ir.json").read_bytes()
    ir = ir_from_json(ir_blob)
    backend = container.get(CodegenBackendRegistry).get("langgraph")
    files = await backend.generate(
        ir, CodegenOptions(backend="langgraph", package_name=fixture),
    )
    actual = {f.path: f.content for f in files}
    assert actual == snapshot
```

`syrupy` handles the snapshot serialization. Updates need explicit
`--snapshot-update`.

---

## 12. Performance budget

| Operation | Target |
|---|---|
| Generate medium fixture (20 nodes) | < 500ms |
| Render single template | < 5ms |
| Zip & upload to local-fs | < 100ms |

---

## 13. Adding a new backend (e.g., CrewAI)

```
1. Create a new package `packages/codegen_crewai/`.
2. In its src/codegen_crewai/, implement CrewAIBackend(AbstractCodegenBackend).
3. Add to its pyproject.toml:
     [project.entry-points."builder.codegen_backends"]
     crewai = "codegen_crewai:CrewAIBackend"
4. The backend declares supported_node_types (some kinds like fan_out
   may not map; declare honestly).
5. Add fixtures under tests/golden/fixtures/<feature>/expected/crewai/.
6. Run the golden tests; iterate until stable.
7. Add the new package to architecture/01-package-graph.md (Layer 4).
8. Update tech-design/packages/codegen.md (this file) §1 + §3.
```
