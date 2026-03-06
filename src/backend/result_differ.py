"""Result diffing and regression detection between two rebench runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _read_results_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read JSONL results file, returning list of row dicts."""
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                items.append(obj)
    return items


def _task_status(row: dict[str, Any]) -> str:
    """Return 'pass' or 'fail' based on the resolved field."""
    return "pass" if row.get("resolved") is True else "fail"


def compute_diff(
    run1_root: Path,
    run2_root: Path,
    *,
    regression_threshold: float = 2.0,
) -> dict[str, Any]:
    """Compare two runs' raw results and return a structured diff.

    Parameters
    ----------
    run1_root : Path
        Root directory of the first (baseline) run.
    run2_root : Path
        Root directory of the second (comparison) run.
    regression_threshold : float
        Pass-rate drop (in percentage points) to flag as regression. Default 2.0.

    Returns
    -------
    dict with keys: summary, tasks, regression_detected, pass_rates.
    """
    results1_path = run1_root / "rebench" / "raw_results.merged.jsonl"
    results2_path = run2_root / "rebench" / "raw_results.merged.jsonl"

    rows1 = _read_results_jsonl(results1_path)
    rows2 = _read_results_jsonl(results2_path)

    # Index by task ID; if duplicate tasks exist, last occurrence wins
    tasks1: dict[str, dict[str, Any]] = {}
    for row in rows1:
        task_id = str(row.get("task", row.get("instance_id", "")))
        if task_id:
            tasks1[task_id] = row

    tasks2: dict[str, dict[str, Any]] = {}
    for row in rows2:
        task_id = str(row.get("task", row.get("instance_id", "")))
        if task_id:
            tasks2[task_id] = row

    all_task_ids = sorted(set(tasks1.keys()) | set(tasks2.keys()))

    # Categorize each task
    task_details: list[dict[str, Any]] = []
    counts = {
        "new_pass": 0,
        "new_fail": 0,
        "still_pass": 0,
        "still_fail": 0,
        "only_in_run1": 0,
        "only_in_run2": 0,
    }

    for task_id in all_task_ids:
        in_1 = task_id in tasks1
        in_2 = task_id in tasks2

        if in_1 and not in_2:
            counts["only_in_run1"] += 1
            task_details.append({
                "task": task_id,
                "run1": _task_status(tasks1[task_id]),
                "run2": None,
                "change": "only_in_run1",
            })
            continue

        if in_2 and not in_1:
            counts["only_in_run2"] += 1
            task_details.append({
                "task": task_id,
                "run1": None,
                "run2": _task_status(tasks2[task_id]),
                "change": "only_in_run2",
            })
            continue

        status1 = _task_status(tasks1[task_id])
        status2 = _task_status(tasks2[task_id])

        if status1 == "fail" and status2 == "pass":
            change = "new_pass"
            counts["new_pass"] += 1
        elif status1 == "pass" and status2 == "fail":
            change = "new_fail"
            counts["new_fail"] += 1
        elif status1 == "pass" and status2 == "pass":
            change = "still_pass"
            counts["still_pass"] += 1
        else:
            change = "still_fail"
            counts["still_fail"] += 1

        task_details.append({
            "task": task_id,
            "run1": status1,
            "run2": status2,
            "change": change,
        })

    # Compute pass rates
    total1 = len(tasks1)
    total2 = len(tasks2)
    passed1 = sum(1 for r in tasks1.values() if _task_status(r) == "pass")
    passed2 = sum(1 for r in tasks2.values() if _task_status(r) == "pass")
    rate1 = (passed1 / total1 * 100) if total1 > 0 else 0.0
    rate2 = (passed2 / total2 * 100) if total2 > 0 else 0.0

    # Regression detection
    rate_drop = rate1 - rate2
    regression_detected = rate_drop > regression_threshold

    return {
        "summary": {
            "new_passes": counts["new_pass"],
            "new_fails": counts["new_fail"],
            "still_pass": counts["still_pass"],
            "still_fail": counts["still_fail"],
            "only_in_run1": counts["only_in_run1"],
            "only_in_run2": counts["only_in_run2"],
            "unchanged": counts["still_pass"] + counts["still_fail"],
            "total_tasks": len(all_task_ids),
        },
        "tasks": task_details,
        "regression_detected": regression_detected,
        "regression_threshold": regression_threshold,
        "pass_rates": {
            "run1": round(rate1, 2),
            "run2": round(rate2, 2),
            "run1_passed": passed1,
            "run1_total": total1,
            "run2_passed": passed2,
            "run2_total": total2,
            "delta": round(rate2 - rate1, 2),
        },
    }
