# Plan 03 — Reproducibility Regression Guard

**Priority:** 3
**Investigator:** #5 — The Foundation Inspector
**Mission:** Automatically detect environment drift between runs and warn users before they draw false conclusions from apples-to-oranges comparisons.

---

## Problem Statement

Users iterate on agent code and compare results across runs, but the environment can silently change between runs:
- Python packages get updated
- Docker image rebuilt with different base
- API SDK version bumps
- Agent git commit changes
- Even timezone or locale differences

The `reproducibility.py` module has `capture_snapshot()` and `diff_snapshots()` but they are:
1. Not called by `swe_harness.py` at all (CI#5 finding 18)
2. Hardcoded to Docker paths that fail natively (CI#5 finding 3)
3. Missing critical comparison fields (CI#5 finding 17)
4. Using a hardcoded version string "1.0.0" (CI#5 finding 4)
5. Leaking env var names into snapshots (CI#5 finding 5)

## Deliverables

### 1. Fix `reproducibility.py` Core Issues

**File:** `src/backend/reproducibility.py`

**Step 1: Parameterize paths (fix CI#5-3)**

```python
def capture_snapshot(target_dir: Path | None = None) -> dict:
    """Capture environment snapshot. target_dir defaults to cwd if not in Docker."""
    if target_dir is None:
        docker_target = Path("/app/target")
        target_dir = docker_target if docker_target.exists() else Path.cwd()

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "rebench_version": _get_rebench_version(),  # fix: dynamic version
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "timezone": time.tzname,
        "docker_image": os.environ.get("REBENCH_DOCKER_IMAGE", "unknown"),
        "agent_commit": _get_git_sha(target_dir),
        "rebench_commit": _get_git_sha(Path(__file__).parent.parent.parent),
        "installed_packages": _get_installed_packages(),
        "env_keys_hash": _hash_env_keys(),  # fix: hash, not raw list
    }
```

**Step 2: Dynamic version (fix CI#5-4)**

```python
def _get_rebench_version() -> str:
    """Read version from pyproject.toml or fallback."""
    pyproject = Path(__file__).parent.parent.parent / "pyproject.toml"
    if pyproject.exists():
        for line in pyproject.read_text().splitlines():
            if line.strip().startswith("version"):
                return line.split("=")[1].strip().strip('"')
    # Fallback: git describe
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            capture_output=True, text=True, timeout=5,
            cwd=Path(__file__).parent
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return "unknown"
```

**Step 3: Hash env keys instead of listing them (fix CI#5-5)**

```python
def _hash_env_keys() -> str:
    """Hash environment variable names — reveals count/fingerprint, not secrets."""
    keys = sorted(k for k in os.environ if not k.startswith("_"))
    return hashlib.sha256("|".join(keys).encode()).hexdigest()[:16]
```

**Step 4: Expand `diff_snapshots` (fix CI#5-17)**

```python
def diff_snapshots(snap_a: dict, snap_b: dict) -> dict:
    diffs = {}

    # Compare all tracked fields
    compare_fields = [
        ("python_version", "Python version"),
        ("platform", "Platform"),
        ("timezone", "Timezone"),
        ("docker_image", "Docker image"),
        ("rebench_version", "Rebench version"),
        ("rebench_commit", "Rebench commit"),
        ("agent_commit", "Agent commit"),
    ]

    for field, label in compare_fields:
        a_val = snap_a.get(field)
        b_val = snap_b.get(field)
        if a_val != b_val:
            diffs[field] = {"label": label, "before": a_val, "after": b_val}

    # Package diff (existing logic, enhanced)
    pkg_a = {p["name"]: p["version"] for p in snap_a.get("installed_packages", [])}
    pkg_b = {p["name"]: p["version"] for p in snap_b.get("installed_packages", [])}
    pkg_changes = {}
    for name in set(pkg_a) | set(pkg_b):
        va, vb = pkg_a.get(name), pkg_b.get(name)
        if va != vb:
            pkg_changes[name] = {"before": va, "after": vb}
    if pkg_changes:
        diffs["packages"] = pkg_changes

    return diffs
```

### 2. Wire Snapshot Capture into All Harnesses

**File:** `src/backend/swe_harness.py` — in `main()` after argument parsing

```python
from reproducibility import capture_snapshot
# After run_root is established:
snapshot = capture_snapshot(target_dir=Path(args.target_codebase) if args.target_codebase else None)
snapshot_path = run_root / "environment_snapshot.json"
snapshot_path.write_text(json.dumps(snapshot, indent=2) + "\n")
```

**File:** `src/backend/run_kira_agent.py` — in `main()` after run_root setup

Same pattern. Also fix the hardcoded `/app/target/kira` path (CI#5-12):

```python
kira_path = os.environ.get("KIRA_PACKAGE_PATH", "/app/target/kira")
```

**File:** `src/backend/run_agent.py` — already calls `capture_snapshot()`, but verify it works natively

### 3. Auto-Diff on Run Start

**File:** `src/backend/reproducibility.py` — new function

```python
def check_drift(run_root: Path, results_root: Path) -> dict | None:
    """Compare current snapshot against most recent prior run. Returns diff or None."""
    current_snap_path = run_root / "environment_snapshot.json"
    if not current_snap_path.exists():
        return None

    current = json.loads(current_snap_path.read_text())

    # Find most recent prior snapshot
    prior_snapshot = _find_latest_prior_snapshot(results_root, exclude=run_root)
    if prior_snapshot is None:
        return None  # First run, nothing to compare

    prior = json.loads(prior_snapshot.read_text())
    diffs = diff_snapshots(prior, current)

    if diffs:
        # Write warnings file
        warnings = {
            "compared_against": str(prior_snapshot.parent.name),
            "drift_detected": True,
            "diffs": diffs,
            "message": _format_drift_message(diffs, prior_snapshot.parent.name),
        }
        (run_root / "reproducibility_warnings.json").write_text(
            json.dumps(warnings, indent=2) + "\n"
        )
        # Log to stderr
        print(f"WARNING: Environment drift detected vs. {prior_snapshot.parent.name}",
              file=sys.stderr)
        for field, info in diffs.items():
            if field == "packages":
                for pkg, change in info.items():
                    print(f"  - Package {pkg}: {change['before']} -> {change['after']}",
                          file=sys.stderr)
            else:
                print(f"  - {info['label']}: {info['before']} -> {info['after']}",
                      file=sys.stderr)
        return warnings

    return None


def _find_latest_prior_snapshot(results_root: Path, exclude: Path) -> Path | None:
    """Find the most recent environment_snapshot.json in results_root, excluding current run."""
    candidates = []
    for snap in results_root.glob("*/environment_snapshot.json"):
        if snap.parent != exclude:
            candidates.append(snap)
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)
```

### 4. Surface Drift Warnings in the API

**File:** `src/backend/rebench_ui_server.py`

In `_load_run_payload()`, add reproducibility warnings to the payload:

```python
warnings_path = run_root / "reproducibility_warnings.json"
if warnings_path.exists():
    payload["reproducibility_warnings"] = json.loads(warnings_path.read_text())
```

### 5. Surface Drift Warnings in the UI

**File:** `src/ui/app.js` — in `renderSummary()`

After the summary grid, if warnings exist, render a drift alert:

```javascript
if (run.reproducibility_warnings && run.reproducibility_warnings.drift_detected) {
    const warn = run.reproducibility_warnings;
    const alertEl = document.createElement('div');
    alertEl.className = 'drift-alert';
    alertEl.innerHTML = `
        <div class="drift-alert-header">
            <span class="drift-icon">&#x26A0;</span>
            Environment Drift Detected
        </div>
        <div class="drift-alert-body">
            vs. run <strong>${escapeHtml(warn.compared_against)}</strong>
            <ul>${Object.entries(warn.diffs).map(([k, v]) => {
                if (k === 'packages') {
                    return Object.entries(v).map(([pkg, c]) =>
                        `<li>${escapeHtml(pkg)}: ${escapeHtml(c.before||'(new)')} &rarr; ${escapeHtml(c.after||'(removed)')}</li>`
                    ).join('');
                }
                return `<li>${escapeHtml(v.label)}: ${escapeHtml(v.before||'?')} &rarr; ${escapeHtml(v.after||'?')}</li>`;
            }).join('')}</ul>
        </div>
    `;
    summaryEl.appendChild(alertEl);
}
```

**File:** `src/ui/styles.css`

```css
.drift-alert {
    margin-top: 12px;
    border: 1px solid rgba(240, 160, 48, 0.4);
    border-radius: 8px;
    background: rgba(240, 160, 48, 0.08);
    padding: 10px 14px;
}
.drift-alert-header {
    font-weight: 600;
    color: var(--warning, #f0a030);
    margin-bottom: 6px;
}
.drift-alert-body ul {
    margin: 4px 0 0 16px;
    padding: 0;
    font-size: 13px;
    color: var(--text-secondary);
}
```

---

## Bug Fixes Included

| Bug | Fix |
|-----|-----|
| CI#5-3: Hardcoded `/app/target` | Parameterized with fallback to cwd |
| CI#5-4: Hardcoded version "1.0.0" | Dynamic from pyproject.toml / git describe |
| CI#5-5: Env var names leaked | Hashed instead of listed |
| CI#5-12: Hardcoded `/app/target/kira` | Env var with fallback |
| CI#5-17: `diff_snapshots` ignores fields | Compare all tracked fields |
| CI#5-18: SWE harness never captures snapshot | Wired in to `main()` |

---

## Testing Strategy

1. Unit test `capture_snapshot()` — verify all fields present, no raw env keys
2. Unit test `diff_snapshots()` — verify all field types detected
3. Unit test `check_drift()` — with fixture snapshots having known differences
4. Integration test: run two agents back-to-back, verify warning file created
5. Manual test: change a pip package version between runs, verify UI alert

## Estimated Scope

- New files: 0 (all changes in existing files)
- Modified files: 5 (`reproducibility.py`, `swe_harness.py`, `run_kira_agent.py`, `rebench_ui_server.py`, `app.js`, `styles.css`)
- Complexity: Medium — mostly wiring and data flow, no tricky concurrency
