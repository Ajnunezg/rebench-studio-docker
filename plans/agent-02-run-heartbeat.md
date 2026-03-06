# Agent Plan 02 — Run Heartbeat + Live Tail with Failure Pattern Detection

**Priority:** 2 / 10
**Investigator:** CI #2 — The Orchestration Hawk
**Estimated Complexity:** Medium-High
**Files to Create:** `src/backend/heartbeat.py`
**Files to Modify:** `src/backend/run_agent.py`, `src/backend/run_rebench_v2_autonomous.py`, `src/backend/rebench_ui_server.py`, `src/ui/app.js`, `src/ui/styles.css`

---

## Mission

Transform long-running agent executions from opaque black boxes into ambient-awareness channels. Users should see at a glance whether a run is healthy, hung, or failing — and catch known failure patterns early enough to cancel and iterate.

---

## Context & Motivation

### Problems Found by CI #2
1. Both runners use blocking `subprocess.run()` with no intermediate status updates
2. No way to distinguish "still running" from "hung process" for 30+ minute runs
3. Cancelled runs write no summary JSON — can't tell cancelled from crashed
4. Subprocess stderr swallowed on non-zero exit
5. No heartbeat, no progress signal, no early warning

### User Pain
- Launch a run, wait 2 hours, discover it rate-limited at minute 3
- No idea if a run is progressing or stuck
- Must manually tail Docker logs to check health
- Can't make informed cancel decisions

---

## Architecture

```
run_agent.py / run_rebench_v2_autonomous.py
  |
  +-- Popen (replaces subprocess.run)
  |
  +-- HeartbeatWriter (every 30s)
  |     |
  |     +-- writes heartbeat.json to run root
  |     +-- tails last 20 lines of stderr
  |     +-- matches against FAILURE_PATTERNS
  |     +-- writes early_warnings.json if match found
  |
  +-- On completion: final heartbeat with exit_code

rebench_ui_server.py
  |
  +-- GET /api/run?id=X  -->  includes heartbeat + warnings in response
  |
  +-- WebSocket broadcast  -->  pushes heartbeat updates

app.js
  |
  +-- Pulse indicator on running cards
  |     +-- Green breathing = healthy heartbeat
  |     +-- Amber = stale heartbeat (>90s)
  |     +-- Red badge = early warning detected
  |
  +-- Warning badge with one-line description
```

---

## Implementation Plan

### Step 1: Create Heartbeat Module (`src/backend/heartbeat.py`)

```python
"""Heartbeat writer for long-running agent processes."""

import json
import re
import time
from pathlib import Path
from dataclasses import dataclass, asdict

FAILURE_PATTERNS = [
    (re.compile(r"rate.?limit", re.I), "Rate limited"),
    (re.compile(r"429\s", re.I), "HTTP 429 — rate limited"),
    (re.compile(r"CUDA.?OOM|out.of.memory", re.I), "GPU out of memory"),
    (re.compile(r"connection.?refused", re.I), "Connection refused"),
    (re.compile(r"token.?limit|context.?length.?exceeded", re.I), "Token limit exceeded"),
    (re.compile(r"timeout|timed?.?out", re.I), "Request timeout"),
    (re.compile(r"quota.?exceeded", re.I), "API quota exceeded"),
    (re.compile(r"insufficient.?funds|billing", re.I), "Billing/payment issue"),
    (re.compile(r"SIGKILL|killed|OOM.?killer", re.I), "Process killed (OOM?)"),
    (re.compile(r"docker.?daemon.?not.?running", re.I), "Docker daemon not running"),
]

@dataclass
class Heartbeat:
    alive: bool
    elapsed_s: float
    phase: str
    pid: int
    last_stderr_lines: list[str]
    warnings: list[str]
    tasks_completed: int | None = None
    timestamp: str = ""

class HeartbeatWriter:
    def __init__(self, run_root: Path, pid: int, interval: float = 30.0):
        self.run_root = run_root
        self.pid = pid
        self.interval = interval
        self.start_time = time.monotonic()
        self.heartbeat_path = run_root / "heartbeat.json"
        self.warnings_path = run_root / "early_warnings.json"
        self._warnings: list[dict] = []
        self._tasks_completed = 0

    def tick(self, phase: str = "agent_execution") -> Heartbeat:
        """Called every interval. Reads stderr tail, checks patterns, writes heartbeat."""
        elapsed = time.monotonic() - self.start_time
        stderr_lines = self._tail_stderr(20)
        new_warnings = self._check_patterns(stderr_lines)

        # Count tasks completed by scanning output JSONL line count
        output_jsonl = self.run_root / "agent_output.jsonl"
        if output_jsonl.exists():
            try:
                self._tasks_completed = sum(1 for _ in open(output_jsonl))
            except OSError:
                pass

        hb = Heartbeat(
            alive=True,
            elapsed_s=round(elapsed, 1),
            phase=phase,
            pid=self.pid,
            last_stderr_lines=stderr_lines[-5:],  # only last 5 in heartbeat
            warnings=[w["message"] for w in self._warnings],
            tasks_completed=self._tasks_completed,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        self._write_atomic(self.heartbeat_path, asdict(hb))

        if new_warnings:
            self._warnings.extend(new_warnings)
            self._write_atomic(self.warnings_path, self._warnings)

        return hb

    def finalize(self, exit_code: int, phase: str = "completed"):
        """Write final heartbeat on process exit."""
        hb = Heartbeat(
            alive=False,
            elapsed_s=round(time.monotonic() - self.start_time, 1),
            phase=phase,
            pid=self.pid,
            last_stderr_lines=[],
            warnings=[w["message"] for w in self._warnings],
            tasks_completed=self._tasks_completed,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        self._write_atomic(self.heartbeat_path, asdict(hb))

    def _tail_stderr(self, n: int) -> list[str]:
        stderr_log = self.run_root / "agent_stderr.log"
        if not stderr_log.exists():
            return []
        try:
            with open(stderr_log, "r", errors="replace") as f:
                lines = f.readlines()
            return [l.rstrip() for l in lines[-n:]]
        except OSError:
            return []

    def _check_patterns(self, lines: list[str]) -> list[dict]:
        new = []
        joined = "\n".join(lines)
        for pattern, label in FAILURE_PATTERNS:
            if pattern.search(joined):
                # Deduplicate — only add if this label not already warned
                if not any(w["message"] == label for w in self._warnings):
                    new.append({
                        "message": label,
                        "detected_at_s": round(time.monotonic() - self.start_time, 1),
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    })
        return new

    @staticmethod
    def _write_atomic(path: Path, data):
        import tempfile, os
        tmp_fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(tmp_fd, "w") as f:
                json.dump(data, f)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
```

### Step 2: Replace `subprocess.run()` with `Popen` + Heartbeat Loop

**In `src/backend/run_agent.py`:**

Replace the blocking call at ~line 228:

```python
# BEFORE (blocking, no heartbeat):
# result = subprocess.run(cmd, stdout=stdout_fh, stderr=stderr_fh, timeout=7200)

# AFTER (Popen + heartbeat):
from heartbeat import HeartbeatWriter

proc = subprocess.Popen(
    cmd,
    stdout=stdout_fh,
    stderr=stderr_fh,
    start_new_session=True,  # for process group kill
)

hb_writer = HeartbeatWriter(run_root, proc.pid, interval=30.0)

try:
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            os.killpg(proc.pid, signal.SIGTERM)  # kill process GROUP
            time.sleep(2)
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            hb_writer.finalize(exit_code=-1, phase="timeout")
            raise subprocess.TimeoutExpired(cmd, timeout)

        hb_writer.tick(phase="agent_execution")
        proc.wait(timeout=min(30.0, remaining))  # wait up to 30s or deadline
except subprocess.TimeoutExpired:
    exit_code = -1
else:
    exit_code = proc.returncode
    hb_writer.finalize(exit_code, phase="completed" if exit_code == 0 else "failed")
```

This simultaneously fixes:
- CI #2 finding 1: Zombie process on timeout (now kills process group)
- CI #2 finding 4: No process group kill (now uses `os.killpg`)
- CI #2 finding 13: No heartbeat (now writes every 30s)

**In `src/backend/run_rebench_v2_autonomous.py`:**

Apply the same pattern to the subprocess calls at ~lines 705-711. Add heartbeat during both the harness execution phase and the council phase.

### Step 3: Add Signal Handling to Runners

**In `run_agent.py` — add at top of `main()`:**

```python
import signal

_shutdown_requested = False

def _handle_signal(signum, frame):
    global _shutdown_requested
    _shutdown_requested = True
    logger.warning("Received signal %d, shutting down gracefully...", signum)

signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)
```

In the heartbeat loop, check `if _shutdown_requested:` and write a "cancelled" summary before exiting. This fixes CI #2 finding 6.

### Step 4: Serve Heartbeat Data via API

**In `src/backend/rebench_ui_server.py`, modify `_load_run_payload()` (~line 300):**

```python
# Add heartbeat data to run payload
heartbeat_path = run_root / "heartbeat.json"
if heartbeat_path.exists():
    try:
        payload["heartbeat"] = json.loads(heartbeat_path.read_text())
    except (json.JSONDecodeError, OSError):
        payload["heartbeat"] = None

warnings_path = run_root / "early_warnings.json"
if warnings_path.exists():
    try:
        payload["early_warnings"] = json.loads(warnings_path.read_text())
    except (json.JSONDecodeError, OSError):
        payload["early_warnings"] = []
```

### Step 5: WebSocket Heartbeat Push

**In `src/backend/rebench_ui_server.py`, modify `_poll_and_broadcast()` (~line 665):**

Add heartbeat data to the WebSocket broadcast for running entries:

```python
for run in runs:
    if run.get("status") == "running" and run.get("heartbeat"):
        # Include heartbeat in the WebSocket push so the UI updates in real-time
        pass  # Already included via _load_run_payload
```

### Step 6: Frontend Pulse Indicator

**In `src/ui/app.js`, modify `renderRunRows()` (~line 249):**

Add a pulse indicator to running rows:

```javascript
function renderPulseIndicator(run) {
    if (run.status !== 'running' && run.status !== 'in_progress') return '';

    const hb = run.heartbeat;
    if (!hb) return '<span class="pulse-dot pulse-unknown" title="No heartbeat"></span>';

    // Check staleness: if heartbeat is >90s old, show amber
    const hbTime = new Date(hb.timestamp).getTime();
    const staleMs = Date.now() - hbTime;
    const isStale = staleMs > 90000;

    const cssClass = isStale ? 'pulse-stale' : 'pulse-healthy';
    const title = isStale
        ? `Heartbeat stale (${Math.round(staleMs/1000)}s ago)`
        : `Alive: ${hb.elapsed_s}s elapsed, ${hb.tasks_completed ?? '?'} tasks`;

    return `<span class="pulse-dot ${cssClass}" title="${escapeHtml(title)}"></span>`;
}

function renderWarningBadge(run) {
    if (!run.early_warnings || run.early_warnings.length === 0) return '';
    const latest = run.early_warnings[run.early_warnings.length - 1];
    return `<span class="warning-badge" title="${escapeHtml(JSON.stringify(run.early_warnings))}">
        ${escapeHtml(latest.message)}
    </span>`;
}
```

### Step 7: CSS for Pulse and Warning

**In `src/ui/styles.css`:**

```css
/* Heartbeat pulse indicator */
.pulse-dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    margin-right: 6px;
    vertical-align: middle;
}

.pulse-healthy {
    background: var(--positive);
    animation: pulse-breathe 2s ease-in-out infinite;
}

.pulse-stale {
    background: #f0a030;
    animation: pulse-breathe 1s ease-in-out infinite;
}

.pulse-unknown {
    background: var(--text-tertiary);
}

@keyframes pulse-breathe {
    0%, 100% { opacity: 0.4; transform: scale(0.9); }
    50% { opacity: 1; transform: scale(1.1); }
}

/* Early warning badge */
.warning-badge {
    display: inline-block;
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 4px;
    background: rgba(240, 160, 48, 0.15);
    color: #f0a030;
    border: 1px solid rgba(240, 160, 48, 0.3);
    margin-left: 8px;
    max-width: 200px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

@media (prefers-reduced-motion: reduce) {
    .pulse-healthy,
    .pulse-stale {
        animation: none;
        opacity: 1;
    }
}
```

### Step 8: Heartbeat Detail in Run Detail View

**In `src/ui/app.js`, modify `renderSummary()` (~line 331):**

Add a heartbeat status section for in-progress runs:

```javascript
if (run.status === 'running' && run.heartbeat) {
    const hb = run.heartbeat;
    summaryHtml += `
        <div class="metric-card heartbeat-card">
            <div class="metric-label">Live Status</div>
            <div class="metric-value">${hb.phase}</div>
            <div class="metric-sub">${hb.elapsed_s}s elapsed | PID ${hb.pid}</div>
            ${hb.tasks_completed != null ? `<div class="metric-sub">${hb.tasks_completed} tasks completed</div>` : ''}
        </div>
    `;

    if (run.early_warnings && run.early_warnings.length > 0) {
        summaryHtml += `<div class="warnings-panel">
            <div class="warnings-title">Early Warnings</div>
            ${run.early_warnings.map(w => `
                <div class="warning-item">
                    <span class="warning-icon">!</span>
                    <span>${escapeHtml(w.message)}</span>
                    <span class="warning-time">${w.detected_at_s}s</span>
                </div>
            `).join('')}
        </div>`;
    }
}
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #2, #1 | Zombie process on timeout | `os.killpg()` + explicit kill |
| CI #2, #2 | File handle leak on exception | `with` statement + `finally` |
| CI #2, #4 | No process group kill on cancel | `os.killpg(proc.pid, SIGTERM)` |
| CI #2, #6 | No signal handling — cancelled runs have no summary | Signal handlers write summary |
| CI #2, #13 | No heartbeat during long runs | HeartbeatWriter every 30s |
| CI #2, #15 | Subprocess stderr swallowed | Heartbeat tails stderr + pattern match |

---

## Testing Strategy

1. **Unit test `HeartbeatWriter`** — mock filesystem, verify JSON output format
2. **Unit test `FAILURE_PATTERNS`** — test each regex against positive/negative samples
3. **Integration test** — launch a short agent run, verify heartbeat.json written
4. **Timeout test** — launch with `--timeout 5`, verify process group killed
5. **Manual test** — watch the UI pulse indicator during a real run

---

## Success Criteria

- [ ] Running runs show a green breathing pulse in the sidebar
- [ ] Pulse turns amber after 90s without heartbeat update
- [ ] Rate-limit and OOM patterns detected and shown as badges within 60s
- [ ] Cancelled runs produce a summary JSON with status "cancelled"
- [ ] No zombie processes after timeout (verify with `ps aux | grep agent`)
- [ ] `prefers-reduced-motion` disables pulse animation
