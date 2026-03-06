FROM python:3.11-slim AS builder

WORKDIR /build

# Install build-time dependencies and Python packages
COPY src/backend /build/backend
RUN pip install --no-cache-dir --prefix=/install \
    anthropic openai websockets 2>/dev/null || true

# ─── Runtime stage ───────────────────────────────────────────────────────────

FROM python:3.11-slim

# Install only runtime system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    tmux \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy installed Python packages from builder
COPY --from=builder /install /usr/local

# Copy the backend code and UI assets
COPY src/backend /app/backend
COPY src/ui /app/ui

# Set up environment variables
ENV PYTHONUNBUFFERED=1
ENV ITX_RESULTS_ROOT=/app/results
ENV PYTHONPATH=/app

# Health check using the /health endpoint
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8765/health || exit 1

# Expose the UI server port
EXPOSE 8765

# Start script
COPY start.sh /app/start.sh
RUN chmod +x /app/start.sh

CMD ["/app/start.sh"]
