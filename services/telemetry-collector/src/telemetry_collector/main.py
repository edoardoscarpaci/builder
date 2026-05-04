"""telemetry-collector service entry point.

Provides /health, /readyz, and /version endpoints.
Business logic is implemented in subsequent phases.
"""

from __future__ import annotations

import importlib.metadata

from fastapi import FastAPI

app = FastAPI(title="telemetry-collector")

# importlib.metadata.version() reads the version from the installed package
# metadata — stays in sync with pyproject.toml automatically.
_VERSION = importlib.metadata.version("telemetry-collector")


@app.get("/health")
async def health() -> dict[str, str]:
    """Return service health status.

    Returns:
        dict with "status": "ok" when the service is alive.
    """
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict[str, bool]:
    """Return service readiness status.

    Returns:
        dict with "ready": True when the service can handle requests.
    """
    return {"ready": True}


@app.get("/version")
async def version() -> dict[str, str]:
    """Return service version.

    Returns:
        dict with "version" matching the installed package version.
    """
    return {"version": _VERSION}
