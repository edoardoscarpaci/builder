# ── Builder Monorepo Makefile ─────────────────────────────────────────────────
#
# All Python tool invocations use `uv run` to ensure the workspace
# virtual environment is active and the correct tool versions are used.
#
# Usage:  make <target>
#         make help       (default — lists all targets)

.DEFAULT_GOAL := help

# ── Variables ─────────────────────────────────────────────────────────────────

# Default pytest arguments — can be overridden: make test PYTEST_ARGS="-x -v"
PYTEST_ARGS ?=

# ── Phony targets — not file-backed ──────────────────────────────────────────
.PHONY: help bootstrap lint format types test test-integration test-e2e \
        clean up down

# ── help ──────────────────────────────────────────────────────────────────────
help: ## Show this help message (default target)
	@echo "Builder Monorepo — available targets:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'
	@echo ""

# ── bootstrap ─────────────────────────────────────────────────────────────────
bootstrap: ## Install workspace deps and pre-commit hooks (idempotent)
	# --all-packages installs every workspace member (packages/*, services/*) as editable.
	# Without this flag, uv sync only installs the root virtual env without member packages.
	uv sync --all-packages
	uv run pre-commit install

# ── lint ──────────────────────────────────────────────────────────────────────
lint: ## Run ruff linter across the whole workspace
	uv run ruff check .

# ── format ────────────────────────────────────────────────────────────────────
format: ## Run ruff formatter across the whole workspace
	uv run ruff format .

# ── types ─────────────────────────────────────────────────────────────────────
types: ## Run mypy type checker across the whole workspace
	uv run mypy packages/ services/

# ── test ──────────────────────────────────────────────────────────────────────
test: ## Run unit tests (excludes integration, e2e, golden, slow)
	# Run from root so pytest.ini_options in pyproject.toml are picked up.
	uv run pytest -m "not integration and not e2e and not golden and not slow" \
		$(PYTEST_ARGS) packages/ services/

# ── test-integration ──────────────────────────────────────────────────────────
test-integration: ## Run integration tests (requires Docker)
	uv run pytest -m integration $(PYTEST_ARGS)

# ── test-e2e ──────────────────────────────────────────────────────────────────
test-e2e: ## Run end-to-end tests (requires full stack via make up)
	uv run pytest -m e2e $(PYTEST_ARGS)

# ── clean ─────────────────────────────────────────────────────────────────────
clean: ## Remove all build artifacts, caches, and generated files
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type f -name "*.pyo" -delete 2>/dev/null || true
	rm -rf dist/ build/ .coverage htmlcov/

# ── up ────────────────────────────────────────────────────────────────────────
up: ## Start the local-dev Docker Compose stack
	docker compose up -d

# ── down ──────────────────────────────────────────────────────────────────────
down: ## Stop the local-dev Docker Compose stack
	docker compose down
