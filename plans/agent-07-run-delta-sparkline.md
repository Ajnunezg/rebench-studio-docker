# Agent Plan 07 — Run Delta Sparkline Timeline

**Priority:** 7 / 10
**Investigator:** CI #6 — The UX Detective
**Estimated Complexity:** Medium
**Files to Create:** None
**Files to Modify:** `src/backend/leaderboard.py`, `src/backend/rebench_ui_server.py`, `src/ui/app.js`, `src/ui/index.html`, `src/ui/styles.css`

---

## Mission

Add inline SVG sparklines to the leaderboard showing pass-rate trajectory across recent runs for the same agent+model combination. Fix the most critical security and UX bugs found in the frontend. Turn the leaderboard from a static snapshot into a temporal narrative.

---

## Context & Motivation

### Frontend Bugs to Fix (CI #6)
1. **XSS via `innerHTML`** — error messages interpolated without `escapeHtml()` (CRITICAL)
2. **XSS in schedule cards** — `formatNextRun`/`formatLastRun` output unescaped
3. Clipboard API failure unhandled — toast fires even on failure
4. `renderLive()` polls wrong run during selection transitions
5. Full sidebar rebuild on every render including j/k navigation
6. `moveFocus` navigates invisible runs when filter matches zero
7. Hardcoded 1-second delay after run launch
8. Comparison overlay lacks ARIA role
9. Missing delete/trash in frontend
10. No loading indicator on run selection

### Core UX Gap
The leaderboard's `trend_direction` is a single-point delta arrow. Users can't see trajectory — is the agent improving steadily, oscillating, or plateauing?

---

## Implementation Plan

### Step 1: Fix XSS Vulnerabilities (CRITICAL)

**In `src/ui/app.js`:**

Fix the error message XSS at ~line 579:
```javascript
// BEFORE (XSS vulnerable):
// runListEl.innerHTML = `...Failed to load runs: ${err.message}...`;

// AFTER (escaped):
runListEl.innerHTML = `<p style="color:var(--text-tertiary);font-size:13px;text-align:center;padding:20px;">
    Failed to load runs: ${escapeHtml(err.message)}
</p>`;
```

Fix schedule card XSS at ~line 1781-1804:
```javascript
// Escape formatNextRun and formatLastRun output
const nextRunHtml = escapeHtml(formatNextRun(sched));
const lastRunHtml = escapeHtml(formatLastRun(sched));

// Escape sched.id in data attributes
const schedId = escapeHtml(sched.id);
```

Fix similar patterns at ~line 1809 (schedulesList error).

### Step 2: Fix Clipboard Handling

**In `src/ui/app.js`, fix ~line 292:**
```javascript
// BEFORE:
// navigator.clipboard.writeText(fullPath);
// showToast('Path copied');

// AFTER:
navigator.clipboard.writeText(fullPath)
    .then(() => showToast('Path copied'))
    .catch(() => showToast('Copy failed — check browser permissions'));
```

Apply same pattern to lines ~1006 and ~1064.

### Step 3: Fix `moveFocus` Navigating Invisible Runs

**In `src/ui/app.js`, fix ~line 858:**
```javascript
// BEFORE:
// const list = state.filteredRuns.length ? state.filteredRuns : state.runs;

// AFTER: If a filter is active, ONLY navigate filtered results (even if empty)
const isFilterActive = document.getElementById('searchInput')?.value?.trim().length > 0;
const list = isFilterActive ? state.filteredRuns : state.runs;
if (list.length === 0) return; // nothing to navigate
```

### Step 4: Fix `renderLive()` Race Condition

**In `src/ui/app.js`, fix ~line 448:**
```javascript
function renderLive() {
    // Capture the run ID at the time this tick was scheduled
    const targetRunId = state.selectedRunId;
    if (!targetRunId) return;

    fetch(`/api/run?id=${encodeURIComponent(targetRunId)}`)
        .then(r => r.json())
        .then(data => {
            // Verify we're still looking at the same run
            if (state.selectedRunId !== targetRunId) return;
            // ... rest of rendering
        })
        .catch(() => {});
}
```

### Step 5: Optimize Sidebar Rendering for j/k Navigation

**In `src/ui/app.js`, modify `moveFocus` (~line 861):**

Instead of calling `renderRunRows()` (which rebuilds entire DOM), toggle CSS classes:

```javascript
function moveFocus(direction) {
    const list = isFilterActive ? state.filteredRuns : state.runs;
    if (list.length === 0) return;

    // Remove focus from previous
    const prevEl = document.querySelector('.run-row.focused');
    if (prevEl) prevEl.classList.remove('focused');

    // Calculate new index
    const currentIdx = list.findIndex(r => r.run_id === state.focusedRunId);
    const newIdx = direction === 'down'
        ? Math.min(currentIdx + 1, list.length - 1)
        : Math.max(currentIdx - 1, 0);

    state.focusedRunId = list[newIdx].run_id;

    // Add focus to new
    const newEl = document.querySelector(`[data-run-id="${CSS.escape(state.focusedRunId)}"]`);
    if (newEl) {
        newEl.classList.add('focused');
        newEl.scrollIntoView({ block: 'nearest' });
    }
}
```

This eliminates full sidebar teardown/rebuild on every keypress.

### Step 6: Add ARIA to Comparison Overlay

**In `src/ui/index.html`, fix the comparison overlay (~line 414):**
```html
<div id="comparisonOverlay" class="comparison-overlay hidden"
     role="dialog" aria-modal="true" aria-label="Run Comparison">
```

### Step 7: Replace Launch Delay with Polling

**In `src/ui/app.js`, fix ~line 823:**
```javascript
// BEFORE:
// setTimeout(() => { loadRuns(); selectRun(runId); }, 1000);

// AFTER: Poll until the run appears
async function waitForRun(runId, maxAttempts = 10) {
    for (let i = 0; i < maxAttempts; i++) {
        await loadRuns();
        if (state.runs.find(r => r.run_id === runId)) {
            selectRun(runId);
            return;
        }
        await new Promise(r => setTimeout(r, 500));
    }
    showToast('Run started but not yet visible — refresh to check');
}
waitForRun(runId);
```

### Step 8: Add `pass_rate_history` to Leaderboard API

**In `src/backend/leaderboard.py`, enhance `build_leaderboard()` response:**

```python
def _add_pass_rate_history(entries: list[dict], results_root: Path) -> list[dict]:
    """Add pass_rate_history array to each entry for sparkline rendering."""
    # Group runs by agent+model
    history_cache = {}

    for run_dir in sorted(results_root.iterdir(), key=lambda p: p.stat().st_mtime):
        if not run_dir.is_dir():
            continue
        summary = _read_run_summary(run_dir)
        if not summary:
            continue

        key = f"{summary.get('agent_type', '')}::{summary.get('model', '')}"
        resolved = summary.get("resolved_count", 0)
        total = summary.get("total_count", 0)

        if total > 0:
            if key not in history_cache:
                history_cache[key] = []
            history_cache[key].append({
                "run_id": run_dir.name,
                "pass_rate": round(resolved / total, 4),
            })

    # Attach to entries
    for entry in entries:
        key = f"{entry.get('agent_type', '')}::{entry.get('model', '')}"
        entry["pass_rate_history"] = history_cache.get(key, [])[-10:]

    return entries
```

### Step 9: Frontend Sparkline on Leaderboard Rows

**In `src/ui/app.js`, add sparkline rendering:**

```javascript
function renderPassRateSparkline(history) {
    if (!history || history.length < 2) return '';

    const w = 50, h = 16, pad = 1;
    const rates = history.map(h => h.pass_rate);
    const min = Math.min(...rates);
    const max = Math.max(...rates);
    const range = max - min || 0.01;

    const pts = rates.map((v, i) => {
        const x = pad + (i / (rates.length - 1)) * (w - pad * 2);
        const y = h - pad - ((v - min) / range) * (h - pad * 2);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');

    const improving = rates[rates.length - 1] > rates[0];
    const color = improving ? 'var(--positive)' : 'var(--highlight)';

    // Last point as a dot
    const lastPt = pts.split(' ').pop().split(',');

    return `<svg width="${w}" height="${h}" class="sparkline" aria-label="Pass rate trend">
        <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="1.5" fill="${color}"/>
    </svg>`;
}
```

**In the leaderboard table rendering, replace the single-arrow trend with sparkline:**

```javascript
// Replace: <td>${entry.trend_direction === 'up' ? '↑' : entry.trend_direction === 'down' ? '↓' : '→'}</td>
// With:
<td>${renderPassRateSparkline(entry.pass_rate_history)}</td>
```

### Step 10: Add Delete/Trash Button to Sidebar

**In `src/ui/app.js`, add to run row context actions:**

```javascript
function deleteRun(runId) {
    if (!confirm(`Move run "${runId}" to trash?`)) return;

    fetch(`/api/run/${encodeURIComponent(runId)}`, { method: 'DELETE' })
        .then(r => {
            if (!r.ok) throw new Error(`Delete failed: ${r.status}`);
            return r.json();
        })
        .then(() => {
            showToast('Run moved to trash');
            loadRuns();
        })
        .catch(err => showToast(escapeHtml(err.message)));
}
```

Add a delete icon button in each run row's action area.

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #6, #1 | **XSS via innerHTML** | `escapeHtml()` on all dynamic content |
| CI #6, #2 | **XSS in schedule cards** | Escape `formatNextRun`/`formatLastRun` |
| CI #6, #3 | Clipboard failure unhandled | `.then()/.catch()` chain |
| CI #6, #4 | `renderLive()` polls wrong run | Capture `targetRunId` at tick time |
| CI #6, #9 | Full sidebar rebuild on j/k | Toggle CSS classes instead |
| CI #6, #14 | No delete button in frontend | `deleteRun()` function |
| CI #6, #16 | `moveFocus` navigates invisible runs | Check `isFilterActive` |
| CI #6, #22 | Hardcoded 1s delay after launch | Poll-until-visible loop |
| CI #6, #23 | Comparison overlay lacks ARIA | Add role/modal/label |

---

## Testing Strategy

1. **XSS test** — inject `<script>alert(1)</script>` into error response, verify it renders as text
2. **Sparkline visual test** — verify rendering with 2, 5, 10 data points
3. **Keyboard nav test** — j/k with active search filter, verify no invisible-run navigation
4. **Race condition test** — rapidly switch runs during live polling, verify no cross-contamination
5. **Delete test** — delete run, verify sidebar refresh, verify trash directory contains run

---

## Success Criteria

- [ ] Zero XSS vulnerabilities in `innerHTML` usage (all dynamic content escaped)
- [ ] Leaderboard rows show 50x16px sparkline with pass-rate trajectory
- [ ] Green sparkline = improving; red = regressing
- [ ] j/k navigation toggles CSS class only (no full DOM rebuild)
- [ ] Delete button works and shows confirmation dialog
- [ ] Comparison overlay has proper ARIA attributes
- [ ] No hardcoded timeouts for run-launch feedback
