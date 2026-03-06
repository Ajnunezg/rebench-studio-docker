# Agent Plan 04 — Run Regression Heatmap

**Priority:** 4 / 10
**Investigator:** CI #1 — The API Surgeon
**Estimated Complexity:** Medium
**Files to Create:** `src/backend/regression_matrix.py`
**Files to Modify:** `src/backend/rebench_ui_server.py`, `src/ui/app.js`, `src/ui/index.html`, `src/ui/styles.css`

---

## Mission

Provide a task-by-run matrix showing pass/fail/missing across the last N runs, with flakiness scores and trend indicators. Enable users to instantly identify which tasks are reliably solved, which are consistently failing, and which are flaky — transforming the tool from a run viewer into an agent improvement workbench.

---

## Context & Motivation

### Problems Found by CI #1
- `/api/diff` compares exactly two runs — no multi-run longitudinal view
- God method `_route_get` has no dispatch table
- No way to answer "which tasks regress or improve across my last N runs?"

### User Pain
- User makes an agent change, passes on some tasks but regresses on others — no way to see the pattern
- Flaky tasks waste investigation time (environment issue, not agent issue)
- No way to identify "low-hanging fruit" tasks that almost always pass

---

## Architecture

```
GET /api/regression-matrix?last=10
GET /api/regression-matrix?run_ids=id1,id2,id3

Response:
{
  "runs": ["run-001", "run-002", ...],
  "tasks": [
    {
      "instance_id": "django__django-12345",
      "results": ["pass", "fail", "pass", "missing", "pass"],
      "flakiness": 0.67,
      "trend": "improving",
      "pass_rate": 0.75,
      "first_seen": "run-001",
      "last_changed": "run-004"
    },
    ...
  ],
  "summary": {
    "total_tasks": 150,
    "always_pass": 42,
    "always_fail": 68,
    "flaky": 25,
    "new_passes": 8,
    "new_failures": 7
  }
}
```

---

## Implementation Plan

### Step 1: Create Regression Matrix Module (`src/backend/regression_matrix.py`)

```python
"""Regression matrix: task-by-run pass/fail analysis across multiple runs."""

import json
from pathlib import Path
from collections import defaultdict

def build_regression_matrix(
    results_root: Path,
    run_ids: list[str] | None = None,
    last_n: int = 10,
    agent_filter: str | None = None,
    model_filter: str | None = None,
) -> dict:
    """Build a task x run matrix from historical results.

    Args:
        results_root: Path to results directory
        run_ids: Specific run IDs to compare (mutually exclusive with last_n)
        last_n: Number of most recent runs to include
        agent_filter: Only include runs from this agent
        model_filter: Only include runs using this model

    Returns:
        Structured matrix with per-task flakiness and trends
    """
    # 1. Discover runs
    runs = _discover_runs(results_root, run_ids, last_n, agent_filter, model_filter)

    if len(runs) < 2:
        return {"error": "Need at least 2 runs for comparison", "runs": [], "tasks": []}

    # 2. Load results for each run
    run_results = {}
    for run_id, run_path in runs:
        run_results[run_id] = _load_run_results(run_path)

    # 3. Collect all unique task IDs
    all_tasks = set()
    for results in run_results.values():
        all_tasks.update(results.keys())

    # 4. Build matrix
    run_ids_ordered = [r[0] for r in runs]
    tasks = []

    for task_id in sorted(all_tasks):
        row = _build_task_row(task_id, run_ids_ordered, run_results)
        tasks.append(row)

    # 5. Compute summary
    summary = _compute_summary(tasks)

    # 6. Sort by actionability: flaky first, then regressions, then stable
    tasks.sort(key=lambda t: (
        -t["flakiness"],           # Most flaky first
        t["trend"] == "regressing", # Regressions before improvements
        -t["pass_rate"],           # Higher pass rate first within group
    ), reverse=True)

    return {
        "runs": run_ids_ordered,
        "run_count": len(run_ids_ordered),
        "tasks": tasks,
        "summary": summary,
    }


def _discover_runs(
    results_root: Path,
    run_ids: list[str] | None,
    last_n: int,
    agent_filter: str | None,
    model_filter: str | None,
) -> list[tuple[str, Path]]:
    """Find and sort runs by modification time."""
    runs = []

    if run_ids:
        for rid in run_ids:
            rpath = results_root / rid
            if rpath.is_dir():
                runs.append((rid, rpath))
    else:
        for rpath in results_root.iterdir():
            if not rpath.is_dir():
                continue
            # Check agent/model filters via summary
            if agent_filter or model_filter:
                summary = _read_summary(rpath)
                if agent_filter and summary.get("agent_type") != agent_filter:
                    continue
                if model_filter and summary.get("model") != model_filter:
                    continue
            runs.append((rpath.name, rpath))

        # Sort by mtime descending, take last_n
        runs.sort(key=lambda r: r[1].stat().st_mtime, reverse=True)
        runs = runs[:last_n]
        # Reverse so oldest is first (left-to-right chronological)
        runs.reverse()

    return runs


def _load_run_results(run_path: Path) -> dict[str, str]:
    """Load resolved/unresolved status for each task in a run.

    Returns: {instance_id: "pass" | "fail"}
    """
    results = {}

    # Try agent_output.jsonl first
    for jsonl_name in ["agent_output.jsonl", "results.jsonl", "raw_results.jsonl"]:
        jsonl_path = run_path / jsonl_name
        if jsonl_path.exists():
            for line in jsonl_path.read_text().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                task_id = record.get("instance_id") or record.get("task")
                if not task_id:
                    continue

                resolved = _normalize_resolved(record.get("resolved") or record.get("solved"))
                results[task_id] = "pass" if resolved else "fail"
            break

    return results


def _normalize_resolved(value) -> bool:
    """Normalize various resolved/solved values to boolean."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    if isinstance(value, str):
        return value.lower() in ("true", "yes", "1", "ok", "success", "solved", "passed")
    return False


def _build_task_row(
    task_id: str,
    run_ids: list[str],
    run_results: dict[str, dict[str, str]],
) -> dict:
    """Build a single task's row in the matrix."""
    results = []
    for run_id in run_ids:
        status = run_results.get(run_id, {}).get(task_id, "missing")
        results.append(status)

    # Compute flakiness (number of status transitions / observations)
    non_missing = [r for r in results if r != "missing"]
    if len(non_missing) <= 1:
        flakiness = 0.0
    else:
        transitions = sum(
            1 for i in range(1, len(non_missing))
            if non_missing[i] != non_missing[i-1]
        )
        flakiness = round(transitions / (len(non_missing) - 1), 3)

    # Compute trend
    trend = _compute_trend(non_missing)

    # Pass rate
    passes = sum(1 for r in non_missing if r == "pass")
    pass_rate = round(passes / len(non_missing), 3) if non_missing else 0.0

    return {
        "instance_id": task_id,
        "results": results,
        "flakiness": flakiness,
        "trend": trend,
        "pass_rate": pass_rate,
        "total_observations": len(non_missing),
    }


def _compute_trend(statuses: list[str]) -> str:
    """Determine if a task is improving, regressing, or stable."""
    if len(statuses) < 2:
        return "insufficient_data"

    # Look at the last 3 results vs first 3
    window = min(3, len(statuses) // 2) or 1
    early = statuses[:window]
    late = statuses[-window:]

    early_pass = sum(1 for s in early if s == "pass") / len(early)
    late_pass = sum(1 for s in late if s == "pass") / len(late)

    if late_pass > early_pass + 0.1:
        return "improving"
    elif late_pass < early_pass - 0.1:
        return "regressing"
    else:
        return "stable"


def _compute_summary(tasks: list[dict]) -> dict:
    """Compute aggregate summary statistics."""
    always_pass = sum(1 for t in tasks if t["pass_rate"] == 1.0 and t["total_observations"] > 1)
    always_fail = sum(1 for t in tasks if t["pass_rate"] == 0.0 and t["total_observations"] > 1)
    flaky = sum(1 for t in tasks if t["flakiness"] > 0.3)
    improving = sum(1 for t in tasks if t["trend"] == "improving")
    regressing = sum(1 for t in tasks if t["trend"] == "regressing")

    return {
        "total_tasks": len(tasks),
        "always_pass": always_pass,
        "always_fail": always_fail,
        "flaky": flaky,
        "improving": improving,
        "regressing": regressing,
        "stable": len(tasks) - improving - regressing,
    }


def _read_summary(run_path: Path) -> dict:
    """Read run summary JSON for filtering."""
    for name in ["rebench_v2_autonomous_summary.json", "run_summary.json"]:
        p = run_path / name
        if p.exists():
            try:
                return json.loads(p.read_text())
            except (json.JSONDecodeError, OSError):
                pass
    return {}
```

### Step 2: Add API Endpoint

**In `src/backend/rebench_ui_server.py`, add to `_route_get()` (~line 780):**

```python
if path == "/api/regression-matrix":
    from regression_matrix import build_regression_matrix

    last_n = int(params.get("last", ["10"])[0])
    run_ids_param = params.get("run_ids", [None])[0]
    run_ids = run_ids_param.split(",") if run_ids_param else None
    agent_filter = params.get("agent", [None])[0]
    model_filter = params.get("model", [None])[0]

    matrix = build_regression_matrix(
        results_root=_results_root,
        run_ids=run_ids,
        last_n=min(last_n, 50),  # cap at 50
        agent_filter=agent_filter,
        model_filter=model_filter,
    )
    return self._json(matrix)
```

### Step 3: Frontend — Heatmap Tab

**In `src/ui/index.html`, add a tab button in the main toolbar:**

```html
<button class="mac-icon-btn" id="heatmapBtn" title="Regression Heatmap (h)">
    <svg><!-- grid/heatmap icon --></svg>
</button>
```

**Add the heatmap overlay container:**

```html
<div id="heatmapOverlay" class="heatmap-overlay hidden" role="dialog" aria-modal="true" aria-label="Regression Heatmap">
    <div class="heatmap-content">
        <div class="heatmap-header">
            <h2>Regression Heatmap</h2>
            <div class="heatmap-controls">
                <select id="heatmapRunCount">
                    <option value="5">Last 5 runs</option>
                    <option value="10" selected>Last 10 runs</option>
                    <option value="20">Last 20 runs</option>
                </select>
                <select id="heatmapFilter">
                    <option value="all">All tasks</option>
                    <option value="flaky">Flaky only</option>
                    <option value="regressing">Regressions only</option>
                    <option value="improving">Improving only</option>
                </select>
                <button class="mac-icon-btn" id="heatmapClose">Close</button>
            </div>
        </div>
        <div class="heatmap-summary" id="heatmapSummary"></div>
        <div class="heatmap-grid" id="heatmapGrid"></div>
    </div>
</div>
```

### Step 4: Frontend — Heatmap Rendering

**In `src/ui/app.js`:**

```javascript
async function loadRegressionHeatmap() {
    const count = document.getElementById('heatmapRunCount').value;
    const filter = document.getElementById('heatmapFilter').value;

    const resp = await fetch(`/api/regression-matrix?last=${count}`);
    const data = await resp.json();

    if (data.error) {
        document.getElementById('heatmapGrid').innerHTML =
            `<p style="color:var(--text-tertiary);text-align:center;padding:40px">${escapeHtml(data.error)}</p>`;
        return;
    }

    renderHeatmapSummary(data.summary);
    renderHeatmapGrid(data, filter);
}

function renderHeatmapSummary(summary) {
    const el = document.getElementById('heatmapSummary');
    el.innerHTML = `
        <div class="heatmap-stat"><span class="hm-count">${summary.total_tasks}</span><span class="hm-label">Total Tasks</span></div>
        <div class="heatmap-stat positive"><span class="hm-count">${summary.always_pass}</span><span class="hm-label">Always Pass</span></div>
        <div class="heatmap-stat negative"><span class="hm-count">${summary.always_fail}</span><span class="hm-label">Always Fail</span></div>
        <div class="heatmap-stat warning"><span class="hm-count">${summary.flaky}</span><span class="hm-label">Flaky</span></div>
        <div class="heatmap-stat positive"><span class="hm-count">${summary.improving}</span><span class="hm-label">Improving</span></div>
        <div class="heatmap-stat negative"><span class="hm-count">${summary.regressing}</span><span class="hm-label">Regressing</span></div>
    `;
}

function renderHeatmapGrid(data, filter) {
    const grid = document.getElementById('heatmapGrid');
    let tasks = data.tasks;

    // Apply filter
    if (filter === 'flaky') tasks = tasks.filter(t => t.flakiness > 0.3);
    else if (filter === 'regressing') tasks = tasks.filter(t => t.trend === 'regressing');
    else if (filter === 'improving') tasks = tasks.filter(t => t.trend === 'improving');

    // Build table
    let html = '<table class="heatmap-table"><thead><tr><th>Task</th>';
    for (const run of data.runs) {
        const short = run.length > 12 ? run.slice(-12) : run;
        html += `<th class="hm-run-header" title="${escapeHtml(run)}">${escapeHtml(short)}</th>`;
    }
    html += '<th>Rate</th><th>Flaky</th><th>Trend</th></tr></thead><tbody>';

    for (const task of tasks) {
        html += `<tr><td class="hm-task-id" title="${escapeHtml(task.instance_id)}">${escapeHtml(task.instance_id.split('__').pop() || task.instance_id)}</td>`;

        for (const result of task.results) {
            const cls = result === 'pass' ? 'hm-pass' : result === 'fail' ? 'hm-fail' : 'hm-missing';
            html += `<td class="hm-cell ${cls}"></td>`;
        }

        html += `<td class="hm-rate">${(task.pass_rate * 100).toFixed(0)}%</td>`;
        html += `<td class="hm-flaky">${task.flakiness > 0.3 ? task.flakiness.toFixed(2) : '-'}</td>`;

        const trendIcon = task.trend === 'improving' ? '+' : task.trend === 'regressing' ? '-' : '=';
        const trendClass = task.trend === 'improving' ? 'positive' : task.trend === 'regressing' ? 'negative' : '';
        html += `<td class="hm-trend ${trendClass}">${trendIcon}</td>`;

        html += '</tr>';
    }

    html += '</tbody></table>';
    grid.innerHTML = html;
}
```

### Step 5: CSS for Heatmap

**In `src/ui/styles.css`:**

```css
.heatmap-overlay {
    position: fixed;
    inset: 0;
    z-index: 200;
    background: rgba(0,0,0,0.85);
    display: flex;
    justify-content: center;
    align-items: flex-start;
    padding: 40px;
    overflow-y: auto;
}

.heatmap-content {
    width: 100%;
    max-width: 1200px;
    background: var(--surface);
    border-radius: 12px;
    border: 1px solid var(--stroke);
    padding: 24px;
}

.heatmap-summary {
    display: flex;
    gap: 16px;
    margin-bottom: 20px;
    flex-wrap: wrap;
}

.heatmap-stat {
    background: rgba(255,255,255,0.04);
    border-radius: 8px;
    padding: 12px 16px;
    text-align: center;
    flex: 1;
    min-width: 100px;
}

.hm-count { display: block; font-size: 24px; font-weight: 600; }
.hm-label { font-size: 11px; color: var(--text-tertiary); }
.heatmap-stat.positive .hm-count { color: var(--positive); }
.heatmap-stat.negative .hm-count { color: var(--highlight); }
.heatmap-stat.warning .hm-count { color: #f0a030; }

.heatmap-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
}

.heatmap-table th {
    padding: 6px 4px;
    font-weight: 500;
    color: var(--text-secondary);
    border-bottom: 1px solid var(--stroke);
    font-size: 11px;
}

.hm-cell {
    width: 24px;
    height: 20px;
    padding: 2px;
}

.hm-pass { background: rgba(76, 175, 80, 0.6); }
.hm-fail { background: rgba(244, 67, 54, 0.5); }
.hm-missing { background: rgba(128, 128, 128, 0.15); }

.hm-task-id {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: 11px;
    padding: 4px 8px;
}

.hm-trend.positive { color: var(--positive); }
.hm-trend.negative { color: var(--highlight); }
```

### Step 6: Keyboard Shortcut

**In `src/ui/app.js`, add to keyboard handler:**

```javascript
case 'h':
    if (!isInputFocused) {
        toggleHeatmap();
        e.preventDefault();
    }
    break;
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #1, #13 | God method `_route_get` | New route follows same pattern but with external module |
| CI #4, #12 | Malformed JSONL silently swallowed | `_load_run_results` skips bad lines but matrix shows "missing" |

---

## Success Criteria

- [ ] `GET /api/regression-matrix?last=10` returns within 2 seconds for 150-task runs
- [ ] Heatmap visually distinguishes pass (green), fail (red), missing (gray)
- [ ] Flakiness score correctly identifies oscillating tasks
- [ ] Trend calculation shows improving/regressing/stable
- [ ] Filter dropdown works: all, flaky, regressing, improving
- [ ] Keyboard shortcut `h` toggles heatmap overlay
- [ ] Summary bar shows aggregate counts
