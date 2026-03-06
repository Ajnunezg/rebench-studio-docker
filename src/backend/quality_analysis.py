"""Quality analysis for Rebench Studio.

Provides Pareto frontier computation, regression detection, and CI/CD quality gates
for cost-vs-quality analysis across benchmark runs.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def compute_pareto_frontier(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find Pareto-optimal points on cost vs quality frontier.

    A point is Pareto-optimal if no other point has both lower cost AND higher quality.

    Args:
        entries: List of dicts with at least 'pass_rate' and 'cost_per_resolved' keys.

    Returns:
        Subset of entries that are on the Pareto frontier, sorted by cost ascending.
    """
    # Filter entries with valid cost and quality data
    valid = [
        e for e in entries
        if e.get("cost_per_resolved") is not None
        and e.get("pass_rate") is not None
        and e["cost_per_resolved"] > 0
    ]

    if not valid:
        return []

    # Sort by cost ascending
    valid.sort(key=lambda e: e["cost_per_resolved"])

    frontier = []
    max_quality = -1.0

    for entry in valid:
        quality = entry["pass_rate"]
        if quality > max_quality:
            frontier.append(entry)
            max_quality = quality

    return frontier


def get_model_efficiency_rankings(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank models by cost-adjusted quality (quality / cost).

    Returns entries sorted by efficiency (highest first), with efficiency_score added.
    """
    ranked = []
    for entry in entries:
        cost = entry.get("cost_per_resolved")
        quality = entry.get("pass_rate", 0)
        if cost is not None and cost > 0 and quality > 0:
            efficiency = quality / cost
            ranked.append({
                **entry,
                "efficiency_score": round(efficiency, 4),
            })

    ranked.sort(key=lambda e: e["efficiency_score"], reverse=True)

    # Add efficiency rank
    for i, entry in enumerate(ranked):
        entry["efficiency_rank"] = i + 1

    return ranked


def detect_regression(
    current_entries: list[dict[str, Any]],
    baseline_entries: list[dict[str, Any]],
    threshold: float = 0.02,
) -> dict[str, Any]:
    """Compare two sets of results and detect regressions.

    Args:
        current_entries: Results from the current run.
        baseline_entries: Results from the baseline run.
        threshold: Minimum pass_rate drop to flag as regression (default 2%).

    Returns:
        Dict with regression summary and per-benchmark deltas.
    """
    # Build lookup by benchmark_key or suite
    def _key(e: dict) -> str:
        return e.get("benchmark_key", e.get("suite", "unknown"))

    baseline_map = {}
    for e in baseline_entries:
        k = _key(e)
        if k not in baseline_map or e.get("pass_rate", 0) > baseline_map[k].get("pass_rate", 0):
            baseline_map[k] = e

    current_map = {}
    for e in current_entries:
        k = _key(e)
        if k not in current_map or e.get("pass_rate", 0) > current_map[k].get("pass_rate", 0):
            current_map[k] = e

    deltas = []
    regressions = []
    improvements = []

    all_keys = sorted(set(list(baseline_map.keys()) + list(current_map.keys())))

    for key in all_keys:
        baseline = baseline_map.get(key)
        current = current_map.get(key)

        if baseline is None or current is None:
            deltas.append({
                "benchmark": key,
                "baseline_rate": baseline["pass_rate"] if baseline else None,
                "current_rate": current["pass_rate"] if current else None,
                "delta": None,
                "status": "missing",
            })
            continue

        b_rate = baseline.get("pass_rate", 0)
        c_rate = current.get("pass_rate", 0)
        delta = round(c_rate - b_rate, 4)

        status = "stable"
        if delta < -threshold:
            status = "regression"
            regressions.append(key)
        elif delta > threshold:
            status = "improvement"
            improvements.append(key)

        deltas.append({
            "benchmark": key,
            "baseline_rate": round(b_rate, 4),
            "current_rate": round(c_rate, 4),
            "delta": delta,
            "delta_pct": round(delta * 100, 2),
            "status": status,
            "baseline_model": baseline.get("model", ""),
            "current_model": current.get("model", ""),
        })

    has_regression = len(regressions) > 0

    return {
        "has_regression": has_regression,
        "regression_count": len(regressions),
        "improvement_count": len(improvements),
        "total_benchmarks": len(all_keys),
        "regressions": regressions,
        "improvements": improvements,
        "deltas": deltas,
        "threshold": threshold,
    }


def compute_deltas(
    run_a_entries: list[dict[str, Any]],
    run_b_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compute per-benchmark score differences between two runs.

    Returns list of {benchmark, score_a, score_b, delta, direction}.
    """
    result = detect_regression(run_a_entries, run_b_entries, threshold=0.0)
    return result.get("deltas", [])


def quality_gate(
    entries: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate CI/CD quality gate with configurable thresholds.

    Args:
        entries: Current run results.
        config: Gate configuration with thresholds:
            - min_pass_rate: minimum overall pass rate (default 0.3)
            - min_benchmarks: minimum number of benchmarks with results (default 1)
            - max_regression_pct: max allowed regression per benchmark (default 0.05)
            - baseline_entries: optional baseline for regression check

    Returns:
        Dict with pass/fail status and details.
    """
    config = config or {}
    min_pass_rate = config.get("min_pass_rate", 0.3)
    min_benchmarks = config.get("min_benchmarks", 1)
    max_regression = config.get("max_regression_pct", 0.05)
    baseline = config.get("baseline_entries")

    checks = []
    passed = True

    # Check: minimum number of benchmarks
    if len(entries) < min_benchmarks:
        checks.append({
            "name": "min_benchmarks",
            "passed": False,
            "message": f"Only {len(entries)} benchmarks, need {min_benchmarks}",
        })
        passed = False
    else:
        checks.append({
            "name": "min_benchmarks",
            "passed": True,
            "message": f"{len(entries)} benchmarks >= {min_benchmarks} required",
        })

    # Check: overall pass rate
    if entries:
        avg_rate = sum(e.get("pass_rate", 0) for e in entries) / len(entries)
        rate_ok = avg_rate >= min_pass_rate
        if not rate_ok:
            passed = False
        checks.append({
            "name": "min_pass_rate",
            "passed": rate_ok,
            "message": (
                f"Average pass rate {avg_rate:.1%} >= {min_pass_rate:.1%} threshold"
                if rate_ok
                else f"Average pass rate {avg_rate:.1%} < {min_pass_rate:.1%} threshold"
            ),
            "value": round(avg_rate, 4),
        })

    # Check: regression (if baseline provided)
    if baseline:
        regression = detect_regression(entries, baseline, threshold=max_regression)
        regression_ok = not regression["has_regression"]
        if not regression_ok:
            passed = False
        checks.append({
            "name": "no_regression",
            "passed": regression_ok,
            "message": (
                "No regressions detected"
                if regression_ok
                else f"{regression['regression_count']} regressions exceed {max_regression:.1%} threshold"
            ),
            "regressions": regression.get("regressions", []),
        })

    return {
        "passed": passed,
        "checks": checks,
        "summary": "PASS" if passed else "FAIL",
        "total_checks": len(checks),
        "passed_checks": sum(1 for c in checks if c["passed"]),
    }


def get_pareto_data(
    runs: list[dict[str, Any]],
    results_root: Path | None = None,
    category: str = "",
) -> dict[str, Any]:
    """Build Pareto frontier data for the API response.

    Args:
        runs: List of run payloads.
        results_root: Path to results directory.
        category: Optional category filter.

    Returns:
        Dict with all_points, frontier, and efficiency_rankings.
    """
    from leaderboard import build_leaderboard

    lb = build_leaderboard(runs, results_root=results_root, category=category)
    entries = lb.get("entries", [])

    # Filter to entries with cost data
    with_cost = [e for e in entries if e.get("cost_per_resolved") is not None]

    frontier = compute_pareto_frontier(with_cost)
    rankings = get_model_efficiency_rankings(with_cost)

    # Build scatter data points
    points = []
    frontier_ids = {e.get("run_id") for e in frontier}
    for e in with_cost:
        points.append({
            "run_id": e.get("run_id", ""),
            "model": e.get("model", ""),
            "agent": e.get("agent", ""),
            "cost": e.get("cost_per_resolved"),
            "quality": e.get("pass_rate"),
            "is_frontier": e.get("run_id") in frontier_ids,
            "category": e.get("category", ""),
        })

    return {
        "points": points,
        "frontier": [
            {"run_id": e.get("run_id"), "cost": e.get("cost_per_resolved"), "quality": e.get("pass_rate")}
            for e in frontier
        ],
        "efficiency_rankings": rankings[:20],
        "total_points": len(points),
        "frontier_size": len(frontier),
    }
