# 08 — Canvas Model

> The visual builder is the platform's flagship surface. This doc defines
> the canvas data model, how it maps to the IR (`04-domain-model.md`),
> and the validation overlay that surfaces compiler errors inline.

---

## 1. Three-Layer Model

```
┌───────────────────────────────────────────────────────────┐
│  Canvas state (xyflow nodes/edges + UI state)              │  ← in-browser
├───────────────────────────────────────────────────────────┤
│  YAML draft  (canonical user-editable form)                │  ← persisted on save
├───────────────────────────────────────────────────────────┤
│  IR  (compiler output; what codegen consumes)              │  ← derived
└───────────────────────────────────────────────────────────┘
```

**Round-tripping.** Canvas ⇄ YAML are kept in sync at all times via a
debounced bidirectional binding:

```
Canvas mutation → applyToYaml(draft, mutation)
                → debounce 300ms
                → POST /api/v1/agents/{id}:compile  (compiler returns IR + diagnostics)
                → render diagnostics on canvas

YAML edit       → parseToCanvas(text)
                → if parse OK: replace canvas state
                → POST /api/v1/agents/{id}:compile
```

---

## 2. xyflow Node Data Model

Every canvas node carries the IR node it represents plus presentation
metadata:

```typescript
// frontend/studio/src/components/canvas/types.ts
import { Node, Edge } from "@xyflow/react";

type Position = { x: number; y: number };

type NodeKind =
  | "llm"
  | "router"
  | "transform"
  | "code_execute"
  | "http_call"
  | "memory_read"
  | "memory_write"
  | "fan_out"
  | "fan_in"
  | "subgraph"
  | "subagent"          // call another agent
  | "tool"              // a function tool
  | "hitl"
  | "guardrail";

interface CanvasNodeData {
  // IR-level
  irKind: NodeKind;
  config: unknown;                      // discriminated by irKind; matches IR types
  inputPorts: PortSpec[];
  outputPorts: PortSpec[];

  // UI-level
  label: string;
  description?: string;
  validationErrors: ValidationError[];
  validationWarnings: ValidationWarning[];
  collapsed: boolean;
  pinned: boolean;
}

type CanvasNode = Node<CanvasNodeData>;

interface PortSpec {
  id: string;
  name: string;
  type: "control" | "data";
  schema?: JsonSchema;                  // for typed data ports
  required: boolean;
}

interface CanvasEdgeData {
  fromPort: string;
  toPort: string;
  condition?: string;                   // for router edges
  label?: string;
  validationErrors: ValidationError[];
}
type CanvasEdge = Edge<CanvasEdgeData>;
```

`★ Insight ─────────────────────────────────────`
The two-port-system (control vs data) is what makes the canvas able to
express both **flow** and **values**. Control ports drive execution
order; data ports describe how state field N is read/written. This
matches LangGraph's StateGraph + channels mental model exactly, which
makes the codegen mapping a one-to-one rather than a "best effort".
`─────────────────────────────────────────────────`

---

## 3. Node Renderer Pattern

Each `NodeKind` has its own renderer + config panel:

```
components/canvas/
├── nodes/
│   ├── LlmNode.tsx
│   ├── RouterNode.tsx
│   ├── TransformNode.tsx
│   ├── HttpCallNode.tsx
│   ├── HitlNode.tsx
│   ├── MemoryReadNode.tsx
│   ├── MemoryWriteNode.tsx
│   ├── FanOutNode.tsx
│   ├── FanInNode.tsx
│   ├── SubagentNode.tsx
│   ├── ToolNode.tsx
│   ├── SubgraphNode.tsx
│   ├── CodeExecuteNode.tsx
│   └── GuardrailNode.tsx
├── panels/
│   ├── LlmPanel.tsx
│   ├── ...
└── canvas-store.ts                ← Zustand store
```

The renderer is a small visual element (icon, name, ports, status badge).
The panel is the right-side configuration drawer that opens when the user
clicks the node.

Example (abridged):

```tsx
// components/canvas/nodes/LlmNode.tsx
export function LlmNode({ data, selected }: NodeProps<CanvasNodeData>) {
  const { config, validationErrors } = data;
  return (
    <NodeFrame selected={selected} kind="llm" errors={validationErrors}>
      <NodeHeader icon={<BrainIcon />} title={data.label} subtitle={config.model}>
        <StatusBadge errors={validationErrors} />
      </NodeHeader>
      <NodeBody>
        <span className="text-xs text-muted">temp {config.temperature}</span>
      </NodeBody>
      {data.inputPorts.map(p => <Handle key={p.id} type="target" position="left" id={p.id} />)}
      {data.outputPorts.map(p => <Handle key={p.id} type="source" position="right" id={p.id} />)}
    </NodeFrame>
  );
}
```

---

## 4. The Validation Overlay

Compiler diagnostics drive an inline, non-modal overlay:

| Severity | Visual |
|---|---|
| `error` | Red ring around the node + red badge in the header + red squiggle on the affected port |
| `warning` | Yellow ring + tooltip on hover |
| `info` | Blue dot in corner; appears in the side panel as a list |

The compiler returns diagnostics in this shape:

```typescript
interface CompilerDiagnostic {
  severity: "error" | "warning" | "info";
  code: string;                          // e.g. "scope-leak", "type-mismatch", "unknown-credential"
  message: string;
  node_id?: string;                      // attaches to a node
  edge_id?: string;                      // or to an edge
  port_id?: string;                      // or to a specific port
  suggestion?: { kind: "fix"; payload: unknown };
}
```

A diagnostic with a `suggestion` of kind `fix` exposes a "Quick fix"
button in the side panel that applies a structural change (e.g., "wrap
this dependency in `Live[T]`").

---

## 5. Generated-Code Pane

A toggleable Monaco editor (read-only) shows what the codegen would emit
for the current draft. Updates with a 500ms debounce after any compiler
success.

```
Canvas              YAML            Generated Code
┌─────────┐  ┌─────────────┐  ┌────────────────────┐
│ ●─→●─→●  │  │ apiVersion: │  │ from langgraph...  │
│   │  │   │  │ kind: ...   │  │ def build_graph(): │
│   ●  ●   │  │ nodes:      │  │   ...              │
└─────────┘  └─────────────┘  └────────────────────┘
```

Toggling backends (LangGraph / future CrewAI) re-renders this pane via
`POST /api/v1/agents/{id}:codegen?backend=...`.

---

## 6. Undo / Redo

A simple operation log per agent:

```typescript
type CanvasOp =
  | { kind: "add_node"; node: CanvasNode }
  | { kind: "remove_node"; id: string }
  | { kind: "update_config"; id: string; before: unknown; after: unknown }
  | { kind: "add_edge"; edge: CanvasEdge }
  | { kind: "remove_edge"; id: string }
  | { kind: "move_node"; id: string; before: Position; after: Position };

interface CanvasStore {
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  past: CanvasOp[];
  future: CanvasOp[];
  apply(op: CanvasOp): void;
  undo(): void;
  redo(): void;
}
```

Each op is reversible. Save buttons trigger a server save and clear
`past`/`future` (history is per-session, not persisted).

---

## 7. Validation that Runs in the Browser

Some checks are fast-feedback and run client-side without calling the
compiler:

- Cycle detection (DFS on the edges).
- Disconnected nodes (no path from entrypoint).
- Missing required ports.
- Unknown port references on edges.

The full validation (scope leaks, type compatibility, credential
resolution) only the compiler can do, so it's debounced.

---

## 8. The Node Palette

A drag-source panel on the left lists all available node types, grouped:

```
Inputs / Outputs
  ↳ entrypoint, output

Reasoning
  ↳ llm, router, guardrail

Data
  ↳ transform, http_call, memory_read, memory_write

Composition
  ↳ fan_out, fan_in, subgraph, subagent

Tools
  ↳ function_tool, mcp_tool, code_execute

Human
  ↳ hitl
```

Tool nodes are dynamic — the palette also shows the tools available from
the workspace's MCP servers and from the credential-bound function
catalog.

---

## 9. Templates

A "New Agent" wizard offers templates:
- Hello World (single LLM node)
- Triage with router
- RAG (memory_read + LLM + memory_write)
- Multi-agent supervisor (fan-out + sub-agents + fan-in)
- HITL approval flow

Each template is a YAML file shipped in `frontend/studio/src/templates/`
that the wizard imports and lets the user customize.

---

## 10. Save Semantics

```
                     ┌──────────────────────────────┐
   user clicks Save  │ POST /api/v1/agents/{id}      │
   ────────────────► │   { yaml, last_version_seen } │
                     │                              │
                     │  ┌─ if last_version_seen     │
                     │  │  matches DB version: OK   │
                     │  │  bump version, persist    │
                     │  │                          │
                     │  └─ else: 409 conflict      │
                     └──────────────────────────────┘
```

On 409, the UI shows a conflict toast: "Someone else edited this
agent. View diff / Force save / Reload server version."

Auto-save: the canvas store flushes to localStorage every 30s so an
unexpected close doesn't lose work.

---

## 11. Publish Flow

"Save" creates a draft revision. "Publish" creates an immutable
`agent_versions` row (sha256-hashed YAML). Publishing requires:

- All compiler diagnostics resolved (no `error`-severity items).
- All credential references resolve to existing credentials.
- All tool references resolve to current MCP servers.
- A version label (auto-suggested as `v{n}`).

A confirmation modal lists exactly what will become a new immutable
version. After publish, the draft is preserved (the user can keep
editing).

---

## 12. Test Panel Integration

The Test panel (route `/agents/{id}/test`) shares state with the canvas:
- The current trace highlights the active node (animated outline).
- Step-mode pauses at each node and surfaces the live state in a
  side panel.
- "Replay from production" loads a session from audit/datasets into
  the test panel.

Flow:

```
┌──────────────┐  invocation  ┌──────────────┐  span events  ┌──────────────┐
│  Test panel  │ ───────────► │ studio-api   │ ─── SSE ────► │  Test panel  │
└──────────────┘              │  /test/stream│               │ (highlights) │
                              └──────────────┘               └──────────────┘
```
