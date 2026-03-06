"""Leaderboard module for Rebench Studio.

Scans all completed runs, extracts performance metrics, ranks by pass rate,
and provides cached leaderboard data with trend indicators and cost efficiency.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from cost_tracker import calculate_cost


# --- Leaderboard cache (60s TTL) ---
_lb_cache: dict[str, Any] | None = None
_lb_cache_time: float = 0.0
_LB_CACHE_TTL = 60.0
_lb_cache_lock = threading.Lock()


def invalidate_leaderboard_cache() -> None:
    """Clear the leaderboard cache (called on run start/delete)."""
    global _lb_cache, _lb_cache_time
    with _lb_cache_lock:
        _lb_cache = None
        _lb_cache_time = 0.0


def _extract_entry(run: dict[str, Any]) -> dict[str, Any] | None:
    """Extract a leaderboard entry from a run payload.

    Returns None if the run has no task data (total_rows == 0).
    """
    total = run.get("raw_total_rows", 0)
    if not isinstance(total, (int, float)) or total <= 0:
        return None

    failed = run.get("raw_failed_rows", 0)
    if not isinstance(failed, (int, float)):
        failed = 0

    resolved = max(0, total - failed)
    pass_rate = resolved / total

    agent_type = str(run.get("agent_type", "default"))
    agent_name = str(run.get("agent_name", "")).strip()
    if not agent_name:
        if agent_type == "kira":
            agent_name = "KIRA"
        elif agent_type == "custom":
            agent_name = "Custom Agent"
        else:
            agent_name = "Default Harness"

    model = str(run.get("model", "unknown"))
    suite = str(run.get("resolved_rebench_dataset", "")).strip() or "swe-rebench"
    benchmark_key = str(run.get("benchmark_key", "swe_rebench"))
    # Map benchmark_key to category
    _KEY_TO_CATEGORY = {
        "swe_verified": "coding", "swe_pro": "coding", "swe_rebench": "coding",
        "humaneval": "coding", "tool_comp": "tool_use",
        "mmlu_pro": "knowledge", "gsm8k": "math", "math_500": "math",
        "ifeval": "agentic", "terminal_bench": "agentic",
    }
    category = _KEY_TO_CATEGORY.get(benchmark_key, "coding")
    run_id = str(run.get("run_id", ""))
    updated_at = str(run.get("updated_at", ""))

    # Extract date portion (YYYY-MM-DD) from updated_at if possible
    date_str = updated_at[:10] if len(updated_at) >= 10 else updated_at

    return {
        "agent": agent_name,
        "agent_type": agent_type,
        "model": model,
        "suite": suite,
        "benchmark_key": benchmark_key,
        "category": category,
        "pass_rate": round(pass_rate, 4),
        "resolved": resolved,
        "total": total,
        "failed": failed,
        "run_id": run_id,
        "date": date_str,
        "updated_at": updated_at,
    }


def _compute_trends(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add trend indicators comparing each entry to its previous run by the same agent+model.

    Returns a new list with shallow copies -- does NOT mutate the input entries.
    """
    # Shallow-copy every entry to avoid mutating the caller's data
    entries = [dict(e) for e in entries]

    # Group all entries by (agent, model) and sort each group by date ascending
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in entries:
        key = (entry["agent"], entry["model"])
        if key not in groups:
            groups[key] = []
        groups[key].append(entry)

    # For each group, sort by date ascending and compute personal bests
    personal_bests: dict[tuple[str, str], float] = {}
    for key, group in groups.items():
        group.sort(key=lambda e: e.get("updated_at", ""))
        best = max(e["pass_rate"] for e in group)
        personal_bests[key] = best

    # Now annotate each entry with trend data
    for entry in entries:
        key = (entry["agent"], entry["model"])
        group = groups[key]

        # Find this entry's position in the date-sorted group
        idx = None
        for i, e in enumerate(group):
            if e["run_id"] == entry["run_id"]:
                idx = i
                break

        trend_delta = None
        trend_direction = "none"
        if idx is not None and idx > 0:
            prev = group[idx - 1]
            delta = entry["pass_rate"] - prev["pass_rate"]
            trend_delta = round(delta, 4)
            if delta > 0.0001:
                trend_direction = "up"
            elif delta < -0.0001:
                trend_direction = "down"
            else:
                trend_direction = "flat"

        entry["trend_delta"] = trend_delta
        entry["trend_direction"] = trend_direction
        entry["is_personal_best"] = (
            abs(entry["pass_rate"] - personal_bests.get(key, 0)) < 0.0001
        )

    return entries


def _read_summary(run_root: Path) -> dict[str, Any]:
    """Read the summary JSON for a run directory."""
    for name in ("rebench_v2_autonomous_summary.json", "summary.json"):
        p = run_root / name
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, OSError):
                pass
    return {}


def _get_efficiency_history(
    results_root: Path,
    agent_key: tuple[str, str],
    current_run_id: str,
    all_runs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return up to 10 recent cost_per_resolved data points for the sparkline.

    Each data point is ``{"run_id": ..., "cost_per_resolved": ...}``.
    Only includes runs from the same agent+model combo that have valid cost data.
    Sorted oldest-first.
    """
    agent_name, model = agent_key

    # Filter runs matching the same agent+model
    matching: list[dict[str, Any]] = []
    for run in all_runs:
        run_agent = str(run.get("agent_name", "")).strip()
        run_agent_type = str(run.get("agent_type", "default"))
        if not run_agent:
            if run_agent_type == "kira":
                run_agent = "KIRA"
            elif run_agent_type == "custom":
                run_agent = "Custom Agent"
            else:
                run_agent = "Default Harness"

        run_model = str(run.get("model", "unknown"))
        if run_agent == agent_name and run_model == model:
            matching.append(run)

    # Sort by updated_at ascending
    matching.sort(key=lambda r: str(r.get("updated_at", "")))

    # Compute cost_per_resolved for each
    history: list[dict[str, Any]] = []
    for run in matching:
        run_id = str(run.get("run_id", ""))
        total = run.get("raw_total_rows", 0)
        failed = run.get("raw_failed_rows", 0)
        if not isinstance(total, (int, float)) or total <= 0:
            continue
        if not isinstance(failed, (int, float)):
            failed = 0
        resolved = max(0, total - failed)
        if resolved <= 0:
            continue

        # Read summary and calculate cost
        run_root = results_root / run_id
        if not run_root.is_dir():
            continue
        summary = _read_summary(run_root)
        if not summary:
            continue
        cost_data = calculate_cost(summary)
        if cost_data is None or cost_data.get("total_cost") is None:
            continue

        cost_per_resolved = round(cost_data["total_cost"] / resolved, 4)
        history.append({
            "run_id": run_id,
            "cost_per_resolved": cost_per_resolved,
        })

    # Keep only the 10 most recent
    return history[-10:]


def _add_cost_efficiency(
    entries: list[dict[str, Any]],
    results_root: Path,
    all_runs: list[dict[str, Any]],
) -> None:
    """Add cost_per_resolved and cost_efficiency_history to each entry (mutates entries)."""
    for entry in entries:
        run_id = entry.get("run_id", "")
        resolved = entry.get("resolved", 0)

        # Calculate cost for this specific run
        run_root = results_root / run_id
        summary = _read_summary(run_root) if run_root.is_dir() else {}
        cost_data = calculate_cost(summary) if summary else None

        if cost_data is not None and cost_data.get("total_cost") is not None and resolved > 0:
            entry["cost_per_resolved"] = round(cost_data["total_cost"] / resolved, 4)
        else:
            entry["cost_per_resolved"] = None

        # Get efficiency history for sparkline
        agent_key = (entry["agent"], entry["model"])
        entry["cost_efficiency_history"] = _get_efficiency_history(
            results_root, agent_key, run_id, all_runs,
        )


def build_leaderboard(
    runs: list[dict[str, Any]],
    *,
    results_root: Path | None = None,
    suite: str = "",
    category: str = "",
    model: str = "",
    limit: int = 0,
) -> dict[str, Any]:
    """Build the leaderboard from a list of run payloads.

    Args:
        runs: List of run payloads (from _cached_enumerate_runs or similar).
        results_root: Path to results directory (needed for cost efficiency).
        suite: Optional filter by suite name.
        category: Optional filter by category.
        model: Optional filter by model name.
        limit: Max entries to return (0 = all).

    Returns:
        Dict with "entries" list and "total" count, plus "suites" for dropdown.
    """
    entries: list[dict[str, Any]] = []
    suites: set[str] = set()

    for run in runs:
        entry = _extract_entry(run)
        if entry is None:
            continue
        suites.add(entry["suite"])

        # Apply filters
        if suite and entry["suite"].lower() != suite.lower():
            continue
        if category and entry.get("category", "") != category:
            continue
        if model and model.lower() not in entry["model"].lower():
            continue

        entries.append(entry)

    # Sort: pass_rate descending, then resolved descending, then date descending
    entries.sort(
        key=lambda e: (e["pass_rate"], e["resolved"], e.get("updated_at", "")),
        reverse=True,
    )

    # Compute trends (returns new list, does not mutate)
    entries = _compute_trends(entries)

    # Add cost efficiency data if results_root provided
    if results_root is not None:
        _add_cost_efficiency(entries, results_root, runs)

    # Assign ranks
    total = len(entries)
    for i, entry in enumerate(entries):
        entry["rank"] = i + 1

    # Apply limit
    if limit > 0:
        entries = entries[:limit]

    return {
        "entries": entries,
        "total": total,
        "suites": sorted(suites),
    }


def get_leaderboard(
    runs_fn: Any,
    results_root: Path,
    *,
    suite: str = "",
    category: str = "",
    model: str = "",
    limit: int = 0,
) -> dict[str, Any]:
    """Cached leaderboard access.

    Args:
        runs_fn: Callable that returns list of run payloads (e.g. _cached_enumerate_runs).
        results_root: Path to results directory.
        suite: Optional suite filter.
        category: Optional category filter.
        model: Optional model filter.
        limit: Max entries.

    Returns:
        Leaderboard dict.
    """
    global _lb_cache, _lb_cache_time
    now = time.monotonic()

    # Check if we have a valid cache (cache stores all entries, filtering done on output)
    with _lb_cache_lock:
        if _lb_cache is not None and (now - _lb_cache_time) < _LB_CACHE_TTL:
            cached_runs = _lb_cache.get("_runs")
        else:
            cached_runs = None

    if cached_runs is None:
        runs = runs_fn(results_root)
        with _lb_cache_lock:
            _lb_cache = {"_runs": runs}
            _lb_cache_time = time.monotonic()
    else:
        runs = cached_runs

    return build_leaderboard(runs, results_root=results_root, suite=suite, category=category, model=model, limit=limit)
