# Plan 04 — Run Regression Heatmap

**Priority:** 4
**Investigator:** #1 — The API Surgeon
**Mission:** Provide a task-by-run matrix endpoint that reveals flakiness, true regressions, and true improvements across N runs — transforming the tool from "run viewer" into "agent improvement workbench."

---

## Problem Statement

The existing `/api/diff` compares exactly 2 runs. But agent improvement is iterative — users need to see patterns across 5, 10, 20 runs:
- Which tasks are reliably solved? (stable wins — don't touch these)
- Which are reliably failing? (focus improvement here)
- Which flip between pass/fail? (flaky — may be environmental, not agent quality)
- Which recently started failing? (regressions — urgent)
- Which recently started passing? (improvements — celebrate and protect)

## Deliverables

### 1. New Module: `src/backend/regression_matrix.py` (~200 lines)

```python
def build_regression_matrix(
    results_root: Path,
    run_ids: list[str] | None = None,
    last_n: int | None = None,
    agent_filter: str | None = None,
    model_filter: str | None = None,
) -> dict:
    """Build a task-by-run regression matrix.

    Returns:
        {
            "run_ids": ["run-001", "run-002", ...],  # columns, chronological
            "run_metadata": [{"id": ..., "date": ..., "agent": ..., "model": ...}, ...],
            "tasks": [
                {
                    "instance_id": "django__django-12345",
                    "cells": ["pass", "fail", "pass", "missing", "pass"],
                    "flakiness_score": 0.5,    # transitions / observations
                    "trend": "improving",       # improving | regressing | stable | flaky
                    "first_seen": "run-001",
                    "last_status": "pass",
                    "pass_rate": 0.6,
                    "streak": 2,               # consecutive same-status count
                    "category": "django",
                },
                ...
            ],
            "summary": {
                "total_tasks": 150,
                "stable_pass": 45,
                "stable_fail": 60,
                "improving": 12,
                "regressing": 8,
                "flaky": 25,
            }
        }
    """
```

**Implementation:**

```python
def build_regression_matrix(results_root, run_ids=None, last_n=None,
                             agent_filter=None, model_filter=None):
    # 1. Enumerate runs, apply filters, sort chronologically
    runs = _enumerate_and_filter(results_root, run_ids, last_n, agent_filter, model_filter)

    # 2. For each run, load result JSONL and extract task -> pass/fail mapping
    run_results = {}  # run_id -> {task_id: "pass" | "fail"}
    for run in runs:
        run_results[run["id"]] = _load_task_results(run["run_root"])

    # 3. Collect all unique task IDs across all runs
    all_tasks = set()
    for results in run_results.values():
        all_tasks.update(results.keys())

    # 4. Build matrix rows
    ordered_run_ids = [r["id"] for r in runs]
    task_rows = []
    for task_id in sorted(all_tasks):
        cells = []
        for rid in ordered_run_ids:
            status = run_results[rid].get(task_id, "missing")
            cells.append(status)

        row = {
            "instance_id": task_id,
            "cells": cells,
            "flakiness_score": _compute_flakiness(cells),
            "trend": _compute_trend(cells),
            "pass_rate": _compute_pass_rate(cells),
            "streak": _compute_streak(cells),
            "first_seen": _first_non_missing(cells, ordered_run_ids),
            "last_status": _last_non_missing_status(cells),
            "category": _extract_category(task_id),
        }
        task_rows.append(row)

    # 5. Compute summary
    summary = _compute_summary(task_rows)

    return {
        "run_ids": ordered_run_ids,
        "run_metadata": [_run_meta(r) for r in runs],
        "tasks": task_rows,
        "summary": summary,
    }


def _compute_flakiness(cells: list[str]) -> float:
    """Ratio of status transitions to observations. 0 = stable, 1 = every run flips."""
    non_missing = [c for c in cells if c != "missing"]
    if len(non_missing) < 2:
        return 0.0
    transitions = sum(1 for a, b in zip(non_missing, non_missing[1:]) if a != b)
    return round(transitions / (len(non_missing) - 1), 3)


def _compute_trend(cells: list[str]) -> str:
    """Determine trend from recent cells."""
    non_missing = [c for c in cells if c != "missing"]
    if len(non_missing) < 2:
        return "stable"

    # Look at last 3 results
    recent = non_missing[-3:]
    if all(c == "pass" for c in recent):
        if non_missing[0] == "fail":
            return "improving"
        return "stable"
    if all(c == "fail" for c in recent):
        if non_missing[0] == "pass":
            return "regressing"
        return "stable"

    flakiness = _compute_flakiness(cells)
    if flakiness > 0.4:
        return "flaky"

    # Check if trending in a direction
    passes_first_half = sum(1 for c in non_missing[:len(non_missing)//2] if c == "pass")
    passes_second_half = sum(1 for c in non_missing[len(non_missing)//2:] if c == "pass")
    if passes_second_half > passes_first_half:
        return "improving"
    elif passes_second_half < passes_first_half:
        return "regressing"

    return "stable"
```

### 2. API Endpoint

**File:** `src/backend/rebench_ui_server.py` — add to `_route_get`

```python
if path.startswith("/api/regression-matrix"):
    run_ids = params.get("run_ids", [None])[0]
    last_n = params.get("last", [None])[0]
    agent = params.get("agent", [None])[0]
    model = params.get("model", [None])[0]

    matrix = build_regression_matrix(
        results_root,
        run_ids=run_ids.split(",") if run_ids else None,
        last_n=int(last_n) if last_n else 10,
        agent_filter=agent,
        model_filter=model,
    )
    self._json_ok(matrix)
    return
```

### 3. Frontend: Heatmap Visualization

**File:** `src/ui/app.js` — new function `renderRegressionHeatmap()`

Add a "Heatmap" tab/button in the main toolbar that opens a full-width heatmap view:

```javascript
async function loadRegressionHeatmap() {
    const params = new URLSearchParams({ last: '10' });
    // Apply current filters if set
    if (state.agentFilter) params.set('agent', state.agentFilter);
    if (state.modelFilter) params.set('model', state.modelFilter);

    const res = await fetch(`/api/regression-matrix?${params}`);
    const matrix = await res.json();
    renderRegressionHeatmap(matrix);
}

function renderRegressionHeatmap(matrix) {
    const container = document.getElementById('heatmapContainer');
    container.innerHTML = '';

    // Summary bar
    const summaryBar = document.createElement('div');
    summaryBar.className = 'heatmap-summary';
    summaryBar.innerHTML = `
        <span class="hm-stat hm-stable-pass">${matrix.summary.stable_pass} stable pass</span>
        <span class="hm-stat hm-stable-fail">${matrix.summary.stable_fail} stable fail</span>
        <span class="hm-stat hm-improving">${matrix.summary.improving} improving</span>
        <span class="hm-stat hm-regressing">${matrix.summary.regressing} regressing</span>
        <span class="hm-stat hm-flaky">${matrix.summary.flaky} flaky</span>
    `;
    container.appendChild(summaryBar);

    // Sort controls: by flakiness, by trend, by name
    // Filter controls: show only regressions, only flaky, etc.

    // Heatmap grid
    const table = document.createElement('table');
    table.className = 'heatmap-table';

    // Header row: run IDs
    const thead = document.createElement('thead');
    const headerRow = document.createElement('tr');
    headerRow.innerHTML = '<th class="hm-task-col">Task</th>' +
        matrix.run_metadata.map(r =>
            `<th class="hm-run-col" title="${escapeHtml(r.agent)} / ${escapeHtml(r.model)}">${escapeHtml(r.id.slice(-8))}</th>`
        ).join('') +
        '<th>Trend</th><th>Flakiness</th>';
    thead.appendChild(headerRow);
    table.appendChild(thead);

    // Body: one row per task
    const tbody = document.createElement('tbody');
    for (const task of matrix.tasks) {
        const tr = document.createElement('tr');
        tr.className = `hm-row hm-trend-${task.trend}`;

        // Task name (truncated)
        const taskName = task.instance_id.length > 30
            ? '...' + task.instance_id.slice(-27)
            : task.instance_id;

        let cells = `<td class="hm-task-col" title="${escapeHtml(task.instance_id)}">${escapeHtml(taskName)}</td>`;

        // Status cells
        for (const cell of task.cells) {
            const cls = cell === 'pass' ? 'hm-pass' :
                        cell === 'fail' ? 'hm-fail' : 'hm-missing';
            cells += `<td class="hm-cell ${cls}"></td>`;
        }

        // Trend indicator
        const trendIcon = {
            improving: '&#x2197;',   // arrow up-right
            regressing: '&#x2198;',  // arrow down-right
            stable: '&#x2192;',      // arrow right
            flaky: '&#x21C4;',       // left-right arrows
        }[task.trend] || '';
        cells += `<td class="hm-trend">${trendIcon} ${task.trend}</td>`;

        // Flakiness score as mini bar
        const flakePct = Math.round(task.flakiness_score * 100);
        cells += `<td class="hm-flakiness">
            <div class="flakiness-bar" style="width:${flakePct}%"></div>
            ${flakePct}%
        </td>`;

        tr.innerHTML = cells;
        tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    container.appendChild(table);
}
```

**File:** `src/ui/index.html`

Add heatmap container and toolbar button:

```html
<!-- In main toolbar -->
<button class="mac-icon-btn" id="heatmapBtn" title="Regression Heatmap">
    <!-- grid icon SVG -->
</button>

<!-- New container, hidden by default -->
<div id="heatmapContainer" class="heatmap-container hidden"></div>
```

**File:** `src/ui/styles.css`

```css
.heatmap-container {
    padding: 16px;
    overflow: auto;
}
.heatmap-table {
    border-collapse: collapse;
    font-size: 12px;
    width: 100%;
}
.heatmap-table th, .heatmap-table td {
    padding: 3px 6px;
    border: 1px solid rgba(255,255,255,0.06);
}
.hm-cell {
    width: 24px;
    height: 20px;
    min-width: 24px;
}
.hm-pass { background: rgba(52, 199, 89, 0.7); }
.hm-fail { background: rgba(255, 69, 58, 0.7); }
.hm-missing { background: rgba(128, 128, 128, 0.15); }
.hm-trend-improving { border-left: 3px solid var(--positive); }
.hm-trend-regressing { border-left: 3px solid var(--negative, #ff453a); }
.hm-trend-flaky { border-left: 3px solid var(--warning, #f0a030); }
.heatmap-summary {
    display: flex;
    gap: 16px;
    margin-bottom: 12px;
    font-size: 13px;
}
.hm-stat { padding: 4px 10px; border-radius: 6px; }
.hm-stable-pass { background: rgba(52,199,89,0.15); color: var(--positive); }
.hm-stable-fail { background: rgba(255,69,58,0.15); color: var(--negative, #ff453a); }
.hm-improving { background: rgba(50,150,255,0.15); color: var(--accent); }
.hm-regressing { background: rgba(255,150,50,0.15); color: var(--warning, #f0a030); }
.hm-flaky { background: rgba(200,200,50,0.15); color: #c8c832; }
.flakiness-bar {
    height: 4px;
    background: var(--warning, #f0a030);
    border-radius: 2px;
    display: inline-block;
    vertical-align: middle;
    margin-right: 4px;
}
```

---

## Bug Fixes Included

| Bug | Fix |
|-----|-----|
| CI#1-13: God method `_route_get` | New route is self-contained, delegating to `regression_matrix.py` |
| CI#1-8: Redundant stat() calls | `_enumerate_and_filter` captures mtime during initial scan |
| CI#3-1: Duplicated "solved" detection | `regression_matrix.py` uses a single canonical `_is_solved()` function that accepts all valid strings |

---

## Testing Strategy

1. Unit test `_compute_flakiness` with known cell sequences
2. Unit test `_compute_trend` with improving/regressing/stable/flaky patterns
3. Unit test `build_regression_matrix` with fixture run directories
4. Manual test: run 5 agents with overlapping tasks, verify heatmap renders correctly
5. Visual test: verify color coding is distinguishable for colorblind users

## Estimated Scope

- New files: 1 (`regression_matrix.py`, ~200 lines)
- Modified files: 3 (`rebench_ui_server.py`, `app.js`, `styles.css`, `index.html`)
- Complexity: Medium — data aggregation logic is straightforward, UI rendering is the bulk
