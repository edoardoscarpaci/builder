# 05 — Telemetry Collector

> OpenTelemetry collector + custom dataset-capture pipeline.
> Two roles in one process: classic OTLP ingest and chat-I/O capture to S3.

---

## 1. Process

```
telemetry-collector on :8087 (HTTP) + :4317 (OTLP/grpc) + :4318 (OTLP/http)
├── OTLP receivers   → standard collector pipelines:
│     - traces  → OTLP/grpc → Tempo (Grafana stack)
│     - metrics → Prometheus exporter on :9464
│     - logs    → Loki (logs are JSON-structured)
├── NATS consumer
│     - subject: runner.dataset.chat   → ChatTurnCaptured records
│     - subject: runner.telemetry.spans (proto)
└── Pipelines (custom)
     ├── PII redactor      ← regex + classifier (configurable)
     └── Dataset writer    ← S3 partitioned by workspace + month
```

---

## 2. OTel configuration

`infra/otel/collector-config.yaml` (excerpt):

```yaml
receivers:
  otlp:
    protocols:
      grpc: { endpoint: 0.0.0.0:4317 }
      http: { endpoint: 0.0.0.0:4318 }

processors:
  batch: {}
  attributes/genai:
    actions:
      - { key: gen_ai.system, action: insert, value: ${env:GEN_AI_SYSTEM} }
  filter/redact_pii:
    spans:
      include:
        match_type: regexp
        attributes:
          - key: gen_ai.prompt
            value: ".*"
      action: update
      operation: redact

exporters:
  otlp/tempo:
    endpoint: tempo:4317
    tls: { insecure: true }
  prometheus:
    endpoint: 0.0.0.0:9464
  loki:
    endpoint: http://loki:3100/loki/api/v1/push

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [batch, attributes/genai, filter/redact_pii]
      exporters: [otlp/tempo]
    metrics:
      receivers: [otlp]
      processors: [batch]
      exporters: [prometheus]
    logs:
      receivers: [otlp]
      processors: [batch]
      exporters: [loki]
```

---

## 3. GenAI semantic conventions used

(See `10-observability-and-budget.md` for the canonical attribute table.)
Every LLM span has these attributes (per OTel GenAI semconv):

| Attribute | Type | Example |
|---|---|---|
| `gen_ai.operation.name` | string | `chat` |
| `gen_ai.system` | string | `openai` |
| `gen_ai.provider.name` | string | `openai` |
| `gen_ai.request.model` | string | `gpt-4o` |
| `gen_ai.request.temperature` | double | `0.0` |
| `gen_ai.request.max_tokens` | int | `4096` |
| `gen_ai.response.model` | string | `gpt-4o-2024-11-20` |
| `gen_ai.response.id` | string | `chatcmpl-...` |
| `gen_ai.response.finish_reasons` | string[] | `["stop"]` |
| `gen_ai.usage.input_tokens` | int | `123` |
| `gen_ai.usage.output_tokens` | int | `456` |
| `gen_ai.conversation.id` | string | (correlation_id) |

Agent-level spans add:

| Attribute | Example |
|---|---|
| `gen_ai.operation.name` | `invoke_agent` |
| `gen_ai.agent.id` | `<uuid>` |
| `gen_ai.agent.name` | `support-triage` |
| `gen_ai.workflow.name` | `workflow.supervisor` |

Tool spans use operation name `execute_tool` and span name
`execute_tool {tool_name}`.

---

## 4. Dataset capture

When `agentDefinition.observability.exportDataset == true` (and
`guardrails.piiRedact == true`), the runner emits to NATS:

```python
@dataclass(frozen=True, slots=True)
class ChatTurnCaptured:
    workspace_id: str
    agent_id: str
    agent_version_id: str
    correlation_id: str
    role: str                          # "user" | "assistant" | "tool"
    content: str                       # already PII-redacted at runner edge
    tool_name: str | None
    tool_args: dict | None
    tool_result: dict | None
    ts: datetime
    region: str                        # "us" | "eu"
```

Telemetry-collector subscribes to `runner.dataset.chat` and writes parquet
to `s3://builder-datasets-{region}/workspace={ws}/year={YYYY}/month={MM}/`.
Files are flushed every 5 minutes or 64 MB, whichever first. See
`07-data/s3-layout.md`.

---

## 5. Operator burden

This service is the only one whose config lives outside Python (the
collector pipeline). The custom NATS-to-S3 dataset pipeline is a thin
Python process bundled alongside the official OTel collector binary.
Both run in the same pod (sidecar pattern).

---

## 6. providify wiring (custom pipeline)

```python
# services/telemetry-collector/src/telemetry_collector/di.py
@Configuration
class TelemetryConfig:
    def __init__(self, observability, messaging, persistence): ...

@Singleton
class DatasetSink:
    def __init__(
        self,
        sub: Annotated[AbstractEventSubscriber, InjectMeta(qualifier=TelemetryBus)],
        s3: Inject[AbstractObjectStore],
        redactor: Inject[PiiRedactor],
    ) -> None: ...

    @PostConstruct
    async def start(self) -> None:
        await self._sub.subscribe("runner.dataset.chat", self._handle)

    async def _handle(self, evt: ChatTurnCaptured) -> None:
        evt = self._redactor.redact(evt)        # second-pass redaction
        await self._buffer.append(evt)
        if self._buffer.should_flush():
            await self._flush_to_s3()
```

---

## 7. Tests

- Integration: NATS testcontainer + MinIO for S3-compatible store. Verify a
  message published to `runner.dataset.chat` ends up in MinIO partitioned
  correctly.
- Unit: redactor regex tests against a corpus of synthetic PII.
