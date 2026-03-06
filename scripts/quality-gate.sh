#!/usr/bin/env bash
# CI/CD quality gate for Rebench Studio
# Usage: scripts/quality-gate.sh <SERVER_URL> [RUN_ID]
#   SERVER_URL: Base URL of the Rebench server (e.g., http://localhost:8765)
#   RUN_ID:     Optional run ID to check (default: empty)
set -euo pipefail

SERVER="${1:-http://localhost:8765}"
RUN_ID="${2:-}"

echo "=== Rebench Quality Gate ==="
echo "Server: $SERVER"

# Safely escape run_id for JSON using python
SAFE_BODY=$(python3 -c "import json,sys; print(json.dumps({'run_id': sys.argv[1]}))" "$RUN_ID")

# Call quality gate API
RESPONSE=$(curl -s -X POST "$SERVER/api/analysis/quality-gate" \
  -H "Content-Type: application/json" \
  -d "$SAFE_BODY")

STATUS=$(echo "$RESPONSE" | python3 -c "import sys,json; print(json.load(sys.stdin).get('summary','UNKNOWN'))" 2>/dev/null || echo "ERROR")

echo "Result: $STATUS"

if [ "$STATUS" = "PASS" ]; then
  echo "Quality gate PASSED"
  exit 0
elif [ "$STATUS" = "FAIL" ]; then
  echo "Quality gate FAILED"
  echo "$RESPONSE" | python3 -c "
import sys, json
data = json.load(sys.stdin)
for check in data.get('checks', []):
    icon = 'PASS' if check['passed'] else 'FAIL'
    print(f'  [{icon}] {check[\"name\"]}: {check[\"message\"]}')
" 2>/dev/null
  exit 1
else
  echo "Error: Could not determine quality gate status"
  echo "$RESPONSE"
  exit 2
fi
