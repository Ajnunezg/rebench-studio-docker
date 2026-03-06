# Agent Plan 05 — Council Replay Dashboard

**Priority:** 5 / 10
**Investigator:** CI #3 — The Council Whisperer
**Estimated Complexity:** Medium-High
**Files to Create:** `src/backend/council_replay.py`
**Files to Modify:** `src/backend/rebench_ui_server.py`, `src/backend/rebench_council.py`, `src/ui/app.js`, `src/ui/index.html`, `src/ui/styles.css`

---

## Mission

Transform the council from a fire-and-forget advisory system into a closed-loop improvement tracker. Users should see which council recommendations recurred across runs, which were implemented, and whether those implementations actually improved the target metrics.

---

## Context & Motivation

### Problems Found by CI #3
1. Duplicated "solved" detection logic between `_row_solved` and `_solved_value`
2. Dead output path in manifest before file exists
3. No schema validation on council plan JSON
4. Harvest polling hammers tmux (600 subprocess spawns / 30 min)
5. Council generates plans but has zero memory of past plans

### Core Problem
The council system produces recommendations, but nobody tracks whether those recommendations are working. If the same tweak appears in 3 consecutive councils, the system is spinning its wheels. Users have no signal for convergence vs. divergence.

---

## Architecture

```
council_replay.py
  |
  +-- scan_council_history()
  |     Reads all council_plan.json across run directories
  |     Keys tweaks by (impacted_module, title)
  |
  +-- compute_tweak_timeline()
  |     Tracks recurrence, implementation status, outcome delta
  |
  +-- build_council_replay()
  |     Produces the full replay report
  |
GET /api/council-replay
  |
  +-- Returns timeline of tweaks with recurrence, delta signals
  |
Frontend: "Council History" tab
  |
  +-- Swimlane visualization
      Each row = a tweak
      Each column = a run
      Cells colored by outcome
```

---

## Implementation Plan

### Step 1: Create Council Replay Module (`src/backend/council_replay.py`)

```python
"""Council Replay: track tweak recommendations across runs."""

import json
from pathlib import Path
from collections import defaultdict

def build_council_replay(
    results_root: Path,
    last_n: int = 20,
) -> dict:
    """Build a timeline of council recommendations across runs.

    Returns:
    {
        "runs": [...],
        "tweaks": [
            {
                "id": "hash-of-module+title",
                "title": "Optimize prompt caching for...",
                "module": "anthropic_caching.py",
                "appearances": [
                    {"run_id": "run-001", "priority": 1, "confidence": "high"},
                    {"run_id": "run-003", "priority": 2, "confidence": "medium"},
                ],
                "recurrence_count": 3,
                "first_seen": "run-001",
                "last_seen": "run-005",
                "status": "recurring",  # "resolved" | "recurring" | "new" | "one-time"
                "delta_signal": {
                    "metric": "pass_rate",
                    "before": 0.42,
                    "after": 0.48,
                    "direction": "improved"
                }
            },
            ...
        ],
        "summary": {
            "total_tweaks_seen": 42,
            "resolved": 12,
            "recurring": 8,
            "escalated": 3,  # appeared 3+ times
        }
    }
    """
    # 1. Discover runs with council artifacts
    runs = _discover_council_runs(results_root, last_n)

    if not runs:
        return {"runs": [], "tweaks": [], "summary": {"total_tweaks_seen": 0}}

    # 2. Extract tweaks from each run's council_plan.json
    tweak_registry = defaultdict(list)  # tweak_key -> list of appearances
    run_metrics = {}  # run_id -> {pass_rate, resolved_count, ...}

    for run_id, run_path in runs:
        plan = _load_council_plan(run_path)
        metrics = _load_run_metrics(run_path)
        run_metrics[run_id] = metrics

        if plan and "ranked_tweaks" in plan:
            for i, tweak in enumerate(plan["ranked_tweaks"]):
                key = _tweak_key(tweak)
                tweak_registry[key].append({
                    "run_id": run_id,
                    "priority": i + 1,
                    "title": tweak.get("title", "Untitled"),
                    "module": tweak.get("impacted_module", "unknown"),
                    "confidence": tweak.get("confidence", "unknown"),
                    "rationale": tweak.get("rationale", ""),
                    "evidence_refs": tweak.get("evidence_refs", []),
                })

    # 3. Build tweak timeline
    run_ids = [r[0] for r in runs]
    tweaks = []

    for key, appearances in tweak_registry.items():
        tweak = _build_tweak_entry(key, appearances, run_ids, run_metrics)
        tweaks.append(tweak)

    # Sort: escalated first, then by recurrence count descending
    tweaks.sort(key=lambda t: (
        t["status"] != "escalated",
        t["status"] != "recurring",
        -t["recurrence_count"],
    ))

    # 4. Summary
    summary = {
        "total_tweaks_seen": len(tweaks),
        "resolved": sum(1 for t in tweaks if t["status"] == "resolved"),
        "recurring": sum(1 for t in tweaks if t["status"] == "recurring"),
        "escalated": sum(1 for t in tweaks if t["status"] == "escalated"),
        "new": sum(1 for t in tweaks if t["status"] == "new"),
        "one_time": sum(1 for t in tweaks if t["status"] == "one-time"),
    }

    return {
        "runs": run_ids,
        "tweaks": tweaks,
        "summary": summary,
    }


def _tweak_key(tweak: dict) -> str:
    """Generate a stable key for a tweak by module + normalized title."""
    import hashlib
    module = (tweak.get("impacted_module") or "").lower().strip()
    title = (tweak.get("title") or "").lower().strip()
    raw = f"{module}::{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def _build_tweak_entry(
    key: str,
    appearances: list[dict],
    run_ids: list[str],
    run_metrics: dict,
) -> dict:
    """Build a single tweak's timeline entry with delta signal."""
    first_run = appearances[0]["run_id"]
    last_run = appearances[-1]["run_id"]
    recurrence = len(appearances)

    # Determine status
    first_idx = run_ids.index(first_run) if first_run in run_ids else 0
    last_idx = run_ids.index(last_run) if last_run in run_ids else len(run_ids) - 1

    if recurrence >= 3:
        status = "escalated"
    elif last_idx < len(run_ids) - 2 and recurrence > 1:
        # Hasn't appeared in last 2 runs and appeared multiple times -> likely resolved
        status = "resolved"
    elif last_idx == len(run_ids) - 1 and recurrence == 1:
        status = "new"
    elif recurrence == 1:
        status = "one-time"
    else:
        status = "recurring"

    # Compute delta signal: compare metrics before first appearance vs after last
    delta_signal = _compute_delta(first_run, last_run, run_ids, run_metrics)

    # Build per-run presence map
    presence = []
    for run_id in run_ids:
        match = next((a for a in appearances if a["run_id"] == run_id), None)
        if match:
            presence.append({
                "run_id": run_id,
                "present": True,
                "priority": match["priority"],
                "confidence": match["confidence"],
            })
        else:
            presence.append({"run_id": run_id, "present": False})

    return {
        "id": key,
        "title": appearances[0]["title"],
        "module": appearances[0]["module"],
        "appearances": appearances,
        "presence": presence,
        "recurrence_count": recurrence,
        "first_seen": first_run,
        "last_seen": last_run,
        "status": status,
        "delta_signal": delta_signal,
    }


def _compute_delta(
    first_run: str, last_run: str,
    run_ids: list[str], run_metrics: dict,
) -> dict | None:
    """Compute metric delta between the run before first appearance and the run after last."""
    first_idx = run_ids.index(first_run) if first_run in run_ids else None
    last_idx = run_ids.index(last_run) if last_run in run_ids else None

    if first_idx is None or last_idx is None:
        return None

    # Get "before" metrics: run before first appearance
    before_idx = first_idx - 1 if first_idx > 0 else first_idx
    # Get "after" metrics: run after last appearance
    after_idx = last_idx + 1 if last_idx < len(run_ids) - 1 else last_idx

    before = run_metrics.get(run_ids[before_idx], {})
    after = run_metrics.get(run_ids[after_idx], {})

    before_rate = before.get("pass_rate")
    after_rate = after.get("pass_rate")

    if before_rate is None or after_rate is None:
        return None

    delta = after_rate - before_rate
    direction = "improved" if delta > 0.01 else "regressed" if delta < -0.01 else "unchanged"

    return {
        "metric": "pass_rate",
        "before": round(before_rate, 4),
        "after": round(after_rate, 4),
        "delta": round(delta, 4),
        "direction": direction,
    }


def _discover_council_runs(results_root: Path, last_n: int) -> list[tuple[str, Path]]:
    """Find runs that have council artifacts."""
    runs = []
    for rpath in results_root.iterdir():
        if not rpath.is_dir():
            continue
        council_dir = rpath / "council"
        if not council_dir.is_dir():
            continue
        plan_path = council_dir / "council_plan.json"
        if plan_path.exists():
            runs.append((rpath.name, rpath))

    runs.sort(key=lambda r: r[1].stat().st_mtime, reverse=True)
    runs = runs[:last_n]
    runs.reverse()
    return runs


def _load_council_plan(run_path: Path) -> dict | None:
    """Load council_plan.json from a run's council directory."""
    plan_path = run_path / "council" / "council_plan.json"
    if not plan_path.exists():
        return None
    try:
        return json.loads(plan_path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def _load_run_metrics(run_path: Path) -> dict:
    """Load run metrics for delta computation."""
    for name in ["rebench_v2_autonomous_summary.json", "run_summary.json"]:
        p = run_path / name
        if p.exists():
            try:
                data = json.loads(p.read_text())
                resolved = data.get("resolved_count", 0)
                total = data.get("total_count", 0) or data.get("task_count", 0)
                return {
                    "pass_rate": resolved / total if total > 0 else 0.0,
                    "resolved_count": resolved,
                    "total_count": total,
                }
            except (json.JSONDecodeError, OSError, ZeroDivisionError):
                pass
    return {}
```

### Step 2: Fix Solved Detection Inconsistency

**In `src/backend/rebench_council.py`, unify `_row_solved`:**

```python
# Replace the local _row_solved with a canonical import
from regression_matrix import _normalize_resolved

def _row_solved(row: dict) -> bool:
    """Canonical solved/resolved check — shared across codebase."""
    return _normalize_resolved(row.get("resolved") or row.get("solved"))
```

This fixes CI #3 finding 1 (duplicated "solved" detection with divergent string sets).

### Step 3: Add Council Plan Schema Validation

**In `src/backend/rebench_council.py`, add before `build_implementation_prompt()` (~line 440):**

```python
def _validate_council_plan(plan_data: dict) -> list[str]:
    """Validate council plan JSON against expected schema."""
    errors = []
    if "ranked_tweaks" not in plan_data:
        errors.append("Missing 'ranked_tweaks' key")
    elif not isinstance(plan_data["ranked_tweaks"], list):
        errors.append("'ranked_tweaks' must be a list")
    else:
        for i, tweak in enumerate(plan_data["ranked_tweaks"]):
            if not isinstance(tweak, dict):
                errors.append(f"Tweak {i} is not a dict")
                continue
            if "title" not in tweak:
                errors.append(f"Tweak {i} missing 'title'")
            if "impacted_module" not in tweak:
                errors.append(f"Tweak {i} missing 'impacted_module'")
    return errors
```

### Step 4: Add API Endpoint

**In `src/backend/rebench_ui_server.py`, add to `_route_get()`:**

```python
if path == "/api/council-replay":
    from council_replay import build_council_replay
    last_n = int(params.get("last", ["20"])[0])
    replay = build_council_replay(_results_root, last_n=min(last_n, 50))
    return self._json(replay)
```

### Step 5: Frontend — Council History Tab

**In `src/ui/index.html`, add tab button and overlay (similar to heatmap pattern).**

**In `src/ui/app.js`, add swimlane rendering:**

```javascript
function renderCouncilReplay(data) {
    const container = document.getElementById('councilGrid');

    let html = '<div class="council-swimlanes">';

    for (const tweak of data.tweaks) {
        const statusClass = `council-${tweak.status}`;
        const delta = tweak.delta_signal;
        const deltaHtml = delta
            ? `<span class="council-delta ${delta.direction}">${delta.direction === 'improved' ? '+' : ''}${(delta.delta * 100).toFixed(1)}%</span>`
            : '';

        html += `<div class="council-row ${statusClass}">`;
        html += `<div class="council-label">
            <span class="council-title">${escapeHtml(tweak.title)}</span>
            <span class="council-module">${escapeHtml(tweak.module)}</span>
            ${deltaHtml}
        </div>`;
        html += `<div class="council-cells">`;

        for (const p of tweak.presence) {
            const cls = p.present
                ? (tweak.status === 'escalated' ? 'cell-escalated'
                   : tweak.status === 'resolved' ? 'cell-resolved'
                   : 'cell-present')
                : 'cell-absent';
            const title = p.present ? `Priority: ${p.priority}, Confidence: ${p.confidence}` : 'Not recommended';
            html += `<div class="council-cell ${cls}" title="${escapeHtml(title)}">
                ${p.present ? p.priority : ''}
            </div>`;
        }

        html += `</div></div>`;
    }

    html += '</div>';
    container.innerHTML = html;
}
```

### Step 6: Reduce Harvest Polling Overhead

**In `src/backend/dmux_top_dispatch.py`, replace constant 3s polling (~line 192):**

```python
# Adaptive polling with exponential backoff
poll_interval = 3.0
max_interval = 30.0
elapsed = 0

while elapsed < timeout:
    time.sleep(poll_interval)
    elapsed += poll_interval

    excerpt = _capture_pane_excerpt(pane_id)
    if _DONE_MARKER in excerpt:
        break

    # Back off: after 60s, slow down polling
    if elapsed > 60 and poll_interval < max_interval:
        poll_interval = min(poll_interval * 1.5, max_interval)
```

This reduces 600 tmux spawns to ~60 (CI #3 finding 4).

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #3, #1 | Duplicated "solved" detection | Shared `_normalize_resolved()` |
| CI #3, #4 | 600 tmux spawns / 30 min | Adaptive backoff polling |
| CI #3, #6 | No schema validation on council plan | `_validate_council_plan()` |
| CI #3, #2 | Dead output path in manifest | Remove path from manifest until written |

---

## Success Criteria

- [ ] `/api/council-replay` returns timeline across last N runs
- [ ] Escalated tweaks (3+ recurrences) visually highlighted
- [ ] Delta signal shows pass-rate change after tweak appearance
- [ ] Swimlane cells colored: red=escalated, green=resolved, blue=present, gray=absent
- [ ] Harvest polling reduced from 600 to ~60 subprocess spawns
- [ ] Solved detection is consistent across council and backlog builder
