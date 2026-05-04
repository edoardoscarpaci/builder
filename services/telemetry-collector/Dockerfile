# ── Stage 1: builder ─────────────────────────────────────────────────────────
# Install dependencies using uv for speed; produce a fully installed site-packages.
FROM python:3.12-slim AS builder
WORKDIR /app
RUN pip install uv
COPY pyproject.toml .
COPY src/ src/
RUN uv pip install --system .

# ── Stage 2: runtime ─────────────────────────────────────────────────────────
# Copy only the installed artifacts — no build tools in the final image.
# Running as a non-root user (appuser) reduces the blast radius of container escapes.
FROM python:3.12-slim AS runtime
WORKDIR /app
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /app/src /app/src
USER appuser
ENV SERVICE_PORT=8000
EXPOSE ${SERVICE_PORT}
CMD ["uvicorn", "telemetry_collector.main:app", "--host", "0.0.0.0", "--port", "8000"]
