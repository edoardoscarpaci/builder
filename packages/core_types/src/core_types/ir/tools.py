"""core_types.ir.tools — Tool and MCP tool reference types.

Tools are capabilities that an LLM node can invoke during a run. They come
in two flavours:
  - **Inline tools** (``IRTool``): defined directly in the agent YAML with
    a JSON schema for their parameters. The runner dispatches them by kind.
  - **MCP tool references** (``IRMcpToolRef``): pointers to tools hosted on
    a registered MCP server. The MCP client fetches their schemas at warm-up.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True, kw_only=True)
class IRMcpToolRef:
    """Reference to an MCP tool on a registered MCP server.

    Used inside ``IRTool.mcp_ref`` when the tool is actually a remote MCP
    capability. The runner resolves this to a real MCP call at execution time.

    Attributes:
        server_id: The id of the registered ``IRMcpServerRef``.
        tool_name: The tool's name as declared by the MCP server.
        description: Optional human-readable description. Populated from the
            MCP server's tool manifest at warm-up time.

    Example::

        ref = IRMcpToolRef(
            server_id="my-weather-server",
            tool_name="get_forecast",
            description="Returns a 5-day weather forecast for a given city.",
        )
    """

    server_id: str
    tool_name: str
    description: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class IRTool:
    """An inline tool definition.

    Used by ``IRLlmNode.tool_refs`` to give an LLM access to tools during
    a run. The runner dispatches tool calls by matching ``id`` against the
    tool registry.

    Attributes:
        id: Unique id within the agent definition (e.g., ``"search-web"``).
        name: Display name shown to the LLM in the system prompt or tool list.
        description: What the tool does — used in tool-call generation prompts.
        parameters_schema: JSON Schema string describing the tool's input
            parameters. The LLM uses this to construct valid tool calls.
        kind: Dispatch kind — ``"function"`` (Python callable), ``"mcp"``
            (remote MCP call), or ``"http"`` (direct HTTP request).
        mcp_ref: Populated when ``kind == "mcp"``. Points at the MCP server
            and tool name. ``None`` for other kinds.

    Edge cases:
        - ``kind == "mcp"`` requires ``mcp_ref`` to be non-None. The compiler
          enforces this in ValidatePhase.
        - ``kind == "function"`` tools have their handlers registered by the
          codegen backend at agent load time.

    Example::

        tool = IRTool(
            id="search-web",
            name="search_web",
            description="Search the web for a query.",
            parameters_schema='{"type":"object","properties":{"query":{"type":"string"}}}',
            kind="function",
        )
    """

    id: str
    name: str
    description: str
    parameters_schema: str
    kind: str
    mcp_ref: IRMcpToolRef | None = None
