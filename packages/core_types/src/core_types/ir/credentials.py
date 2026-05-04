"""core_types.ir.credentials — Credential reference types for the IR.

Credential references appear in the IR when a node (LLM, HTTP call, etc.)
needs an API key or OAuth token. The IR stores only references — never the
actual secret values. The compiler resolves references to vault paths at
compile time; the runner resolves vault paths to actual values at execution
time via the secrets store.

DESIGN: two-stage resolution
    Stage 1 (compile time): ``IRCredentialRef`` (logical name) → ``ResolvedCredential``
    (vault path + optional env var). This is stored in the IR snapshot.
    Stage 2 (run time): vault path → actual secret value fetched by the runner
    from the secrets store. The actual value NEVER appears in the IR.
    ✅ IR snapshots are safe to store in the database — no secrets in plaintext.
    ✅ Credential rotation only requires re-reading from the vault; no recompilation.
    ❌ Requires two round-trips (compile + run) for any credential-using node.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class IRCredentialRef:
    """Reference to a credential by logical name.

    Appears in nodes (e.g., ``IRLlmNode.credential_ref``) during and after
    compilation. The compiler resolves these to ``ResolvedCredential`` and
    replaces them in the final IR. An unresolved ref in the final IR is a
    compile error.

    Attributes:
        name: Logical name as declared in the agent YAML
            (e.g., ``"openai-prod-key"``).
        kind: Credential type — one of ``"api_key"``, ``"oauth2_client"``,
            ``"basic"``, or ``"custom"``. Used to select the vault path
            schema and runtime fetch strategy.

    Example::

        ref = IRCredentialRef(name="openai-prod-key", kind="api_key")
    """

    name: str
    kind: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedCredential:
    """A credential ref with the vault path resolved — but NOT the secret value.

    Produced by the compiler's ``ResolveCredentialsPhase`` from an
    ``IRCredentialRef`` and the workspace's credential metadata. The vault
    path is safe to store (it is not a secret); the actual secret is only
    fetched at run time.

    Attributes:
        name: The logical credential name (from the original ``IRCredentialRef``).
        kind: Credential type (same as ``IRCredentialRef.kind``).
        vault_path: Path in the secrets store
            (e.g., ``"secret/ws_abc123/creds/my-api-key"``).
        env_var_name: Optional environment variable name for the self-hosted
            deployment mode where secrets are provided via env rather than
            vault (e.g., ``"OPENAI_API_KEY"``). ``None`` in SaaS deployments.

    Example::

        resolved = ResolvedCredential(
            name="openai-prod-key",
            kind="api_key",
            vault_path="secret/ws_01ABC/creds/openai-prod-key",
            env_var_name="OPENAI_API_KEY",
        )
    """

    name: str
    kind: str
    vault_path: str
    env_var_name: str | None = None
