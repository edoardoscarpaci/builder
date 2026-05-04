# 11 — Testing Strategy

> **Bar.** No code lands in `main` without (a) unit tests for new logic,
> (b) integration tests for any interface that crosses a service boundary,
> and (c) golden-file tests for any change to a codegen backend.
>
> The platform's testability is not optional — the user explicitly said
> "the user must be able to test the agent every time they make a change."
> That same principle applies internally: the tests are the contract.

---

## 1. The Test Pyramid

```
                       ┌────────────────────┐
                       │  E2E  (Playwright) │  ← few, slow, only critical journeys
                       │   ~ 10 tests       │
                       └────────────────────┘
                  ┌──────────────────────────┐
                  │ Integration (testcontainers) │ ← per-service real-deps
                  │   ~ 50–100 tests             │
                  └──────────────────────────┘
            ┌──────────────────────────────────┐
            │ Contract tests (Pact-style)       │ ← cross-service stable contracts
            │   ~ 20–40 tests                   │
            └──────────────────────────────────┘
       ┌──────────────────────────────────────────┐
       │   Golden-file (codegen backends)          │ ← exact-output regression
       │   ~ 30 tests per backend                  │
       └──────────────────────────────────────────┘
  ┌────────────────────────────────────────────────┐
  │           Unit tests (in-memory fakes)          │ ← thousand+, instant
  │           ~ 1000–2000 tests                     │
  └────────────────────────────────────────────────┘
```

---

## 2. Tooling

| Concern | Tool |
|---|---|
| Test runner | `pytest` + `pytest-asyncio` (`asyncio_mode="auto"`) |
| Coverage | `coverage` + `pytest-cov` |
| Property-based | `hypothesis` for IR validators and policy evaluation |
| Snapshot/golden | `syrupy` for YAML / generated-code snapshots |
| Schema validation | `pydantic` for inputs, `jsonschema` for the YAML spec |
| Containers | `testcontainers-python` |
| HTTP mocks | `respx` (httpx) |
| Browser E2E | `playwright` (Python or TS — TS recommended for the studio UI) |
| Load/stress | `locust` for runner benchmarks |
| Mutation testing | `mutmut` on critical packages (authz, compiler, codegen) |

`uv` workspace runs everything:

```bash
uv run pytest                        # unit only (fast)
uv run pytest -m integration         # integration (slower)
uv run pytest -m e2e                 # full E2E (slowest, requires playwright install)
uv run pytest --cov                  # with coverage
```

---

## 3. Unit Tests

### 3.1 Per-package layout

```
packages/<feature>/
├── src/<feature>/...
└── tests/
    ├── conftest.py               ← fixtures
    ├── unit/
    │   ├── test_<file>.py
    │   └── ...
    └── integration/              ← marked @pytest.mark.integration
        └── test_<file>.py
```

### 3.2 In-memory fakes — the explicit list

These fakes ship in `packages/testing/`:

| Fake | Implements | Notes |
|---|---|---|
| `InMemoryObjectStore` | `AbstractObjectStore` | dict-backed; supports presigned URLs via fake signer |
| `InMemorySecretStore` | `AbstractSecretStore` | dict-backed; persistence-free |
| `InMemoryKvStore` | `AbstractKvStore` | dict + TTL via asyncio sleeps in tests |
| `InMemoryEventBus` | `AbstractEventPublisher`/`Subscriber` | local pub/sub with delivery hooks |
| `InMemoryVectorStore` | `AbstractVectorStore` | exact-search; small enough for tests |
| `InMemoryAuthorizer` | `AbstractAuthorizer` | rule list as a Python list-of-tuples |
| `InMemoryAclStore` | `AbstractAclStore` | dict-backed |
| `MockLLMProvider` | `AbstractLLMProvider` | scripted responses; usage controllable |
| `MockMcpTransport` | `AbstractMcpTransport` | predefined tool responses |
| `FakeKmsSigner` | `AbstractKmsSigner` | returns deterministic HMAC; not secure but tests crypto wiring |

Each fake is registered as a providify `@Alternative` keyed to the right
qualifier:

```python
# packages/testing/src/testing/llm.py
@Alternative
@Singleton(qualifier=OpenAI, priority=100)
class MockLLMProvider(AbstractLLMProvider):
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._scripts: dict[str, list[CompletionResult]] = {}

    def script(self, key: str, *responses: CompletionResult) -> None:
        self._scripts[key] = list(responses)

    async def acomplete(self, messages, **kwargs):
        key = kwargs.get("script_key") or "default"
        self.calls.append({"messages": messages, **kwargs})
        if key in self._scripts and self._scripts[key]:
            return self._scripts[key].pop(0)
        return CompletionResult(content="mocked-default",
                                usage=Usage(input_tokens=10, output_tokens=5),
                                response_id="mock-resp",
                                finish_reasons=("stop",))
```

### 3.3 Hypothesis for IR + policy

Property-based tests catch the long tail. Examples:

```python
# packages/compiler/tests/unit/test_validator_props.py
from hypothesis import given, strategies as st

@given(graph=ir_graphs())
async def test_topological_sort_is_stable(graph):
    """Every valid DAG yields a sort that respects all edges."""
    order = topological_sort(graph)
    for edge in graph.edges:
        assert order.index(edge.from_node) < order.index(edge.to_node)


@given(graph=cyclic_ir_graphs())
async def test_cycle_detection_finds_cycles(graph):
    """The validator never approves a graph with a cycle."""
    errors = validate(graph)
    assert any(isinstance(e, CycleError) for e in errors)
```

For authz:

```python
# packages/authz/tests/unit/test_decision_props.py
@given(rules=rule_sets(), subject=subjects(), resource=resources(), action=actions())
async def test_explicit_deny_always_wins(rules, subject, resource, action):
    """Deny-overrides invariant: any deny → final deny regardless of allows."""
    rules_with_deny = rules + [Rule(subject=subject.id, resource=resource.id,
                                    action=action, effect="deny")]
    decision = await CasbinAuthorizer(rules_with_deny).check(subject, resource, action)
    assert decision.allowed is False
```

### 3.4 Test class structure

Per CODING_STANDARD.md §12:
- One test class per unit under test, named `Test<UnitName>`.
- Method names describe behavior, not implementation.
- Module docstring documents what the file covers.

```python
"""
Unit tests for authz.impl.casbin_authorizer
============================================
Sections:
  - CasbinAuthorizer: ACL precedence
  - CasbinAuthorizer: RBAC role hierarchy
  - CasbinAuthorizer: ABAC condition evaluation
  - CasbinAuthorizer: deny-overrides composition

Test strategy:
  - InMemoryAclStore for per-test rule injection.
  - Pre-canned model.conf fixture for Casbin enforcer.
  - No real Postgres / Redis — pure in-memory.
"""
```

### 3.5 What unit tests must NOT do

Per CODING_STANDARD.md §12 (and reinforced):
- ❌ Hit the network, file system (beyond temp dirs), or Docker.
- ❌ Mock a class you own. Use the fake.
- ❌ Use real timers (`asyncio.sleep` with non-trivial delays). Inject a clock.
- ❌ Run > 500ms.

---

## 4. Integration Tests

### 4.1 The container catalog

| Container | Used by |
|---|---|
| `PostgresContainer` (with pgvector image) | persistence, authz, compiler |
| `RedisContainer` | budget, cache, kv |
| `NatsContainer` | messaging, telemetry, hitl |
| `MinioContainer` | object_storage tests |
| `VaultContainer` (HashiCorp Vault dev mode) | secret_store, kms tests |
| `MailpitContainer` | email tests (HITL email channel) |
| `OllamaContainer` (with tiny model `qwen2.5:0.5b`) | LLM gateway integration in air-gapped tests |

A shared fixture file lives at `packages/testing/src/testing/containers.py`:

```python
# packages/testing/src/testing/containers.py
@pytest.fixture(scope="session")
def postgres_container() -> PostgresContainer:
    with PostgresContainer("pgvector/pgvector:pg16") as c:
        # Apply migrations
        engine = create_async_engine(c.get_connection_url(driver="asyncpg"))
        asyncio.run(_run_migrations(engine))
        yield c

@pytest.fixture(scope="module")
def nats_container() -> NatsContainer: ...

@pytest.fixture(scope="module")
def vault_container() -> VaultContainer: ...
```

### 4.2 Markers and selection

```python
@pytest.mark.integration
async def test_credential_round_trip(vault_container, postgres_container):
    ...
```

Run modes:

```bash
uv run pytest                                # unit only
uv run pytest -m integration                 # integration only
uv run pytest -m "not e2e"                   # everything except E2E
uv run pytest -m "integration and authz"     # combined markers
```

### 4.3 Per-service integration suites

Each service has an `integration/` folder:

| Service | What's covered |
|---|---|
| `studio-api` | Auth flow end-to-end, agent CRUD with RLS, role/policy CRUD |
| `compiler` | Real YAML parse → IR → validate against a corpus of fixtures |
| `codegen` | LangGraph backend produces a project that compiles (`uv run python -c "import ...; ..."`) |
| `runner` | Loads a definition, exposes A2A/MCP/OpenAI endpoints, all three respond |
| `credential-store` | Vault round-trip, bootstrap flow, encrypted export decrypt-back |
| `hitl-gateway` | WebSocket pause-resume cycle with TTL expiry |
| `registry` | Heartbeat, agent card aggregation, eviction |
| `telemetry-collector` | OTLP receive, parquet write, dataset sink |
| `authz` | Casbin + ACL + ABAC composition under real Postgres |

### 4.4 Cross-profile tests

A small "smoke" suite runs the **full stack** in each profile and asserts
basic end-to-end:

```python
# tests/profile_smoke/test_local_dev_profile.py
@pytest.mark.profile_smoke
async def test_local_dev_profile_e2e(local_dev_compose):
    """
    Brings up the local-dev compose stack via testcontainers.compose
    and asserts:
      - studio-api /health returns 200
      - login as builtin admin works
      - create + deploy a hello-world agent
      - call OpenAI-compat endpoint, get a response
      - all without S3 / Vault / WorkOS
    """
```

---

## 5. Golden-File Tests for Codegen

The codegen backend has **exact-output** tests: the IR for a fixture
produces a known set of files with known content. Any drift surfaces
immediately.

### 5.1 Fixtures

```
packages/codegen/tests/golden/
├── fixtures/
│   ├── hello_world/
│   │   ├── agent.yaml             ← input
│   │   ├── ir.json                ← compiler output (cached)
│   │   └── expected/              ← what the backend should generate
│   │       └── langgraph/
│   │           ├── pyproject.toml
│   │           ├── src/hello_world/agent.py
│   │           └── ...
│   ├── triage_with_router/
│   ├── hitl_with_timeout/
│   ├── fan_out_fan_in/
│   ├── memory_long_term/
│   └── multi_agent_a2a_compose/
└── test_langgraph_golden.py
```

### 5.2 The test pattern

```python
@pytest.mark.parametrize("fixture", _list_fixtures())
def test_langgraph_golden(fixture: str, snapshot):
    ir = load_ir(f"fixtures/{fixture}/ir.json")
    backend = LangGraphBackend()
    files = backend.generate(ir, CodegenOptions(profile=LOCAL_DEV))
    assert {f.path: f.content for f in files} == snapshot
```

`syrupy` handles the snapshot comparison. Updates require an explicit
`--snapshot-update` flag.

### 5.3 Compile-and-import test

After generation, we actually `uv pip install -e` the project and import
the entrypoint to ensure it's not just text-equal but **valid Python**:

```python
@pytest.mark.integration
def test_generated_project_imports(tmp_path):
    write_project(tmp_path, files=...)
    subprocess.run(["uv", "pip", "install", "-e", "."], cwd=tmp_path, check=True)
    subprocess.run(["python", "-c", "from hello_world.agent import build_graph; build_graph()"],
                   cwd=tmp_path, check=True)
```

### 5.4 Smoke-run test

For a small fixture, we actually run it:

```python
@pytest.mark.integration
def test_generated_hello_world_runs(tmp_path, mock_openai):
    write_and_install(tmp_path, fixture="hello_world")
    out = subprocess.run(
        ["python", "-m", "hello_world", "--input", "hello"],
        cwd=tmp_path, capture_output=True, text=True, check=True,
    )
    assert "mocked-response" in out.stdout
```

The mock is wired by setting `OPENAI_BASE_URL=http://localhost:<respx_port>`
which respx intercepts.

---

## 6. Contract Tests

When two services depend on each other across NATS or HTTP, we publish a
**contract** — a static JSON Schema or a Pact file — and both sides test
against it.

### 6.1 NATS message contracts

Each subject has a Pydantic model in `packages/messaging/contracts/`:

```python
# packages/messaging/src/messaging/contracts/hitl.py
from pydantic import BaseModel

class HitlPauseRequested(BaseModel):
    correlation_id: str
    workspace_id: str
    agent_version_id: str
    checkpoint_id: str
    timeout_at: datetime
    context: dict
```

Producers serialize via this model; consumers deserialize. JSON Schemas
auto-generated from the models live in `messaging/contracts/schemas/` and
are versioned. CI fails if a model changes without bumping the schema.

### 6.2 HTTP contracts

The OpenAPI specs of each service are generated by FastAPI and committed
under `services/<svc>/openapi.json`. CI re-generates and diffs; breaking
changes must bump the API version path (`/api/v1` → `/api/v2`).

### 6.3 A2A & MCP conformance suites

We maintain two conformance suites:

- `tests/conformance/a2a/` — black-box tests against a real running runner
  that verify our A2A implementation matches the spec (agent card shape,
  task lifecycle, streaming events).
- `tests/conformance/mcp/` — same for MCP (tool listing, resource access,
  prompt resolution).

These run nightly and on any PR touching `06-protocols/`.

---

## 7. Authorization Tests

A dedicated test category because authz is high-stakes.

### 7.1 The authz test matrix

Generated from a CSV that lists every (role × resource × action) the user
might attempt:

```csv
role,resource,action,workspace_match,mfa,expected
viewer,agent,agent:read,yes,no,allow
viewer,agent,agent:write,yes,no,deny
viewer,agent,agent:read,no,no,deny             # cross-workspace
admin,credential,credential:export,yes,no,deny  # ABAC: needs MFA
admin,credential,credential:export,yes,yes,allow
... (full matrix)
```

A test parametrized by row in this CSV asserts the engine returns the
expected decision. Any change to defaults requires updating the CSV —
which goes through code review.

### 7.2 Tenant-isolation test class (Q21-bis [DECIDED])

The schema-per-tenant + RLS defense-in-depth model deserves a dedicated
test class. **Two independent assertions per test**: (1) without
`search_path` set, the query must fail to even resolve the table; (2) with
the wrong `search_path` set, the RLS policy must reject the row even if
the table resolves.

```python
"""
Integration tests for schema-per-tenant isolation.
==================================================
Section: tenant data isolation (Q21-bis)
Strategy: spin up a real Postgres via testcontainers, provision two
workspaces (ws_A and ws_B), seed each with one agent, assert no leak
in either direction.
"""

@pytest.mark.integration
class TestTenantIsolation:
    @pytest.fixture
    async def two_workspaces(self, postgres_container, persistence_engine):
        """Create ws_A and ws_B, each with their own schema and one agent."""
        ws_a = await provision_workspace(persistence_engine, name="A")
        ws_b = await provision_workspace(persistence_engine, name="B")
        agent_a = await seed_agent(persistence_engine, ws_a, name="agent_in_A")
        agent_b = await seed_agent(persistence_engine, ws_b, name="agent_in_B")
        return ws_a, ws_b, agent_a, agent_b

    async def test_no_search_path_means_no_visibility(
        self, persistence_engine, two_workspaces
    ):
        """
        Without SET search_path, even SELECTing from `agents` raises
        UndefinedTable — the relation lives only in ws_<id> schemas.
        """
        ws_a, ws_b, _, _ = two_workspaces
        async with persistence_engine.connect() as conn:
            # Explicitly clear search_path to public-only
            await conn.execute(text("SET search_path = public"))
            with pytest.raises(ProgrammingError, match="relation .* does not exist"):
                await conn.execute(text("SELECT * FROM agents"))

    async def test_correct_search_path_returns_only_own_tenant_rows(
        self, persistence_engine, two_workspaces
    ):
        """
        With SET search_path = ws_A, public, only ws_A's agents are visible.
        ws_B's agent is invisible (schema isolation).
        """
        ws_a, ws_b, agent_a, agent_b = two_workspaces
        async with persistence_engine.connect() as conn:
            await conn.execute(text(f'SET search_path = "ws_{ws_a.safe_id}", public'))
            rows = (await conn.execute(text("SELECT id FROM agents"))).all()
            ids = {r.id for r in rows}
            assert agent_a.id in ids
            assert agent_b.id not in ids

    async def test_rls_blocks_wrong_workspace_id_even_within_schema(
        self, persistence_engine, two_workspaces
    ):
        """
        Defense-in-depth: even if a bug forces the wrong workspace_id setting
        while pointing at the right schema, RLS rejects rows.
        """
        ws_a, ws_b, agent_a, _ = two_workspaces
        async with persistence_engine.connect() as conn:
            await conn.execute(text(f'SET search_path = "ws_{ws_a.safe_id}", public'))
            # Pretend a bug: set the workspace context to ws_B even though
            # search_path points at ws_A.
            await conn.execute(
                text("SET app.current_workspace_id = :ws"),
                {"ws": str(ws_b.id)},
            )
            rows = (await conn.execute(text("SELECT id FROM agents"))).all()
            assert rows == []  # RLS rejected ws_A's rows under ws_B context

    async def test_drop_schema_purges_all_tenant_data(
        self, persistence_engine, two_workspaces
    ):
        """
        Tenant offboarding (GDPR purge) atomically removes every byte.
        """
        ws_a, _, agent_a, _ = two_workspaces
        async with persistence_engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "ws_{ws_a.safe_id}" CASCADE'))
        async with persistence_engine.connect() as conn:
            with pytest.raises(ProgrammingError, match="schema .* does not exist"):
                await conn.execute(
                    text(f'SET search_path = "ws_{ws_a.safe_id}", public'))
                await conn.execute(text("SELECT * FROM agents"))

    async def test_cross_tenant_acl_grant_does_not_leak_data(
        self, authorizer, two_workspaces
    ):
        """
        Even if an admin in ws_A tries to grant a ws_B user access to a
        ws_A agent via ACL, the schema layer would refuse to load the
        ws_A row when the ws_B user's session sets search_path to ws_B.
        Authz alone cannot create a leak path.
        """
        ws_a, ws_b, agent_a, _ = two_workspaces
        # This grant succeeds at the authz layer:
        await authorizer.acl.grant(
            workspace_id=ws_a.id,
            subject_kind="user",
            subject_id=ws_b.member_user_id,
            resource_type="agent",
            resource_id=str(agent_a.id),
            action="agent:read",
            effect="allow",
            reason="cross-tenant-test",
            created_by=ws_a.owner_id,
        )
        # …but loading the agent under the ws_B user's tenant context fails
        # because their search_path is ws_B and ws_A's schema is invisible.
        with pytest.raises(AgentNotFoundError):
            async with simulate_user_session(ws_b.member_user_id):
                await agent_repo.get(agent_a.id)
```

The test class above is **mandatory** — it lives in
`packages/persistence/tests/integration/test_tenant_isolation.py`. CI
gates the merge if any case fails. New tenant tables added later must
extend this suite (a parametrize decorator iterates all known
tenant-scoped tables).

### 7.3 Negative tests for ACL precedence

```python
class TestAclPrecedence:
    async def test_acl_deny_overrides_role_allow(self, authorizer):
        # Developer role allows agent:write; ACL denies for this user on agent A
        await authorizer.acl.grant(subject="user:U", resource="agent:A",
                                   action="agent:write", effect="deny", reason="t")
        decision = await authorizer.check(subj_dev, res_a, "agent:write")
        assert decision.allowed is False
        assert "ACL" in decision.reason

    async def test_acl_allow_skips_abac(self, authorizer, frozen_clock):
        # ABAC rule "no exports outside business hours" is active
        frozen_clock.set_time("Sunday 03:00")
        await authorizer.acl.grant(subject="user:U", resource="credential:C",
                                   action="credential:export", effect="allow",
                                   reason="incident")
        decision = await authorizer.check(subj_dev, res_c, "credential:export")
        assert decision.allowed is True
```

---

## 8. Performance & Load Tests

Run nightly, not per-PR.

### 8.1 Targets

| Endpoint | p99 target | Tool |
|---|---|---|
| `POST /v1/chat/completions` (cached agent) | < 500ms (excluding LLM call) | locust |
| `GET /api/v1/agents` (50 agents) | < 100ms | locust |
| `authorizer.check()` | < 5ms | pytest-benchmark |
| Codegen for medium fixture | < 2s | pytest-benchmark |
| Compiler validation for medium fixture | < 200ms | pytest-benchmark |

### 8.2 Profiling

`pyinstrument` is wired into the runner under `?_profile=1` query param
(admin-only). Profiles are saved to the object store with TTL for later
review.

---

## 9. End-to-End Tests

E2E is reserved for **journeys that cross the entire stack**. Five
priority journeys for v1:

1. **Sign up → create workspace → invite a member → that member logs in**.
2. **Build a hello-world agent visually → save → publish → deploy → call
   from /v1/chat/completions**.
3. **Add a credential → use it in an agent → bootstrap endpoint returns
   it → agent runs successfully**.
4. **Deploy a HITL agent → trigger checkpoint → approve in UI → resume**.
5. **Hit budget limit → call is blocked → admin raises budget → call
   succeeds**.

Implemented in `tests/e2e/` with Playwright (TypeScript). They run against
a `local-dev` profile compose stack spun up by the test runner.

---

## 10. CI/CD Pipeline

```yaml
# .github/workflows/ci.yml (concept)
name: CI
on: [push, pull_request]
jobs:
  lint-and-types:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv sync
      - run: uv run ruff check
      - run: uv run ruff format --check
      - run: uv run mypy packages services

  unit:
    needs: lint-and-types
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv sync
      - run: uv run pytest -m "not integration and not e2e" --cov

  integration:
    needs: unit
    runs-on: ubuntu-latest
    services: { docker: { image: docker:dind } }
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv sync
      - run: uv run pytest -m integration

  conformance:
    needs: unit
    runs-on: ubuntu-latest
    if: contains(github.event.pull_request.changed_files, '06-protocols/')
    steps:
      - run: uv run pytest tests/conformance

  e2e:
    needs: integration
    runs-on: ubuntu-latest
    if: github.event_name == 'pull_request' && github.base_ref == 'main'
    steps:
      - run: docker compose -f infra/compose/local-dev/docker-compose.yml up -d
      - run: cd tests/e2e && npm ci && npx playwright test
```

### 10.1 Branch-protection rules

- `main`: lint, types, unit, integration must all pass.
- A "perf" GitHub Action runs nightly on `main` and posts results to a
  Slack channel.
- Mutation testing weekly on `authz/`, `compiler/`, `codegen/`.

### 10.2 Required reviews

- `09-security.md` matters: any change to `authz/` or `auth/` requires
  review by a designated security reviewer in addition to the standard
  reviewer.
- Any change to `casbin.conf` triggers an explicit "policy change"
  PR-template prompt.

---

## 11. The Studio "Test Agent" Feature

Per the user's requirement: *"the user must be able to test the agent
every time they make a change."*

### 11.1 Built-in test panel

Every agent in Studio has a "Test" tab with:
- A chat-style UI to send messages.
- A side panel showing the live trace, node-by-node, with timing.
- A "step" mode that pauses at each node so the user can inspect state.
- Variable-injection: pre-fill credentials/inputs without saving them.

### 11.2 Saved test cases

Users can save inputs as test cases:

```yaml
# part of agent.yaml
test_cases:
  - id: tc_basic_billing
    name: "Basic billing question"
    input:
      messages:
        - role: user
          content: "Why was I charged twice?"
    expected:
      contains: "billing"
      max_cost_usd: 0.05
      max_duration_ms: 5000
```

A "Run all tests" button runs them all and shows pass/fail. CI for the
exported code emits the same tests as `pytest`.

### 11.3 Replay from production

A user with `audit:read` can right-click a production invocation in the
trace explorer → "Replay in Studio". The chat I/O is loaded into the test
panel for debugging.

`★ Insight ─────────────────────────────────────`
"Replay from production" is the highest-leverage debugging feature for
agentic systems. Most bugs are model-output sensitive — they only happen
with specific phrasings. By making it one click to copy a real session
into the test sandbox (with PII redacted), we turn long-tail bugs into
reproducible ones. The implementation is straightforward because the
dataset capture pipeline (§8 of `10-observability-and-budget.md`) already
stores the full chat I/O; we just expose a "replay" endpoint.
`─────────────────────────────────────────────────`

---

## 12. Coverage Goals

| Package | Line | Branch |
|---|---|---|
| `authz` | 95% | 90% |
| `compiler` | 90% | 85% |
| `codegen` | 85% (excluding templates) | 75% |
| `runner_core` | 85% | 75% |
| `auth` | 95% | 90% |
| `credentials` | 90% | 80% |
| All others | 80% | 70% |

CI fails if coverage drops below the package's threshold. Coverage is
tracked over time; a decrease that's > 1% triggers a review.

---

## 13. What "Done" Means for a PR

```
A PR is done when:
  ✅ Lint + format clean (`ruff check` and `ruff format --check`)
  ✅ Type-check clean (`mypy --strict` on touched packages)
  ✅ All unit tests pass
  ✅ All integration tests for affected packages pass
  ✅ Coverage for touched packages ≥ threshold
  ✅ Any new public API has a docstring per CODING_STANDARD §4
  ✅ Any non-obvious decision has a `DESIGN:` block
  ✅ Any new exception is under the `BuilderError` hierarchy
  ✅ Any change to default RBAC/ABAC has the security reviewer's approval
  ✅ Any change to a YAML schema bumps `apiVersion` if breaking
  ✅ Any change to a NATS contract bumps the schema version
  ✅ Conformance tests pass if `06-protocols/` was touched
  ✅ The PR description includes the user-visible changelog entry
```
