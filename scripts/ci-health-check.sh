#!/usr/bin/env bash
# ci-health-check.sh - Poll the Rebench Studio server until it responds healthy.
# Usage: ./scripts/ci-health-check.sh [URL] [TIMEOUT_SECONDS]
#
# Polls the /health endpoint every 2 seconds. Exits 0 on success, 1 on timeout.

set -euo pipefail

HEALTH_URL="${1:-http://localhost:8765/health}"
TIMEOUT="${2:-60}"
INTERVAL=2

start_time=$(date +%s)

printf "Waiting for server at %s (timeout: %ds) " "$HEALTH_URL" "$TIMEOUT"

while true; do
    now=$(date +%s)
    elapsed=$((now - start_time))

    if [ "$elapsed" -ge "$TIMEOUT" ]; then
        break
    fi

    if curl -fsS --max-time 2 "$HEALTH_URL" > /dev/null 2>&1; then
        printf "\nServer is healthy after %ds.\n" "$elapsed"
        exit 0
    fi

    printf "."
    sleep "$INTERVAL"
done

elapsed=$(( $(date +%s) - start_time ))
printf "\nERROR: Server did not become healthy within %ds (actual: %ds).\n" "$TIMEOUT" "$elapsed" >&2

# Print last attempt's response for debugging
echo "Last health check response:" >&2
curl -sS --max-time 5 "$HEALTH_URL" >&2 || echo "(no response)" >&2

exit 1
