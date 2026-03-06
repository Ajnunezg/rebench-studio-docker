# Agent Plan 06 — Cost Efficiency Sparkline

**Priority:** 6 / 10
**Investigator:** CI #4 — The Data Alchemist
**Estimated Complexity:** Medium
**Files to Create:** None
**Files to Modify:** `src/backend/cost_tracker.py`, `src/backend/leaderboard.py`, `src/backend/rebench_ui_server.py`, `src/ui/app.js`, `src/ui/styles.css`

---

## Mission

Fix the critical cost double-counting bug, expand model pricing coverage, and add a cost-per-resolved-task efficiency metric with sparkline visualization on leaderboard rows. Answer the question every benchmark user cares about: "Is my agent getting better results AND doing it more efficiently?"

---

## Context & Motivation

### Critical Bug Found by CI #4 (Finding 1)
`input_tokens` from the Anthropic API includes cache-read tokens in the total. The cost calculation charges `input_tokens` at full input price AND then charges `cache_read_tokens` at cache-read price. **Cached tokens are billed twice.** This inflates all reported costs.

### Other Findings
2. Cache savings formula also wrong due to double-count
3. Only 4 models priced — `o3-mini`, `o1`, `o3`, `deepseek` missing
4. `cache_creation_input_tokens` cost ignored (25% surcharge)
5. Substring model matching relies on fragile dict insertion order
6. Leaderboard cache only avoids filesystem reads, recomputes everything else

---

## Implementation Plan

### Step 1: Fix the Critical Cost Double-Counting Bug

**In `src/backend/cost_tracker.py`, fix `compute_cost()` (~line 121):**

```python
def compute_cost(summary: dict) -> dict:
    """Compute cost from token usage summary.

    IMPORTANT: Anthropic's API includes cache_read tokens in input_tokens total.
    We must subtract cache_read_tokens before computing input cost to avoid double-counting.
    """
    model = summary.get("model", "")
    pricing = _resolve_model(model)

    if not pricing:
        return {"model": model, "model_known": False, "total_cost": None}

    input_tokens = _safe_int(summary.get("input_tokens", 0))
    output_tokens = _safe_int(summary.get("output_tokens", 0))
    cache_read_tokens = _safe_int(summary.get("cache_read_tokens", 0))
    cache_creation_tokens = _safe_int(summary.get("cache_creation_input_tokens", 0))

    # Clamp to non-negative (CI #4 finding 10)
    input_tokens = max(0, input_tokens)
    output_tokens = max(0, output_tokens)
    cache_read_tokens = max(0, cache_read_tokens)
    cache_creation_tokens = max(0, cache_creation_tokens)

    # Subtract cache reads from input to avoid double-counting
    base_input_tokens = max(0, input_tokens - cache_read_tokens - cache_creation_tokens)

    # Compute costs
    input_cost = (base_input_tokens / 1_000_000) * pricing["input"]
    output_cost = (output_tokens / 1_000_000) * pricing["output"]
    cache_read_cost = (cache_read_tokens / 1_000_000) * pricing.get("cache_read", pricing["input"] * 0.1)
    cache_creation_cost = (cache_creation_tokens / 1_000_000) * pricing.get("cache_creation", pricing["input"] * 1.25)

    total = input_cost + output_cost + cache_read_cost + cache_creation_cost

    # Cache savings: what it would have cost at full input price
    cache_savings = (cache_read_tokens / 1_000_000) * (pricing["input"] - pricing.get("cache_read", pricing["input"] * 0.1))

    return {
        "model": model,
        "model_known": True,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "base_input_tokens": base_input_tokens,
        "input_cost": round(input_cost, 6),
        "output_cost": round(output_cost, 6),
        "cache_read_cost": round(cache_read_cost, 6),
        "cache_creation_cost": round(cache_creation_cost, 6),
        "total_cost": round(total, 6),
        "cache_savings": round(cache_savings, 6),
    }
```

### Step 2: Expand Model Pricing

**In `src/backend/cost_tracker.py`, replace `MODEL_PRICING` (~line 8):**

```python
MODEL_PRICING = {
    # Anthropic
    "claude-opus-4-6":      {"input": 15.0,  "output": 75.0,  "cache_read": 1.50,  "cache_creation": 18.75},
    "claude-sonnet-4-6":    {"input": 3.0,   "output": 15.0,  "cache_read": 0.30,  "cache_creation": 3.75},
    "claude-haiku-4-5":     {"input": 0.80,  "output": 4.0,   "cache_read": 0.08,  "cache_creation": 1.00},
    # OpenAI
    "gpt-4o":               {"input": 2.50,  "output": 10.0},
    "gpt-4o-mini":          {"input": 0.15,  "output": 0.60},
    "o1":                   {"input": 15.0,  "output": 60.0},
    "o1-mini":              {"input": 1.10,  "output": 4.40},
    "o3":                   {"input": 10.0,  "output": 40.0},
    "o3-mini":              {"input": 1.10,  "output": 4.40},
    "o4-mini":              {"input": 1.10,  "output": 4.40},
    # DeepSeek
    "deepseek-chat":        {"input": 0.27,  "output": 1.10,  "cache_read": 0.07},
    "deepseek-coder":       {"input": 0.14,  "output": 0.28,  "cache_read": 0.014},
    "deepseek-reasoner":    {"input": 0.55,  "output": 2.19,  "cache_read": 0.14},
    # Google
    "gemini-2.5-pro":       {"input": 1.25,  "output": 10.0,  "cache_read": 0.315},
    "gemini-2.5-flash":     {"input": 0.15,  "output": 0.60,  "cache_read": 0.0375},
}
```

### Step 3: Fix Model Resolution — Longest Match

**In `src/backend/cost_tracker.py`, fix `_resolve_model()` (~line 36):**

```python
def _resolve_model(model_name: str) -> dict | None:
    """Resolve model name to pricing. Uses longest substring match to avoid ambiguity."""
    if not model_name:
        return None

    model_lower = model_name.lower()

    # Exact match first
    if model_lower in MODEL_PRICING:
        return MODEL_PRICING[model_lower]

    # Longest substring match (fixes CI #4 finding 8)
    best_match = None
    best_len = 0
    for key, pricing in MODEL_PRICING.items():
        if key in model_lower and len(key) > best_len:
            best_match = pricing
            best_len = len(key)

    return best_match
```

### Step 4: Add Cost Efficiency to Leaderboard

**In `src/backend/leaderboard.py`, modify `build_leaderboard()` (~line 150):**

```python
def _add_cost_efficiency(entries: list[dict], results_root: Path) -> list[dict]:
    """Add cost_per_resolved and cost_efficiency_history to each entry."""
    from cost_tracker import compute_cost

    for entry in entries:
        run_root = Path(entry.get("run_root", ""))

        # Current run's cost efficiency
        total_cost = entry.get("total_cost")
        resolved = entry.get("resolved_count", 0)
        if total_cost and resolved > 0:
            entry["cost_per_resolved"] = round(total_cost / resolved, 4)
        else:
            entry["cost_per_resolved"] = None

        # Historical cost efficiency for this agent+model pair
        agent_key = f"{entry.get('agent_type', '')}::{entry.get('model', '')}"
        entry["cost_efficiency_history"] = _get_efficiency_history(
            results_root, agent_key, entry.get("run_id")
        )

    return entries


def _get_efficiency_history(
    results_root: Path,
    agent_key: str,
    current_run_id: str | None,
) -> list[dict]:
    """Get historical cost_per_resolved for this agent+model pair.

    Returns up to 10 most recent data points for sparkline rendering.
    """
    # This would scan recent runs matching the same agent+model
    # and extract their cost_per_resolved values
    # Implementation reads summary JSONs from results_root
    history = []

    for run_dir in sorted(results_root.iterdir(), key=lambda p: p.stat().st_mtime):
        if not run_dir.is_dir():
            continue
        summary = _read_run_summary(run_dir)
        if not summary:
            continue

        run_agent_key = f"{summary.get('agent_type', '')}::{summary.get('model', '')}"
        if run_agent_key != agent_key:
            continue

        cost = summary.get("total_cost")
        resolved = summary.get("resolved_count", 0)
        total = summary.get("total_count", 0)

        if resolved > 0 and cost:
            history.append({
                "run_id": run_dir.name,
                "pass_rate": round(resolved / total, 4) if total > 0 else 0,
                "cost_per_resolved": round(cost / resolved, 4),
                "total_cost": round(cost, 4),
            })

    # Return last 10
    return history[-10:]
```

### Step 5: Fix `_compute_trends` Mutation

**In `src/backend/leaderboard.py`, fix `_compute_trends()` (~line 102):**

```python
def _compute_trends(entries: list[dict]) -> list[dict]:
    """Compute trend data. Returns NEW list (does not mutate input)."""
    import copy
    result = [copy.copy(e) for e in entries]  # shallow copy each dict

    # ... existing trend computation on `result` instead of `entries`

    return result
```

This fixes CI #4 finding 4.

### Step 6: Frontend Sparkline Rendering

**In `src/ui/app.js`, add sparkline renderer:**

```javascript
function renderCostSparkline(history) {
    if (!history || history.length < 2) return '';

    const width = 60;
    const height = 20;
    const padding = 2;

    const values = history.map(h => h.cost_per_resolved);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const range = max - min || 1;

    const points = values.map((v, i) => {
        const x = padding + (i / (values.length - 1)) * (width - padding * 2);
        const y = height - padding - ((v - min) / range) * (height - padding * 2);
        return `${x},${y}`;
    });

    // Color based on trend (lower cost = better = green)
    const trend = values[values.length - 1] < values[0] ? 'var(--positive)' : 'var(--highlight)';

    return `<svg width="${width}" height="${height}" class="cost-sparkline">
        <polyline points="${points.join(' ')}" fill="none" stroke="${trend}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="${points[points.length-1].split(',')[0]}" cy="${points[points.length-1].split(',')[1]}" r="2" fill="${trend}"/>
    </svg>`;
}
```

**In the leaderboard table rendering, add sparkline column:**

```javascript
// In renderLeaderboard(), add column header:
<th>Cost/Solve</th>
<th>Trend</th>

// In row rendering:
<td>${entry.cost_per_resolved != null ? '$' + entry.cost_per_resolved.toFixed(2) : '-'}</td>
<td>${renderCostSparkline(entry.cost_efficiency_history)}</td>
```

### Step 7: Fix Cron DOM/DOW Semantics

**In `src/backend/scheduler.py`, fix `_matches()` (~line 98):**

```python
def _matches(self, dt_obj: datetime) -> bool:
    """Check if datetime matches this schedule.

    Standard cron: when both DOM and DOW are non-wildcard,
    match is the UNION (OR), not intersection (AND).
    """
    if dt_obj.minute not in self.minutes:
        return False
    if dt_obj.hour not in self.hours:
        return False
    if dt_obj.month not in self.months:
        return False

    dom_is_wildcard = self.days_of_month == set(range(1, 32))
    dow_is_wildcard = self.days_of_week == set(range(7))

    if dom_is_wildcard and dow_is_wildcard:
        return True
    elif dom_is_wildcard:
        return dt_obj.weekday() in self.days_of_week
    elif dow_is_wildcard:
        return dt_obj.day in self.days_of_month
    else:
        # Both specified: standard cron uses OR
        return dt_obj.day in self.days_of_month or dt_obj.weekday() in self.days_of_week
```

This fixes CI #4 finding 3.

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #4, #1 | **CRITICAL** — Double-counting cached token costs | Subtract cache reads before input cost |
| CI #4, #2 | Cache savings formula wrong | Corrected formula |
| CI #4, #3 | Cron DOM/DOW uses AND instead of OR | Standard cron OR semantics |
| CI #4, #4 | `_compute_trends` mutates input | Return new list with shallow copies |
| CI #4, #5 | Only 4 models priced | 14 models now covered |
| CI #4, #6 | Cache creation cost ignored | Added `cache_creation_cost` |
| CI #4, #8 | Greedy substring model matching | Longest-match algorithm |
| CI #4, #10 | No negative-value guards | `max(0, ...)` clamp |

---

## Testing Strategy

1. **Unit test `compute_cost()`** with known token counts — verify against manual calculation
2. **Regression test** — verify old double-counted costs vs. new corrected costs
3. **Unit test `_resolve_model()`** — `"gpt-4o-mini-2024"` must match `gpt-4o-mini`, not `gpt-4o`
4. **Unit test cron DOM/DOW** — `"0 0 15 * fri"` matches both the 15th AND Fridays
5. **Integration test** — leaderboard with `cost_efficiency_history` populated

---

## Success Criteria

- [ ] Cost calculation matches Anthropic's billing (within 1% tolerance)
- [ ] All 14 models resolve correctly with no ambiguous matches
- [ ] Leaderboard rows show `cost_per_resolved` column
- [ ] Sparkline shows 60x20px trend for cost efficiency
- [ ] Green sparkline = cost decreasing; red = cost increasing
- [ ] Cron schedules with both DOM and DOW fire on EITHER match
