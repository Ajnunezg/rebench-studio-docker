# Plan 02 — Run Heartbeat + Live Tail with Failure Pattern Detection

**Priority:** 2
**Investigator:** #2 — The Orchestration Hawk
**Mission:** Transform 2-hour black-box runs into ambient-awareness channels. Let users see at a glance whether a run is healthy, stalled, or spiraling — and cancel early.

---

## Problem Statement

Both `run_agent.py` and `run_rebench_v2_autonomous.py` use blocking `subprocess.run()`. During execution (which can last 2+ hours), there is zero intermediate status. The UI cannot distinguish "still running" from "hung process." Users discover failures only after the full timeout elapses.

## Deliverables

### 1. Heartbeat Protocol

**File:** `src/backend/heartbeat.py` (new, ~100 lines)

A lightweight module that any runner can import to emit periodic status.

```python
class HeartbeatWriter:
    def __init__(self, run_root: Path, interval_s: float = 30.0):
        self.path = run_root / "heartbeat.json"
        self.start_time = time.monotonic()
        self.interval = interval_s
        self._failure_patterns = [
            (re.compile(r"rate.?limit", re.I), "Rate limited"),
            (re.compile(r"CUDA.*OOM|out of memory", re.I), "GPU OOM"),
            (re.compile(r"connection refused", re.I), "Connection refused"),
            (re.compile(r"token limit exceeded|context.?length", re.I), "Token limit"),
            (re.compile(r"APIError|api_error", re.I), "API error"),
            (re.compile(r"timeout|timed?\s*out", re.I), "Timeout"),
        ]

    def tick(self, phase: str, pid: int, stderr_path: Path | None = None) -> dict:
        """Write heartbeat. Call every `interval` seconds from the poll loop."""
        hb = {
            "alive": True,
            "elapsed_s": round(time.monotonic() - self.start_time, 1),
            "phase": phase,
            "pid": pid,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if stderr_path and stderr_path.exists():
            tail = _tail_lines(stderr_path, n=20)
            hb["last_stderr_lines"] = tail[-3:]  # last 3 for display
            hb["detected_issues"] = self._scan_for_issues(tail)
        _atomic_write_json(self.path, hb)
        return hb

    def finalize(self, exit_code: int):
        """Write final heartbeat with exit status."""
        ...

    def _scan_for_issues(self, lines: list[str]) -> list[dict]:
        """Match lines against known failure patterns."""
        issues = []
        for line in lines:
            for pattern, label in self._failure_patterns:
                if pattern.search(line):
                    issues.append({"pattern": label, "line": line.strip()[:200]})
                    break
        return issues
```

### 2. Refactor Runners: `subprocess.run()` -> `subprocess.Popen()` + Poll Loop

**File:** `src/backend/run_agent.py` — major refactor of `main()` (lines 211-235)

Replace:
```python
result = subprocess.run(cmd, stdout=stdout_f, stderr=stderr_f, timeout=7200)
```

With:
```python
proc = subprocess.Popen(
    cmd, stdout=stdout_f, stderr=stderr_f,
    start_new_session=True  # enable process group kill
)
heartbeat = HeartbeatWriter(run_root)
deadline = time.monotonic() + timeout

while True:
    try:
        exit_code = proc.wait(timeout=heartbeat.interval)
        break  # process finished
    except subprocess.TimeoutExpired:
        pass  # still running, write heartbeat

    if time.monotonic() > deadline:
        os.killpg(proc.pid, signal.SIGTERM)  # fix: kill process group
        exit_code = -1
        break

    heartbeat.tick(phase="agent_execution", pid=proc.pid, stderr_path=stderr_log)

heartbeat.finalize(exit_code)
```

This also fixes:
- **CI#2 finding 1:** Zombie process on timeout (now uses `os.killpg`)
- **CI#2 finding 4:** No process group kill (now kills entire group)
- **CI#2 finding 13:** No heartbeat (now writes every 30s)

**File:** `src/backend/run_rebench_v2_autonomous.py` — same refactor for the subprocess calls at lines 705-711

### 3. Signal Handling in Runners

**Files:** `src/backend/run_agent.py`, `src/backend/run_rebench_v2_autonomous.py`

Add signal handlers so cancelled runs write summary JSON:

```python
def _setup_signal_handlers(heartbeat: HeartbeatWriter, proc: subprocess.Popen):
    def handler(signum, frame):
        heartbeat.finalize(exit_code=-2)  # -2 = cancelled
        os.killpg(proc.pid, signal.SIGTERM)
        # Write minimal summary
        _write_cancellation_summary(run_root, signum)
        sys.exit(128 + signum)
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
```

Fixes **CI#2 finding 6:** No signal handling — cancelled runs now write summary JSON.

### 4. Backend API: Heartbeat Endpoint

**File:** `src/backend/rebench_ui_server.py`

Add `GET /api/run/{id}/heartbeat` to `_route_get`:

```python
# In _route_get, after existing run routes:
if path_match("/api/run/heartbeat", path):
    run_id = params.get("id", [""])[0]
    run_root = results_root / run_id
    hb_path = run_root / "heartbeat.json"
    if hb_path.exists():
        self._json_ok(json.loads(hb_path.read_text()))
    else:
        self._json_ok({"alive": False, "message": "No heartbeat file"})
```

Also include heartbeat data in the WebSocket broadcast so the UI gets it without polling:

**File:** `src/backend/rebench_ui_server.py` — in `_poll_and_broadcast` (line 665)

For any run with status "running", read its `heartbeat.json` and include in the broadcast payload:
```python
for run in runs:
    if run.get("status") == "running":
        hb_path = Path(run["run_root"]) / "heartbeat.json"
        if hb_path.exists():
            run["heartbeat"] = json.loads(hb_path.read_text())
```

### 5. Frontend: Heartbeat Visualization

**File:** `src/ui/app.js`

In `renderRunRows()`, add a heartbeat indicator for running runs:

```javascript
// After the status pill, for running runs:
if (run.status === 'running' && run.heartbeat) {
    const hb = run.heartbeat;
    const elapsed = formatDuration(hb.elapsed_s);

    // Breathing pulse animation
    const pulse = document.createElement('span');
    pulse.className = 'heartbeat-pulse';
    pulse.title = `Running ${elapsed} | Phase: ${hb.phase}`;
    row.querySelector('.run-meta').appendChild(pulse);

    // Early warning badge for detected issues
    if (hb.detected_issues && hb.detected_issues.length > 0) {
        const warning = document.createElement('span');
        warning.className = 'heartbeat-warning';
        warning.textContent = hb.detected_issues[0].pattern;
        warning.title = hb.detected_issues[0].line;
        row.querySelector('.run-meta').appendChild(warning);
    }

    // Stale heartbeat detection (>90s since last tick)
    const hbAge = (Date.now() / 1000) - new Date(hb.timestamp).getTime() / 1000;
    if (hbAge > 90) {
        pulse.classList.add('stale');
        pulse.title = `Heartbeat stale (${Math.round(hbAge)}s ago) - may be hung`;
    }
}
```

**File:** `src/ui/styles.css`

```css
.heartbeat-pulse {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--positive);
    animation: pulse 2s ease-in-out infinite;
    margin-left: 6px;
}

.heartbeat-pulse.stale {
    background: var(--warning, #f0a030);
    animation: none;
}

.heartbeat-warning {
    display: inline-block;
    font-size: 11px;
    color: var(--warning, #f0a030);
    background: rgba(240, 160, 48, 0.15);
    border-radius: 4px;
    padding: 1px 6px;
    margin-left: 6px;
    font-weight: 500;
}

@media (prefers-reduced-motion: reduce) {
    .heartbeat-pulse { animation: none; }
}
```

### 6. Run Detail View: Live Stderr Tail

**File:** `src/ui/app.js` — in `renderLive()`

When a running run is selected, show the last 3 stderr lines and any detected issues:

```javascript
if (data.heartbeat) {
    const hb = data.heartbeat;
    let stderrHtml = '<div class="live-stderr">';
    stderrHtml += `<div class="live-stderr-header">Live Tail (${formatDuration(hb.elapsed_s)})</div>`;
    if (hb.last_stderr_lines) {
        hb.last_stderr_lines.forEach(line => {
            stderrHtml += `<div class="stderr-line">${escapeHtml(line)}</div>`;
        });
    }
    if (hb.detected_issues && hb.detected_issues.length) {
        stderrHtml += '<div class="detected-issues">';
        hb.detected_issues.forEach(issue => {
            stderrHtml += `<span class="issue-badge">${escapeHtml(issue.pattern)}</span>`;
        });
        stderrHtml += '</div>';
    }
    stderrHtml += '</div>';
    // Insert into detail view
}
```

---

## Bug Fixes Included

| Bug | Fix |
|-----|-----|
| CI#2-1: Zombie process on timeout | `os.killpg()` in poll loop deadline |
| CI#2-2: File handle leak | `with` statement wrapping entire Popen lifecycle |
| CI#2-4: No process group kill | `start_new_session=True` + `os.killpg()` |
| CI#2-6: No signal handling | SIGTERM/SIGINT handlers write summary before exit |
| CI#2-12: Log FileHandler added after finish | Move handler setup before Popen |
| CI#2-13: No heartbeat | HeartbeatWriter writes every 30s |
| CI#2-15: Subprocess stderr swallowed | Heartbeat tails and surfaces stderr |
| CI#7-4: No prefers-reduced-motion | Added to heartbeat CSS |

---

## Testing Strategy

1. Unit test `HeartbeatWriter` — verify JSON schema, failure pattern matching
2. Integration test: launch a mock agent that sleeps, verify heartbeat files appear
3. Integration test: launch a mock agent that prints "rate limit" to stderr, verify detection
4. Manual test: start a run via UI, observe pulse animation and stale detection
5. Manual test: kill a running container, verify cancellation summary is written

## Estimated Scope

- New files: 1 (`heartbeat.py`, ~100 lines)
- Modified files: 4 (`run_agent.py`, `run_rebench_v2_autonomous.py`, `rebench_ui_server.py`, `app.js`, `styles.css`)
- Complexity: Medium-High — subprocess refactor requires careful signal handling
