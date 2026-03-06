#!/usr/bin/env bash
# run-benchmark-ci.sh - Start a Rebench benchmark run and poll for completion.
#
# Usage:
#   ./scripts/run-benchmark-ci.sh \
#     --model o3-mini \
#     --suite default \
#     --workers 8 \
#     --timeout 3600 \
#     --min-pass-rate 50 \
#     --output-dir ./benchmark-results

set -euo pipefail

# ─── Defaults ────────────────────────────────────────────────────────────────

MODEL="o3-mini"
SUITE="default"
WORKERS="8"
TIMEOUT="3600"
MIN_PASS_RATE="0"
OUTPUT_DIR="./benchmark-results"
API_URL="${REBENCH_API_URL:-http://localhost:8765}"
POLL_INTERVAL=10

# ─── Argument parsing ────────────────────────────────────────────────────────

usage() {
    cat <<USAGE
Usage: $(basename "$0") [OPTIONS]

Options:
  --model MODEL           Model to benchmark (default: o3-mini)
  --suite SUITE           Benchmark suite name (default: default)
  --workers N             Number of parallel workers (default: 8)
  --timeout SECONDS       Maximum time to wait for completion (default: 3600)
  --min-pass-rate RATE    Minimum pass rate 0-100 (default: 0, no threshold)
  --output-dir DIR        Directory for results output (default: ./benchmark-results)
  --api-url URL           Rebench API base URL (default: http://localhost:8765)
  -h, --help              Show this help message
USAGE
    exit 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --model)       MODEL="$2"; shift 2 ;;
        --suite)       SUITE="$2"; shift 2 ;;
        --workers)     WORKERS="$2"; shift 2 ;;
        --timeout)     TIMEOUT="$2"; shift 2 ;;
        --min-pass-rate) MIN_PASS_RATE="$2"; shift 2 ;;
        --output-dir)  OUTPUT_DIR="$2"; shift 2 ;;
        --api-url)     API_URL="$2"; shift 2 ;;
        -h|--help)     usage ;;
        *)             echo "Unknown option: $1" >&2; exit 1 ;;
    esac
done

# ─── Validate inputs ─────────────────────────────────────────────────────────

if ! [[ "$WORKERS" =~ ^[0-9]+$ ]]; then
    echo "ERROR: --workers must be a positive integer, got: $WORKERS" >&2
    exit 1
fi

if ! [[ "$TIMEOUT" =~ ^[0-9]+$ ]]; then
    echo "ERROR: --timeout must be a positive integer, got: $TIMEOUT" >&2
    exit 1
fi

if ! [[ "$MIN_PASS_RATE" =~ ^[0-9]+$ ]] || [ "$MIN_PASS_RATE" -gt 100 ]; then
    echo "ERROR: --min-pass-rate must be 0-100, got: $MIN_PASS_RATE" >&2
    exit 1
fi

# ─── Setup output directory ──────────────────────────────────────────────────

mkdir -p "$OUTPUT_DIR"

RUN_ID="ci-${SUITE}-${MODEL}-$(date +%Y%m%d-%H%M%S)"
RESULTS_FILE="${OUTPUT_DIR}/results.json"
SUMMARY_FILE="${OUTPUT_DIR}/summary.md"
LOG_FILE="${OUTPUT_DIR}/benchmark.log"

# ─── Helper functions ─────────────────────────────────────────────────────────

log() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo "$msg"
    echo "$msg" >> "$LOG_FILE"
}

api_get() {
    curl -fsS --max-time 10 "${API_URL}$1" 2>/dev/null
}

api_post() {
    curl -fsS --max-time 10 -X POST \
        -H "Content-Type: application/json" \
        -d "$2" \
        "${API_URL}$1" 2>/dev/null
}

# ─── Start the benchmark run ─────────────────────────────────────────────────

log "Starting benchmark run"
log "  Run ID:    $RUN_ID"
log "  Model:     $MODEL"
log "  Suite:     $SUITE"
log "  Workers:   $WORKERS"
log "  Timeout:   ${TIMEOUT}s"
log "  Min pass:  ${MIN_PASS_RATE}%"
log "  API URL:   $API_URL"
log ""

start_payload=$(cat <<JSON
{
  "run_id": "$RUN_ID",
  "model": "$MODEL",
  "workers": $WORKERS
}
JSON
)

start_response=$(api_post "/api/run/start" "$start_payload") || {
    log "ERROR: Failed to start benchmark run."
    log "Response: $start_response"
    echo "# Benchmark Failed" > "$SUMMARY_FILE"
    echo "" >> "$SUMMARY_FILE"
    echo "Could not start benchmark run. The API returned an error." >> "$SUMMARY_FILE"
    exit 1
}

start_status=$(echo "$start_response" | python3 -c "import json,sys; print(json.load(sys.stdin).get('status','unknown'))" 2>/dev/null || echo "unknown")

if [ "$start_status" != "ok" ]; then
    log "ERROR: Run start returned status: $start_status"
    log "Full response: $start_response"
    echo "# Benchmark Failed" > "$SUMMARY_FILE"
    echo "" >> "$SUMMARY_FILE"
    echo "Run start returned unexpected status: \`$start_status\`" >> "$SUMMARY_FILE"
    exit 1
fi

log "Run started successfully (status: $start_status)"

# ─── Poll for completion ──────────────────────────────────────────────────────

elapsed=0

log "Polling for completion every ${POLL_INTERVAL}s..."

while [ "$elapsed" -lt "$TIMEOUT" ]; do
    run_response=$(api_get "/api/run?id=${RUN_ID}") || {
        log "  Warning: Failed to fetch run status (elapsed: ${elapsed}s)"
        sleep "$POLL_INTERVAL"
        elapsed=$((elapsed + POLL_INTERVAL))
        continue
    }

    run_status=$(echo "$run_response" | python3 -c "
import json, sys
data = json.load(sys.stdin)
run = data.get('run', {})
print(run.get('status', 'unknown'))
" 2>/dev/null || echo "unknown")

    log "  Status: $run_status (elapsed: ${elapsed}s)"

    case "$run_status" in
        completed|done|finished|passed|failed)
            log "Run finished with status: $run_status"
            echo "$run_response" > "$RESULTS_FILE"
            break
            ;;
        error|crashed)
            log "ERROR: Run terminated with status: $run_status"
            echo "$run_response" > "$RESULTS_FILE"
            break
            ;;
    esac

    sleep "$POLL_INTERVAL"
    elapsed=$((elapsed + POLL_INTERVAL))
done

if [ "$elapsed" -ge "$TIMEOUT" ]; then
    log "ERROR: Benchmark timed out after ${TIMEOUT}s"
    echo "# Benchmark Timed Out" > "$SUMMARY_FILE"
    echo "" >> "$SUMMARY_FILE"
    echo "The benchmark did not complete within the ${TIMEOUT}s timeout." >> "$SUMMARY_FILE"
    exit 1
fi

# ─── Extract results ──────────────────────────────────────────────────────────

if [ ! -f "$RESULTS_FILE" ]; then
    # Fetch final results if we don't have them
    api_get "/api/run?id=${RUN_ID}" > "$RESULTS_FILE" 2>/dev/null || true
fi

# Parse results using Python for robustness.
# SECURITY: pass the file path via sys.argv, never via shell interpolation.
result_vars=$(python3 -c "
import json, sys, os

filepath = sys.argv[1]
try:
    with open(filepath) as f:
        data = json.load(f)
except (FileNotFoundError, json.JSONDecodeError):
    data = {}

run = data.get('run', {})
status = run.get('status', 'unknown')
total = int(run.get('raw_total_rows', 0))
failed = int(run.get('raw_failed_rows', 0))
passed = total - failed
pass_rate = (passed / total * 100) if total > 0 else 0.0
model = run.get('model', 'unknown')

# Sanitize all values to prevent injection: only allow alphanumeric, dash, dot, underscore
import re
def safe(v):
    return re.sub(r'[^a-zA-Z0-9._-]', '', str(v))

print(f'RESULT_STATUS={safe(status)}')
print(f'RESULT_TOTAL={int(total)}')
print(f'RESULT_PASSED={int(passed)}')
print(f'RESULT_FAILED={int(failed)}')
print(f'RESULT_PASS_RATE={pass_rate:.1f}')
print(f'RESULT_MODEL={safe(model)}')
" "$RESULTS_FILE" 2>/dev/null) || result_vars=""

if [ -n "$result_vars" ]; then
    # Safe to source: values are sanitized by the Python script above
    eval "$result_vars"
else
    RESULT_STATUS="unknown"
    RESULT_TOTAL=0
    RESULT_PASSED=0
    RESULT_FAILED=0
    RESULT_PASS_RATE="0.0"
    RESULT_MODEL="$MODEL"
fi

# ─── Print summary table ─────────────────────────────────────────────────────

divider="+-----------------------+----------------------+"

log ""
log "$divider"
log "| Benchmark Results                            |"
log "$divider"
printf "| %-21s | %-20s |\n" "Run ID"       "$RUN_ID"       | tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Model"        "$RESULT_MODEL" | tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Suite"         "$SUITE"       | tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Status"       "$RESULT_STATUS"| tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Total tasks"  "$RESULT_TOTAL" | tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Passed"       "$RESULT_PASSED"| tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Failed"       "$RESULT_FAILED"| tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Pass rate"    "${RESULT_PASS_RATE}%"  | tee -a "$LOG_FILE"
printf "| %-21s | %-20s |\n" "Min threshold" "${MIN_PASS_RATE}%"   | tee -a "$LOG_FILE"
log "$divider"
log ""

# ─── Generate Markdown summary ────────────────────────────────────────────────

cat > "$SUMMARY_FILE" <<MD
### Results for \`$RUN_ID\`

| Metric | Value |
|--------|-------|
| Model | \`$RESULT_MODEL\` |
| Suite | \`$SUITE\` |
| Workers | $WORKERS |
| Status | $RESULT_STATUS |
| Total tasks | $RESULT_TOTAL |
| Passed | $RESULT_PASSED |
| Failed | $RESULT_FAILED |
| **Pass rate** | **${RESULT_PASS_RATE}%** |
| Threshold | ${MIN_PASS_RATE}% |
MD

# ─── Check pass rate threshold ────────────────────────────────────────────────

if [ "$MIN_PASS_RATE" -gt 0 ]; then
    # Use Python for floating-point comparison
    threshold_met=$(python3 -c "
import sys
pass_rate = float(sys.argv[1])
threshold = float(sys.argv[2])
print('yes' if pass_rate >= threshold else 'no')
" "$RESULT_PASS_RATE" "$MIN_PASS_RATE" 2>/dev/null || echo "no")

    if [ "$threshold_met" = "no" ]; then
        log "FAIL: Pass rate ${RESULT_PASS_RATE}% is below minimum threshold of ${MIN_PASS_RATE}%"
        echo "" >> "$SUMMARY_FILE"
        echo "> **FAILED**: Pass rate ${RESULT_PASS_RATE}% is below the minimum threshold of ${MIN_PASS_RATE}%." >> "$SUMMARY_FILE"
        exit 1
    else
        log "PASS: Pass rate ${RESULT_PASS_RATE}% meets minimum threshold of ${MIN_PASS_RATE}%"
        echo "" >> "$SUMMARY_FILE"
        echo "> **PASSED**: Pass rate ${RESULT_PASS_RATE}% meets the minimum threshold of ${MIN_PASS_RATE}%." >> "$SUMMARY_FILE"
    fi
fi

# ─── Check for error/crash status ─────────────────────────────────────────────

case "$RESULT_STATUS" in
    error|crashed)
        log "FAIL: Run ended with status: $RESULT_STATUS"
        exit 1
        ;;
esac

log "Benchmark completed successfully."
exit 0
