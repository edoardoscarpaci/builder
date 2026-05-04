# 10 — Observability & Budget Management

> Observability and budget are tightly coupled in this platform: every LLM
> call produces both a **span** (for tracing) and a **usage event** (for
> budgeting). They share the same instrumentation point. This doc defines
> the pipeline end-to-end: from span emission inside a runner to dashboards
> the user sees in Studio.

---

## Table of Contents

1. [The three signals: traces, metrics, logs (+ datasets)](#1-the-three-signals)
2. [OpenTelemetry pipeline](#2-opentelemetry-pipeline)
3. [GenAI semantic conventions](#3-genai-semantic-conventions)
4. [What we instrument](#4-what-we-instrument)
5. [Telemetry collector internals](#5-telemetry-collector-internals)
6. [Storage backends per profile](#6-storage-backends-per-profile)
7. [Budget management](#7-budget-management)
8. [Dataset capture pipeline](#8-dataset-capture-pipeline)
9. [Dashboards & studio UI](#9-dashboards--studio-ui)
10. [Alerts](#10-alerts)
11. [Generated-code instrumentation (opt-in)](#11-generated-code-instrumentation)

---

## 1. The Three Signals (+ Datasets)

| Signal | What it carries | Where it goes |
|---|---|---|
| **Traces** | request → agent run → node → LLM call hierarchy | OTLP → collector → Tempo (or Jaeger) |
| **Metrics** | counters (token usage, error rate, queue depth), histograms (latency) | OTLP → collector → Prometheus |
| **Logs** | structured JSON events from services and agents | OTLP/loki — Loki (or stdout in local-dev) |
| **Datasets** | full chat I/O for fine-tuning (opt-in per agent) | NATS subject → object store as parquet |

Datasets are *not* a standard OTel signal. We piggyback on the OTel
SDK's exporter pattern and route dataset events to a dedicated NATS subject.

---

## 2. OpenTelemetry Pipeline

```
                 ┌───────────────────────────────────────────┐
                 │  IN-PROCESS                                │
                 │  ┌─────────────────────────────────────┐   │
   span/metric → │  │ TracerProvider / MeterProvider      │ → │ ── OTLP/HTTP ──┐
                 │  │   (SDK + sampler + processor)       │   │                 │
                 │  └─────────────────────────────────────┘   │                 │
                 └───────────────────────────────────────────┘                 │
                                                                                ▼
                                              ┌───────────────────────────────────────┐
                                              │  OPENTELEMETRY COLLECTOR (sidecar/dep) │
                                              │   processors:                          │
                                              │     - resourcedetection                │
                                              │     - tail-based sampler               │
                                              │     - batch                            │
                                              │     - workspace_id partitioner         │
                                              │   exporters:                           │
                                              │     - otlp/tempo (traces)              │
                                              │     - otlp/prom (metrics)              │
                                              │     - loki (logs)                      │
                                              │     - file (dev fallback)              │
                                              └───────────────────────────────────────┘
                                                            │
                                ┌───────────────────────────┼───────────────────────────┐
                                ▼                           ▼                           ▼
                          ┌──────────┐               ┌──────────┐               ┌──────────┐
                          │  Tempo   │               │Prometheus│               │   Loki   │
                          │ (traces) │               │(metrics) │               │  (logs)  │
                          └──────────┘               └──────────┘               └──────────┘
                                                            ▲
                                                            │ scrape
                                                  ┌──────────────────┐
                                                  │   Grafana (UI)   │
                                                  └──────────────────┘
```

`DESIGN: collector as a sidecar, not a library`
✅ Decouples app from backend choice — switch Tempo→Jaeger via collector config
✅ Tail-based sampling lives in the collector, not the app
✅ Air-gapped profile: collector emits to local files when no backend is reachable
❌ One more component to deploy (mitigated: shipped in the same compose file)

---

## 3. GenAI Semantic Conventions

We adopt the **OTel GenAI semantic conventions** (gen_ai.* namespace) so
spans emitted by our runner are immediately readable by any OTel-conformant
tool (Grafana, Datadog, Honeycomb, SigNoz, Jaeger).

Reference: https://opentelemetry.io/docs/specs/semconv/gen-ai/

Span name pattern: `gen_ai.{operation_name} {request.model}` — e.g.
`gen_ai.chat gpt-4o`.

### Required span attributes

| Attribute | Example | Notes |
|---|---|---|
| `gen_ai.system` | `openai`, `anthropic`, `bedrock`, `ollama` | The vendor |
| `gen_ai.operation.name` | `chat`, `embeddings`, `completion`, `tools` | What kind of call |
| `gen_ai.request.model` | `gpt-4o-2024-08-06` | Exact model id |
| `gen_ai.response.model` | `gpt-4o-2024-08-06` | What the response actually used |
| `gen_ai.request.temperature` | `0.2` | |
| `gen_ai.request.max_tokens` | `1024` | |
| `gen_ai.response.id` | `chatcmpl-...` | |
| `gen_ai.response.finish_reasons` | `["stop"]` | |
| `gen_ai.usage.input_tokens` | `1250` | |
| `gen_ai.usage.output_tokens` | `340` | |
| `gen_ai.token.type` | `input` / `output` / `cached` | metric label |

### Custom attributes (builder-specific, prefix `builder.`)

| Attribute | Example | Notes |
|---|---|---|
| `builder.workspace_id` | `ws_01J...` | tenant identity |
| `builder.agent_version_id` | `av_01J...` | which version is running |
| `builder.agent_id` | `ag_01J...` | which agent |
| `builder.node_id` | `triage_node` | which node fired this call |
| `builder.session_id` | `ss_01J...` | conversation session |
| `builder.request_id` | `req_01J...` | top-level request id |
| `builder.trace_origin` | `chatbot` / `task` / `internal` | execution mode |
| `builder.budget.cost_usd` | `0.012` | computed post-call |
| `builder.budget.policy_id` | `pol_01J...` | policy in effect |
| `builder.tenant.region` | `us` / `eu` | data residency |

### Metrics emitted

| Metric | Type | Labels | Description |
|---|---|---|---|
| `gen_ai.client.token.usage` | counter | `system, model, token_type, workspace, agent_version` | tokens consumed |
| `gen_ai.client.operation.duration` | histogram (ms) | `system, model, operation, workspace, agent_version, status` | call duration |
| `builder.agent.invocations.total` | counter | `protocol, mode, status, workspace, agent_version` | agent runs |
| `builder.agent.duration` | histogram (ms) | `workspace, agent_version, mode` | end-to-end agent time |
| `builder.budget.spent_usd` | counter | `workspace, agent_version, dimension` | cost accrual |
| `builder.budget.exceeded.total` | counter | `workspace, agent_version, policy` | budget block events |
| `builder.hitl.pending.gauge` | gauge | `workspace` | HITL queue depth |
| `builder.hitl.decision.duration` | histogram (s) | `workspace, decision` | time to decide |
| `builder.guardrail.violation.total` | counter | `workspace, agent_version, kind` | guardrail rejections |
| `builder.runner.agents.loaded` | gauge | `pod, workspace` | active in-memory agents |
| `builder.runner.lru.evictions.total` | counter | `pod` | cold-cache evictions |

---

## 4. What We Instrument

### 4.1 Service-level (auto)

Every FastAPI service uses `opentelemetry-instrumentation-fastapi` plus
the SQLAlchemy and HTTPx instrumentations. These are wired in
`packages/observability/src/observability/di.py`:

```python
@Configuration
class ObservabilityConfig:
    def __init__(self, settings: Inject[ObservabilitySettings]) -> None:
        self._s = settings

    @Provider(singleton=True)
    def tracer_provider(self) -> TracerProvider:
        provider = TracerProvider(
            resource=Resource.create({
                "service.name": self._s.service_name,
                "service.version": self._s.service_version,
                "deployment.environment": self._s.profile,
                "builder.tenant.region": self._s.region,
            }),
            sampler=ParentBasedTraceIdRatio(self._s.trace_sampling_rate),
        )
        provider.add_span_processor(BatchSpanProcessor(_make_otlp_exporter(self._s)))
        return provider

    @Provider(singleton=True)
    def meter_provider(self) -> MeterProvider:
        return MeterProvider(
            resource=...,
            metric_readers=[PeriodicExportingMetricReader(_make_metrics_exporter(self._s))],
        )

    @Provider(singleton=True)
    def gen_ai_meter(self) -> Meter:
        return self.meter_provider().get_meter("gen_ai")

    @PostConstruct
    def install_global(self) -> None:
        trace.set_tracer_provider(self.tracer_provider())
        metrics.set_meter_provider(self.meter_provider())
        FastAPIInstrumentor().instrument()
        SQLAlchemyInstrumentor().instrument()
        HTTPXClientInstrumentor().instrument()
```

### 4.2 LLM-call-level (TelemetryInterceptor)

`TelemetryInterceptor` is the providify interceptor that wraps every
`AbstractLLMProvider.acomplete/astream` call. It produces:
- One span with the GenAI attributes from §3.
- Two metrics: `gen_ai.client.token.usage` and `gen_ai.client.operation.duration`.

```python
# packages/observability/src/observability/interceptors/telemetry.py
@Interceptor
@Singleton
class TelemetryInterceptor:
    def __init__(self,
                 tracer: Inject[Tracer],
                 meter: Inject[Meter],
                 tenant: Live[TenantContext]) -> None:
        self._tracer = tracer
        self._token_counter = meter.create_counter(
            "gen_ai.client.token.usage",
            unit="{token}",
        )
        self._duration_hist = meter.create_histogram(
            "gen_ai.client.operation.duration",
            unit="ms",
        )
        self._tenant = tenant

    @AroundInvoke
    async def around(self, ctx: InvocationContext):
        tenant = await self._tenant.aget()
        target = ctx.target          # the AbstractLLMProvider instance
        method = ctx.method.__name__
        model = ctx.kwargs.get("model")
        agent = ctx.kwargs.get("agent_version_id")
        node = ctx.kwargs.get("node_id")

        attrs = {
            "gen_ai.system": target.vendor,
            "gen_ai.operation.name": _operation(method),
            "gen_ai.request.model": model,
            "gen_ai.request.temperature": ctx.kwargs.get("temperature"),
            "gen_ai.request.max_tokens": ctx.kwargs.get("max_tokens"),
            "builder.workspace_id": tenant.workspace_id,
            "builder.agent_version_id": agent,
            "builder.node_id": node,
            "builder.tenant.region": tenant.region,
        }

        with self._tracer.start_as_current_span(
            f"gen_ai.{_operation(method)} {model}",
            attributes={k: v for k, v in attrs.items() if v is not None},
        ) as span:
            start = time.perf_counter()
            try:
                result = await ctx.proceed()
            except Exception as e:
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, str(e)))
                self._duration_hist.record(
                    (time.perf_counter() - start) * 1000,
                    {"system": target.vendor, "model": model,
                     "operation": _operation(method), "status": "error",
                     "workspace": tenant.workspace_id, "agent_version": agent},
                )
                raise

            if method == "astream":
                # wrap to capture usage at stream end
                return self._wrap_stream(result, span, start, target, tenant, agent, model, node)
            else:
                self._record_usage(result, span, start, target, tenant, agent, model)
                return result

    def _record_usage(self, result, span, start, target, tenant, agent, model) -> None:
        u = result.usage
        span.set_attributes({
            "gen_ai.usage.input_tokens": u.input_tokens,
            "gen_ai.usage.output_tokens": u.output_tokens,
            "gen_ai.response.id": result.response_id,
            "gen_ai.response.finish_reasons": tuple(result.finish_reasons),
        })
        common = {"system": target.vendor, "model": model,
                  "workspace": tenant.workspace_id, "agent_version": agent}
        self._token_counter.add(u.input_tokens, {**common, "token_type": "input"})
        self._token_counter.add(u.output_tokens, {**common, "token_type": "output"})
        self._duration_hist.record(
            (time.perf_counter() - start) * 1000,
            {**common, "operation": _operation("acomplete"), "status": "ok"},
        )
```

### 4.3 Agent-execution-level

The `AgentExecutor` (in `runner_core`) opens a parent span
`builder.agent.run` whose children are node spans
`builder.node {node_id}` and inside them the LLM spans from §4.2. This
gives Grafana traces a clean three-layer hierarchy.

### 4.4 Tool / MCP / sub-agent calls

`MediatedCallExecutor` (defined in `09-security.md` §12.2) emits a span
per outbound call with attributes:
- `builder.tool.name`, `builder.tool.kind` (`function` | `mcp` | `subagent`)
- For MCP: `builder.mcp.server_name`, `builder.mcp.tool_name`
- For subagent: `builder.subagent.id`, `builder.subagent.protocol` (`a2a` | `internal`)

### 4.5 HITL events

Each HITL pause/resume emits both a span (with parent = the agent run) and
a metric (`builder.hitl.pending.gauge` ↑, `builder.hitl.decision.duration`
on resume). On timeout-fallback the span carries
`builder.hitl.timeout = true`.

---

## 5. Telemetry Collector Internals

The collector runs as a stateless service. Configuration is per-profile.

### 5.1 Default pipeline (self-hosted profile)

```yaml
# infra/otel/collector-self-hosted.yaml
receivers:
  otlp:
    protocols:
      http: { endpoint: 0.0.0.0:4318 }
      grpc: { endpoint: 0.0.0.0:4317 }

processors:
  batch:
    timeout: 5s
    send_batch_size: 1000
  resourcedetection: { detectors: [env, system] }
  tail_sampling:
    decision_wait: 10s
    policies:
      - { type: status_code, status_code: { status_codes: [ERROR] } }
      - { type: probabilistic, probabilistic: { sampling_percentage: 5 } }
  transform/workspace_partition:
    trace_statements:
      - context: span
        statements:
          - set(attributes["loki.partition_key"], attributes["builder.workspace_id"])

exporters:
  otlp/tempo: { endpoint: tempo:4317, tls: { insecure: true } }
  prometheus: { endpoint: 0.0.0.0:8889 }
  loki: { endpoint: http://loki:3100/loki/api/v1/push }

service:
  pipelines:
    traces: { receivers: [otlp], processors: [resourcedetection, tail_sampling, batch], exporters: [otlp/tempo] }
    metrics: { receivers: [otlp], processors: [resourcedetection, batch], exporters: [prometheus] }
    logs: { receivers: [otlp], processors: [resourcedetection, batch], exporters: [loki] }
```

### 5.2 Local-dev pipeline

In local-dev the collector pipes to **stdout** by default and to
`./.builder-data/otel/` files when explicitly configured. Grafana ships
in the same compose to consume the files. There is no Tempo/Loki/Prom
container — Grafana's built-in TraceQL and LogQL drivers read directly
from local files.

### 5.3 Air-gapped pipeline

Same as self-hosted but with **no external endpoints**. All exporters
target services in the same network. The bundle ships pre-built Docker
images in a tarball.

---

## 6. Storage Backends Per Profile

| Signal | local-dev | self-hosted | air-gapped | saas |
|---|---|---|---|---|
| Traces | files (Grafana reads) | Tempo | Tempo | Tempo cluster |
| Metrics | Prometheus container | Prometheus | Prometheus | Mimir cluster |
| Logs | stdout JSON | Loki | Loki | Loki cluster |
| Datasets | object store local-fs | object store MinIO | object store MinIO | object store S3 |
| Audit (cold) | object store local-fs | object store MinIO | object store MinIO | object store S3 |

The choice of backend is **invisible to application code** — they all
speak OTLP.

---

## 7. Budget Management

### 7.1 Three layers of budget

| Layer | Granularity | Stored in | Resets |
|---|---|---|---|
| **Workspace** | Total spend per day / month | Postgres + Redis counter | midnight UTC (configurable) |
| **Agent** | Per agent_version_id | Postgres + Redis counter | configurable |
| **Per-call** | Single call max-cost | Configured per-call | n/a |

Each policy is stored as a `budget_policies` row (see existing schema in
`07-data/postgres-schema.sql`):

```sql
CREATE TABLE budget_policies (
  id UUID PRIMARY KEY,
  workspace_id UUID NOT NULL,
  scope TEXT NOT NULL,                -- 'workspace' | 'agent' | 'per_call'
  scope_id UUID,                       -- agent_version_id when scope='agent'
  max_tokens_per_window BIGINT,
  max_cost_per_window NUMERIC(12, 4),
  window TEXT NOT NULL,                -- 'hour' | 'day' | 'month'
  alert_threshold_pct INTEGER NOT NULL DEFAULT 80,
  on_exceed TEXT NOT NULL,             -- 'block' | 'warn' | 'notify'
  enabled BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (id),
  CHECK (max_tokens_per_window IS NOT NULL OR max_cost_per_window IS NOT NULL)
);
```

### 7.2 Hybrid pre-estimate + post-account

The strategy decided in `15-open-questions.md#Q15`:
1. **Pre-call**: estimate input tokens with `tiktoken` (or a vendor-specific
   tokenizer). Add a small reserve for output (configurable, default 1024).
   Compare against remaining budget. Block if the estimate would exceed.
2. **Post-call**: use the actual usage from the response/stream-final to
   true-up the counter.

Race window: N concurrent calls can each pass pre-check and over-spend by
up to N × estimate. The mitigation is a sliding-window post-account
correction plus a **soft-warn at 80%, hard-block at 100%** policy that
reduces the value of the race window.

### 7.3 The BudgetInterceptor (as introduced in §6 of `03-providify-di-conventions.md`)

The interceptor sits between the provider's `acomplete`/`astream` method
and the actual vendor call. It uses three injected services:

```python
class AbstractBudgetStore(ABC):
    @abstractmethod
    async def remaining(self, *, workspace_id: str, agent_version_id: str | None,
                        window: str) -> Decimal: ...
    @abstractmethod
    async def add_usage(self, *, workspace_id: str, agent_version_id: str | None,
                        input_tokens: int, output_tokens: int, model: str) -> None: ...
    @abstractmethod
    async def reserve(self, *, workspace_id: str, agent_version_id: str | None,
                      estimated_cost: Decimal) -> ReservationToken: ...
    @abstractmethod
    async def release(self, token: ReservationToken) -> None: ...
```

Default implementation: `RedisBudgetStore` — `INCRBYFLOAT` on hash keys
`builder:budget:{workspace}:{window}:{day}` with a fallback to Postgres
for durability (write-behind, every minute).

### 7.4 Pricing table

A static-but-updateable JSON file ships with the platform (and is
overridable per workspace):

```json
{
  "openai": {
    "gpt-4o-2024-08-06":      { "input_per_mtok": 2.50,  "output_per_mtok": 10.00 },
    "gpt-4o-mini":             { "input_per_mtok": 0.15,  "output_per_mtok": 0.60 },
    "text-embedding-3-small":  { "input_per_mtok": 0.02,  "output_per_mtok": 0     }
  },
  "anthropic": {
    "claude-opus-4-7":         { "input_per_mtok": 15.00, "output_per_mtok": 75.00 },
    "claude-sonnet-4-6":       { "input_per_mtok": 3.00,  "output_per_mtok": 15.00 },
    "claude-haiku-4-5-20251001": { "input_per_mtok": 1.00, "output_per_mtok": 5.00 }
  },
  "ollama": {
    "*":                       { "input_per_mtok": 0.0,   "output_per_mtok": 0.0   }
  }
}
```

For local LLMs we charge $0 by default but record token usage so users can
still see consumption. A workspace can override the price table to reflect
their own costing model (e.g., "$0.001/1k tokens for our internal GPU
cluster").

### 7.5 Budget UI

Path: `/workspace/settings/budgets`

- **Overview**: current spend vs budget per workspace, per agent. Sparkline
  for the last 30 days.
- **Policies list**: CRUD with form fields matching the schema.
- **Forecast** panel: based on the last 7 days, projects monthly spend.
- **Alert log**: every threshold-crossed event.

### 7.6 Budget actions on exceed

| `on_exceed` | Behavior |
|---|---|
| `block` | LLM call raises `BudgetExceededError`; agent run terminates with status `budget_exceeded` |
| `warn` | Call proceeds; an OTel event is emitted; UI shows yellow banner |
| `notify` | Call proceeds; a notification (email/webhook/slack) is sent to admins |

---

## 8. Dataset Capture Pipeline

Per `15-open-questions.md#Q14`, dataset capture is **opt-in per agent**
(`observability.dataset_collection: true`) and requires an active PII
guardrail.

### 8.1 The capture point

A providify `@Decorator` wraps `AbstractLLMProvider`:

```python
@Decorator
class DatasetCaptureLLMDecorator(AbstractLLMProvider):
    def __init__(self,
                 delegate: Delegate[AbstractLLMProvider],
                 publisher: Inject[AbstractEventPublisher],
                 tenant: Live[TenantContext],
                 redactor: Inject[PiiRedactor]) -> None: ...

    async def acomplete(self, messages, **kwargs):
        result = await self._delegate.acomplete(messages, **kwargs)
        if self._capture_enabled(kwargs):
            redacted_in = await self._redactor.redact_messages(messages)
            redacted_out = await self._redactor.redact_text(result.content)
            await self._publisher.publish(
                Topic.RUNNER_DATASET_CHAT,
                ChatTurnCaptured(
                    workspace_id=self._tenant.get().workspace_id,
                    agent_version_id=kwargs["agent_version_id"],
                    session_id=kwargs.get("session_id"),
                    turn_index=kwargs.get("turn_index", 0),
                    inputs=redacted_in,
                    output=redacted_out,
                    model=kwargs["model"],
                    usage=result.usage,
                    timestamp=datetime.now(timezone.utc),
                ),
            )
        return result
```

The decorator binds **only when** the agent definition declares
`observability.dataset_collection: true`. We use providify's `@Alternative`
+ `enable_alternative()` to install it conditionally at agent-load time.

### 8.2 The sink

A small `dataset-writer` worker (lives inside `telemetry-collector`)
subscribes to `runner.dataset.chat`, batches by workspace/day, and writes
parquet files via `AbstractObjectStore`:

```
{object_store}/datasets/{workspace_id}/{yyyy}/{mm}/{dd}/{batch_id}.parquet
```

Schema (Arrow / Parquet):
```
session_id: string
agent_version_id: string
turn_index: int32
role: string                 # 'user' | 'assistant' | 'tool'
content: string
model: string
input_tokens: int64
output_tokens: int64
timestamp: timestamp[ms, UTC]
metadata: struct<...>
```

### 8.3 Privacy controls

- **PII redactor** is mandatory before publishing. Default: `presidio` for
  US PII categories (SSN, CC, email, phone). EU adds GDPR categories.
- **Redaction policy** is per-workspace; default replaces matches with
  `[REDACTED:CATEGORY]`.
- **Per-message opt-out**: messages containing a special header
  (`X-Builder-No-Capture: 1`) are dropped before redaction.
- **Right to be forgotten (DSAR)**: a tool can purge by `session_id` or
  `user_id` across the parquet archive (rewrites the affected files).

---

## 9. Dashboards & Studio UI

Three places observability shows up in the user-facing app:

### 9.1 Per-agent live view

Path: `/agents/{agent_id}/live`

- **Activity feed** — real-time stream of invocations, with status badges.
- **Trace explorer** — embedded Tempo TraceQL view; jump from an invocation
  row to the full trace.
- **Token gauge** — current minute / hour / day token use vs budget.
- **Error rate** — last 1h/24h/7d.
- **Latency p50/p95/p99** — last 1h.
- **HITL pending** — list of open HITL checkpoints for this agent.

### 9.2 Workspace overview

Path: `/workspace/overview`

- Combined cost across agents.
- Top 10 most-used agents.
- Top 10 expensive sessions.
- Errors heatmap.

### 9.3 Trace deep-dive

Embedded Grafana Explore via iframe (Studio gives Grafana a per-user JWT
that scopes queries to the current workspace). Falls back to a built-in
trace renderer when Grafana isn't deployed (local-dev profile).

---

## 10. Alerts

### 10.1 Built-in alert rules (Prometheus)

```yaml
# infra/prometheus/alerts.yaml (excerpt)
groups:
  - name: builder.budgets
    rules:
      - alert: BudgetExceeded
        expr: increase(builder_budget_exceeded_total[5m]) > 0
        labels: { severity: warning }
        annotations:
          summary: "Workspace {{ $labels.workspace }} hit budget limit"
      - alert: BudgetSoftThreshold
        expr: |
          (sum by (workspace) (builder_budget_spent_usd) /
           sum by (workspace) (builder_budget_limit_usd)) > 0.8
        for: 10m
        labels: { severity: info }
  - name: builder.agents
    rules:
      - alert: AgentErrorRate
        expr: |
          sum by (workspace, agent_version) (rate(builder_agent_invocations_total{status="error"}[5m])) /
          sum by (workspace, agent_version) (rate(builder_agent_invocations_total[5m])) > 0.05
        for: 10m
      - alert: AgentLatencyP99
        expr: histogram_quantile(0.99, sum by (le, workspace, agent_version) (rate(builder_agent_duration_bucket[5m]))) > 30000
        for: 10m
  - name: builder.hitl
    rules:
      - alert: HitlBacklogStuck
        expr: builder_hitl_pending_gauge > 50
        for: 30m
```

### 10.2 Alert routing

- Alerts go to Alertmanager.
- Per-workspace routes via `workspace` label → workspace-configured webhooks
  (Slack, email, PagerDuty).
- A "budget exceeded" alert also triggers an in-platform notification
  shown in Studio's notification bell.

---

## 11. Generated-Code Instrumentation (Opt-In)

When a user exports an agent's Python code, the codegen backend optionally
embeds OTel instrumentation. Three modes:

| Mode | What's emitted | Ships in generated code? |
|---|---|---|
| `none` | nothing | no telemetry libs |
| `local` | stdout JSON via `OTLPLogExporter`-equivalent | otel-sdk only |
| `remote` | OTLP to an endpoint of the user's choice | otel-sdk + exporter |

Configured in the YAML:

```yaml
observability:
  telemetry: remote
  endpoint: ${OTEL_EXPORTER_OTLP_ENDPOINT}    # env-substituted at runtime
  service_name: customer-support-agent
  attributes:
    deployment.environment: prod
```

The codegen backend renders `observability.py` per the chosen mode. By
default (per `15-open-questions.md#Q13`) telemetry in exported code is
**off**.

---

## 12. Cheat Sheet

| Task | Where to look |
|---|---|
| Add a new metric | `observability/di.py`; add a `meter.create_counter(...)`; record from the relevant interceptor |
| Add a new span attribute | the interceptor or service that owns the operation; prefer GenAI semconv names |
| Add a new alert | `infra/prometheus/alerts.yaml`; if user-facing, also add to Studio's alert template |
| Change a model's price | per-workspace override JSON, or the platform-default JSON |
| See why a budget blocked | the audit log + the `BudgetInterceptor` decision span (`builder.budget.policy_id` attribute) |
| Disable dataset capture | set `observability.dataset_collection: false` in the agent YAML |
| Add a new PII category | extend the redactor in `packages/dataset/src/dataset/pii.py`; redactor is itself injectable |
