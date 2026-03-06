# Agent Plan 09 — Deploy Dashboard

**Priority:** 9 / 10
**Investigator:** CI #9 — The DevOps Sentinel
**Estimated Complexity:** Medium
**Files to Create:** `src/backend/deploy_status.py`
**Files to Modify:** `start.sh`, `start-studio.sh`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `src/backend/rebench_ui_server.py`, `scripts/ci-health-check.sh`, `scripts/run-benchmark-ci.sh`, `.github/workflows/rebench-benchmark.yml`, `.github/workflows/docker-build-test.yml`

---

## Mission

Fix critical DevOps bugs (broken graceful shutdown, shell injection in CI), optimize Docker builds, and add a deployment readiness dashboard that answers "is my environment correct?" at container startup.

---

## Context & Motivation

### Critical Bugs Found by CI #9
1. **Missing `exec`** in `start.sh` — graceful shutdown broken (SIGTERM goes to bash, not Python)
2. **Shell injection via `eval`** in CI script — external JSON parsed as shell code
3. **Unquoted `$INSTALL_CMD`** — word-splitting on spaces
4. Docker image built twice in CI (wasted minutes)
5. `uv` installed but never used (25MB waste)
6. Dependencies not pinned
7. HEALTHCHECK uses wrong endpoint

---

## Implementation Plan

### Step 1: Fix Graceful Shutdown (CRITICAL)

**In `start.sh`, add `exec` before the Python process:**

```bash
# BEFORE:
# python3 /app/backend/rebench_ui_server.py "$@"

# AFTER:
exec python3 /app/backend/rebench_ui_server.py "$@"
```

This ensures Docker SIGTERM reaches the Python process directly. Combined with the server's existing signal handler, this enables graceful shutdown within `stop_grace_period`.

### Step 2: Fix `$INSTALL_CMD` Word-Splitting

**In `start.sh`, fix the install command execution:**

```bash
# BEFORE:
# (cd /app/target && $INSTALL_CMD)

# AFTER:
if [ -n "$INSTALL_CMD" ]; then
    echo "Running install command..."
    (cd /app/target && bash -c "$INSTALL_CMD")
fi
```

### Step 3: Fix Shell Injection in CI Script (CRITICAL)

**In `scripts/run-benchmark-ci.sh`, replace the `eval` pattern:**

```bash
# BEFORE (DANGEROUS):
# eval "$(python3 -c "
# import json
# data = json.load(open('$RESULTS_FILE'))
# print(f'PASS_RATE={data[\"pass_rate\"]}')
# ")"

# AFTER (SAFE):
PASS_RATE=$(python3 -c "
import json, sys
data = json.load(open(sys.argv[1]))
print(data.get('pass_rate', 0))
" "$RESULTS_FILE")

RESOLVED=$(python3 -c "
import json, sys
data = json.load(open(sys.argv[1]))
print(data.get('resolved_count', 0))
" "$RESULTS_FILE")

TOTAL=$(python3 -c "
import json, sys
data = json.load(open(sys.argv[1]))
print(data.get('total_count', 0))
" "$RESULTS_FILE")
```

### Step 4: Fix HEALTHCHECK Endpoint

**In `Dockerfile`:**

```dockerfile
# BEFORE:
# HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
#     CMD curl -sf http://localhost:8765/api/runs || exit 1

# AFTER:
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD curl -sf http://localhost:8765/health || exit 1
```

### Step 5: Optimize Docker Build

**In `Dockerfile`:**

```dockerfile
# Remove unused uv installation
# BEFORE:
# RUN pip install --no-cache-dir uv

# Remove this line entirely — uv is never used (saves 25MB)

# Add build-essential cleanup or use multi-stage:
FROM python:3.12-slim AS builder
RUN apt-get update && apt-get install -y build-essential
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    tmux curl git jq && rm -rf /var/lib/apt/lists/*
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
# ... rest of Dockerfile
```

### Step 6: Fix `.dockerignore`

**In `.dockerignore`, add missing entries:**

```
# Development artifacts
.claude/
.github/
.git/
docs/
plans/
scripts/
*.md
!README.md

# OS artifacts
.DS_Store
*.pyc
__pycache__/

# Large files
*.png
*.svg
*.ico

# Temp
.docker-tmp/
.env.local
```

### Step 7: Fix CI Double-Build

**In `.github/workflows/rebench-benchmark.yml`:**

```yaml
# BEFORE: docker build + docker compose up (builds again)
# AFTER: Build once, use the image in compose

- name: Build Docker image
  run: docker compose build

- name: Start services
  run: docker compose up -d
  # No separate docker build step — compose build is sufficient
```

Same fix in `.github/workflows/docker-build-test.yml`.

### Step 8: Pin GitHub Actions to SHAs

**In both workflow files:**

```yaml
# BEFORE:
# uses: actions/checkout@v4

# AFTER:
uses: actions/checkout@b4ffde65f46336ab88eb53be808477a3936bae11 # v4.1.7
```

### Step 9: Fix `start-studio.sh` Hardcoded URL

**In `start-studio.sh`:**

```bash
# BEFORE:
# APP_URL="http://localhost:8765"

# AFTER:
REBENCH_PORT="${REBENCH_PORT:-8765}"
APP_URL="http://localhost:${REBENCH_PORT}"
```

### Step 10: Fix `.env` Shadowing

**In `start-studio.sh`, modify `ensure_env_file()`:**

```bash
ensure_env_file() {
    if [ -f ".env" ]; then
        return  # Don't overwrite existing .env
    fi

    echo "Creating .env file..."

    # Carry over shell environment if set
    cat > .env <<EOF
# Rebench Studio Configuration
# Set your API keys here or export them in your shell
OPENAI_API_KEY=${OPENAI_API_KEY:-}
ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}
EOF

    echo "Created .env — edit it to add your API keys if not already exported"
}
```

### Step 11: Create Deploy Status Module

**New file: `src/backend/deploy_status.py`:**

```python
"""Deployment readiness checker — answers 'is my environment correct?'"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

def check_deploy_status(results_root: Path) -> dict:
    """Run all deployment readiness checks. Returns structured report."""
    checks = []

    # 1. Python version
    checks.append({
        "name": "Python Version",
        "status": "ok",
        "value": sys.version.split()[0],
    })

    # 2. Results directory writable
    try:
        test_file = results_root / ".write-test"
        test_file.write_text("ok")
        test_file.unlink()
        checks.append({"name": "Results Directory", "status": "ok", "value": str(results_root)})
    except OSError as e:
        checks.append({"name": "Results Directory", "status": "error", "value": str(e)})

    # 3. tmux available
    tmux_path = shutil.which("tmux")
    if tmux_path:
        try:
            ver = subprocess.run(["tmux", "-V"], capture_output=True, text=True, timeout=5)
            checks.append({"name": "tmux", "status": "ok", "value": ver.stdout.strip()})
        except Exception as e:
            checks.append({"name": "tmux", "status": "warning", "value": str(e)})
    else:
        checks.append({"name": "tmux", "status": "warning", "value": "Not found"})

    # 4. API keys configured (present/absent, never values)
    api_keys = {
        "ANTHROPIC_API_KEY": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "OPENAI_API_KEY": bool(os.environ.get("OPENAI_API_KEY")),
    }
    for key, present in api_keys.items():
        checks.append({
            "name": f"API Key: {key}",
            "status": "ok" if present else "warning",
            "value": "configured" if present else "not set",
        })

    # 5. Docker status (if inside Docker)
    if Path("/.dockerenv").exists():
        checks.append({"name": "Environment", "status": "ok", "value": "Docker container"})
        # Check Docker image info
        image = os.environ.get("REBENCH_DOCKER_IMAGE", "unknown")
        checks.append({"name": "Docker Image", "status": "ok", "value": image})
    else:
        checks.append({"name": "Environment", "status": "ok", "value": "Native"})

    # 6. Git status of agent code
    target = Path(os.environ.get("TARGET_CODEBASE", "/app/target"))
    if target.exists():
        try:
            sha = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=5, cwd=target
            )
            if sha.returncode == 0:
                checks.append({"name": "Agent Code", "status": "ok", "value": f"git:{sha.stdout.strip()}"})
            else:
                checks.append({"name": "Agent Code", "status": "ok", "value": str(target)})
        except Exception:
            checks.append({"name": "Agent Code", "status": "ok", "value": str(target)})
    else:
        checks.append({"name": "Agent Code", "status": "warning", "value": "No target codebase found"})

    # 7. Key Python packages
    key_packages = ["anthropic", "openai", "websockets"]
    for pkg_name in key_packages:
        try:
            mod = __import__(pkg_name)
            ver = getattr(mod, "__version__", "installed")
            checks.append({"name": f"Package: {pkg_name}", "status": "ok", "value": ver})
        except ImportError:
            checks.append({"name": f"Package: {pkg_name}", "status": "info", "value": "not installed"})

    # 8. Disk space
    usage = shutil.disk_usage(results_root)
    free_gb = usage.free / (1024**3)
    status = "ok" if free_gb > 1 else "warning" if free_gb > 0.1 else "error"
    checks.append({"name": "Disk Space", "status": status, "value": f"{free_gb:.1f} GB free"})

    # Overall status
    has_errors = any(c["status"] == "error" for c in checks)
    has_warnings = any(c["status"] == "warning" for c in checks)
    overall = "error" if has_errors else "warning" if has_warnings else "ok"

    return {
        "overall": overall,
        "checks": checks,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def print_deploy_status(status: dict):
    """Print human-readable deployment status to stdout."""
    icons = {"ok": "+", "warning": "!", "error": "X", "info": "i"}

    print("\n" + "=" * 50)
    print("  REBENCH STUDIO — DEPLOYMENT STATUS")
    print("=" * 50)

    for check in status["checks"]:
        icon = icons.get(check["status"], "?")
        print(f"  [{icon}] {check['name']}: {check['value']}")

    overall = status["overall"].upper()
    print("=" * 50)
    print(f"  Overall: {overall}")
    print("=" * 50 + "\n")
```

### Step 12: Wire Deploy Status Into Server

**In `src/backend/rebench_ui_server.py`:**

Add API endpoint:
```python
if path == "/api/deploy-status":
    from deploy_status import check_deploy_status
    status = check_deploy_status(_results_root)
    return self._json(status)
```

Print status at server startup (after the existing banner):
```python
from deploy_status import check_deploy_status, print_deploy_status
status = check_deploy_status(results_root)
print_deploy_status(status)
```

### Step 13: Fix Health Check Elapsed Counter

**In `scripts/ci-health-check.sh`:**

```bash
# BEFORE: elapsed is approximate (ignores curl time)
# AFTER: use actual wall clock
START_TIME=$(date +%s)

while true; do
    CURRENT_TIME=$(date +%s)
    ELAPSED=$((CURRENT_TIME - START_TIME))

    if [ "$ELAPSED" -ge "$TIMEOUT" ]; then
        echo "Timeout after ${ELAPSED}s"
        exit 1
    fi

    if curl -sf --max-time 2 "$URL/health" > /dev/null 2>&1; then
        echo "Healthy after ${ELAPSED}s"
        exit 0
    fi

    sleep "$INTERVAL"
done
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #9, #1 | **Missing `exec`** — broken graceful shutdown | Add `exec` before Python |
| CI #9, #2 | Unquoted `$INSTALL_CMD` | `bash -c "$INSTALL_CMD"` |
| CI #9, #3 | **Shell injection via `eval`** | Direct `$()` substitution |
| CI #9, #5 | `uv` installed but unused | Remove from Dockerfile |
| CI #9, #6 | HEALTHCHECK uses wrong endpoint | Use `/health` |
| CI #9, #7 | Incomplete `.dockerignore` | Add missing entries |
| CI #9, #8 | No multi-stage build | Builder + runtime stages |
| CI #9, #10 | GitHub Actions unpinned | Pin to commit SHAs |
| CI #9, #11+12 | Docker built twice in CI | Single `docker compose build` |
| CI #9, #13 | Hardcoded `APP_URL` | Use `$REBENCH_PORT` |
| CI #9, #14 | `.env` shadows shell vars | Carry over existing env |
| CI #9, #15 | Health check elapsed off | Use wall clock |
| CI #9, #17 | Results dir ownership | Write-test in deploy status |

---

## Success Criteria

- [ ] `docker compose down` gracefully shuts down within 5 seconds (not 30s SIGKILL)
- [ ] CI scripts have zero `eval` of external data
- [ ] Docker image is 30-40% smaller (multi-stage, no build-essential in prod)
- [ ] Deploy status prints at startup with all checks passing
- [ ] `GET /api/deploy-status` returns structured readiness report
- [ ] GitHub Actions pinned to commit SHAs
- [ ] `.dockerignore` excludes `.claude/`, `.github/`, docs, images
- [ ] No double Docker builds in CI
