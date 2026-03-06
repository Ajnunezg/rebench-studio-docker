# Agent Plan 03 — Reproducibility Regression Guard

**Priority:** 3 / 10
**Investigator:** CI #5 — The Foundation Inspector
**Estimated Complexity:** Medium
**Files to Create:** None
**Files to Modify:** `src/backend/reproducibility.py`, `src/backend/swe_harness.py`, `src/backend/run_agent.py`, `src/backend/run_kira_agent.py`, `src/backend/rebench_ui_server.py`, `src/ui/app.js`, `src/ui/styles.css`

---

## Mission

Automatically detect and warn users when their environment has changed between benchmark runs, preventing invalid apples-to-oranges comparisons that waste time and produce misleading conclusions.

---

## Context & Motivation

### Problems Found by CI #5
1. `capture_snapshot()` hardcodes `/app/target` — returns None outside Docker
2. Version string `"1.0.0"` is static and never updated
3. Environment variable names leaked into snapshots
4. `diff_snapshots()` ignores Docker image, timezone, rebench version differences
5. SWE harness never captures environment snapshot
6. No automatic comparison between consecutive runs

### User Pain
- User updates `anthropic` package, re-runs benchmark, sees different results — spends hours debugging the agent before realizing the environment changed
- Two runs appear comparable in the UI but used different Python versions
- No guardrails preventing meaningless comparisons

---

## Implementation Plan

### Step 1: Fix `capture_snapshot()` to Work Everywhere

**In `src/backend/reproducibility.py`:**

```python
def capture_snapshot(
    agent_dir: Path | None = None,
    run_root: Path | None = None,
) -> dict:
    """Capture environment snapshot. Works both inside and outside Docker."""

    # Determine agent directory (parameterized, not hardcoded)
    if agent_dir is None:
        agent_dir = Path(os.environ.get("TARGET_CODEBASE", "/app/target"))

    # Get git SHA only if the directory exists and is a git repo
    agent_sha = _get_git_sha(agent_dir) if agent_dir.exists() else None

    # Get rebench git SHA from the rebench source directory
    rebench_dir = Path(__file__).parent.parent.parent  # project root
    rebench_sha = _get_git_sha(rebench_dir) if rebench_dir.exists() else None

    snapshot = {
        "captured_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "rebench_version": _get_rebench_version(),  # dynamic, not hardcoded
        "rebench_commit": rebench_sha,
        "agent_commit": agent_sha,
        "docker_image": os.environ.get("REBENCH_DOCKER_IMAGE", None),
        "timezone": time.tzname,
        "packages": _get_installed_packages(),
        # Don't leak env var names — only capture rebench-relevant ones
        "env_config": {
            k: "***SET***" for k in sorted(os.environ.keys())
            if k.startswith("REBENCH_") or k in ("MODEL", "WORKERS")
        },
    }

    # Write to run root if provided
    if run_root:
        snap_path = run_root / "environment_snapshot.json"
        _write_atomic(snap_path, snapshot)

    return snapshot

def _get_rebench_version() -> str:
    """Read version from pyproject.toml or git describe."""
    project_root = Path(__file__).parent.parent.parent
    pyproject = project_root / "pyproject.toml"
    if pyproject.exists():
        for line in pyproject.read_text().splitlines():
            if line.strip().startswith("version"):
                return line.split("=")[1].strip().strip('"').strip("'")
    # Fallback to git describe
    sha = _get_git_sha(project_root)
    return f"dev-{sha[:8]}" if sha else "unknown"
```

### Step 2: Enhance `diff_snapshots()` to Cover All Fields

**In `src/backend/reproducibility.py`:**

```python
def diff_snapshots(snap_a: dict, snap_b: dict) -> dict:
    """Compare two environment snapshots. Returns structured diff."""
    diffs = {}

    # Simple field comparisons
    for field in [
        "python_version", "platform", "rebench_version", "rebench_commit",
        "agent_commit", "docker_image", "timezone",
    ]:
        val_a = snap_a.get(field)
        val_b = snap_b.get(field)
        if val_a != val_b:
            diffs[field] = {"previous": val_a, "current": val_b}

    # Package diff (detailed)
    pkgs_a = {p["name"]: p["version"] for p in snap_a.get("packages", [])}
    pkgs_b = {p["name"]: p["version"] for p in snap_b.get("packages", [])}

    pkg_changes = {}
    all_pkgs = set(pkgs_a) | set(pkgs_b)
    for pkg in sorted(all_pkgs):
        va = pkgs_a.get(pkg)
        vb = pkgs_b.get(pkg)
        if va != vb:
            pkg_changes[pkg] = {"previous": va, "current": vb}

    if pkg_changes:
        diffs["packages"] = pkg_changes

    # Classify severity
    severity = "none"
    if diffs:
        severity = "info"
    if any(k in diffs for k in ["python_version", "agent_commit", "docker_image"]):
        severity = "warning"
    if "python_version" in diffs and diffs["python_version"]["previous"].split(".")[0] != diffs["python_version"]["current"].split(".")[0]:
        severity = "critical"

    return {
        "has_drift": bool(diffs),
        "severity": severity,
        "diffs": diffs,
        "previous_snapshot_date": snap_a.get("captured_at"),
        "current_snapshot_date": snap_b.get("captured_at"),
    }
```

### Step 3: Auto-Diff at Run Start

**Create `check_environment_drift()` function in `reproducibility.py`:**

```python
def check_environment_drift(
    results_root: Path,
    current_run_root: Path,
    current_snapshot: dict,
) -> dict | None:
    """Find the most recent prior snapshot and compare.

    Returns drift report or None if no prior snapshot exists.
    """
    # Find all environment_snapshot.json files in results_root
    snapshots = []
    for snap_path in results_root.glob("*/environment_snapshot.json"):
        if snap_path.parent == current_run_root:
            continue  # skip current run
        try:
            snap = json.loads(snap_path.read_text())
            snapshots.append((snap.get("captured_at", ""), snap, snap_path))
        except (json.JSONDecodeError, OSError):
            continue

    if not snapshots:
        return None

    # Sort by captured_at descending, take most recent
    snapshots.sort(key=lambda x: x[0], reverse=True)
    _, prev_snapshot, prev_path = snapshots[0]

    drift = diff_snapshots(prev_snapshot, current_snapshot)
    drift["compared_against_run"] = prev_path.parent.name

    # Write drift report to current run
    drift_path = current_run_root / "reproducibility_warnings.json"
    _write_atomic(drift_path, drift)

    # Print human-readable summary to stderr
    if drift["has_drift"]:
        _print_drift_warning(drift)

    return drift

def _print_drift_warning(drift: dict):
    """Print a human-readable drift warning to stderr."""
    import sys
    severity = drift["severity"].upper()
    prev_run = drift.get("compared_against_run", "unknown")

    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  ENVIRONMENT DRIFT DETECTED [{severity}]", file=sys.stderr)
    print(f"  Compared against: {prev_run}", file=sys.stderr)
    print(f"{'='*60}", file=sys.stderr)

    for field, change in drift["diffs"].items():
        if field == "packages":
            for pkg, versions in change.items():
                prev = versions.get("previous", "not installed")
                curr = versions.get("current", "removed")
                print(f"  Package: {pkg} {prev} -> {curr}", file=sys.stderr)
        else:
            print(f"  {field}: {change['previous']} -> {change['current']}", file=sys.stderr)

    print(f"{'='*60}\n", file=sys.stderr)
```

### Step 4: Wire Into All Harness Entry Points

**In `src/backend/run_agent.py` — add after run_root creation (~line 200):**

```python
from reproducibility import capture_snapshot, check_environment_drift

snapshot = capture_snapshot(
    agent_dir=Path(os.environ.get("TARGET_CODEBASE", "/app/target")),
    run_root=run_root,
)
drift = check_environment_drift(results_root, run_root, snapshot)
if drift and drift["severity"] in ("warning", "critical"):
    logger.warning("Environment drift detected: %s", drift["severity"])
```

**In `src/backend/swe_harness.py` — add to `main()` after run_root creation:**

Same pattern. This fixes CI #5 finding 18 (SWE harness never captures snapshot).

**In `src/backend/run_kira_agent.py` — add to `main()` after run_root creation:**

Same pattern.

### Step 5: Serve Drift Data via API

**In `src/backend/rebench_ui_server.py`, modify `_load_run_payload()` (~line 300):**

```python
# Add reproducibility warnings to run payload
warnings_path = run_root / "reproducibility_warnings.json"
if warnings_path.exists():
    try:
        payload["reproducibility"] = json.loads(warnings_path.read_text())
    except (json.JSONDecodeError, OSError):
        payload["reproducibility"] = None
```

### Step 6: Frontend Drift Warning Banner

**In `src/ui/app.js`, add to `renderSummary()` (~line 331):**

```javascript
function renderDriftWarning(run) {
    const repro = run.reproducibility;
    if (!repro || !repro.has_drift) return '';

    const severity = repro.severity;
    const cssClass = severity === 'critical' ? 'drift-critical'
                   : severity === 'warning' ? 'drift-warning'
                   : 'drift-info';

    const diffs = Object.entries(repro.diffs).map(([field, change]) => {
        if (field === 'packages') {
            return Object.entries(change).map(([pkg, v]) =>
                `<div class="drift-item">${escapeHtml(pkg)}: ${escapeHtml(v.previous || 'n/a')} -> ${escapeHtml(v.current || 'removed')}</div>`
            ).join('');
        }
        return `<div class="drift-item">${escapeHtml(field)}: ${escapeHtml(String(change.previous))} -> ${escapeHtml(String(change.current))}</div>`;
    }).join('');

    return `<div class="drift-banner ${cssClass}">
        <div class="drift-header">
            <span class="drift-icon">${severity === 'critical' ? '!!' : '!'}</span>
            Environment Drift Detected
            <span class="drift-severity">${severity}</span>
            <span class="drift-vs">vs. ${escapeHtml(repro.compared_against_run)}</span>
        </div>
        <div class="drift-details">${diffs}</div>
        <div class="drift-note">Results may not be directly comparable to previous runs.</div>
    </div>`;
}
```

### Step 7: CSS for Drift Banner

**In `src/ui/styles.css`:**

```css
.drift-banner {
    border-radius: 8px;
    padding: 12px 16px;
    margin-bottom: 16px;
    font-size: 13px;
}

.drift-warning {
    background: rgba(240, 180, 48, 0.1);
    border: 1px solid rgba(240, 180, 48, 0.3);
    color: #f0b430;
}

.drift-critical {
    background: rgba(240, 80, 80, 0.1);
    border: 1px solid rgba(240, 80, 80, 0.3);
    color: #f05050;
}

.drift-info {
    background: rgba(128, 128, 255, 0.08);
    border: 1px solid rgba(128, 128, 255, 0.2);
    color: var(--text-secondary);
}

.drift-header {
    font-weight: 600;
    margin-bottom: 8px;
    display: flex;
    align-items: center;
    gap: 8px;
}

.drift-item {
    font-family: var(--font-mono);
    font-size: 12px;
    padding: 2px 0;
    color: var(--text-secondary);
}

.drift-note {
    font-size: 11px;
    color: var(--text-tertiary);
    margin-top: 8px;
    font-style: italic;
}
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #5, #3 | Hardcoded `/app/target` | Parameterized `agent_dir` |
| CI #5, #4 | Hardcoded version `"1.0.0"` | Dynamic `_get_rebench_version()` |
| CI #5, #5 | Env var names leaked | Only capture `REBENCH_*` prefixed vars |
| CI #5, #17 | `diff_snapshots` ignores docker/timezone/version | Full field comparison |
| CI #5, #18 | SWE harness never captures snapshot | Wired into `main()` |

---

## Success Criteria

- [ ] Every run produces `environment_snapshot.json` in its root
- [ ] Drift warning printed to stderr when environment changes
- [ ] `reproducibility_warnings.json` written with severity classification
- [ ] Frontend shows drift banner with expandable details
- [ ] Severity levels: info (package minor), warning (agent commit), critical (Python major)
- [ ] No env var values leaked (only names, only REBENCH_* prefix)
