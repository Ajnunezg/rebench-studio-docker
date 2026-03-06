"""Task-by-run regression matrix for detecting flakiness, regressions, and improvements."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def _read_results_jsonl(path: Path) -> list[dict[str, Any]]:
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


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _is_solved(row: dict[str, Any]) -> bool:
    return row.get("resolved") is True


def _load_task_results(run_root: Path) -> dict[str, str]:
    """Load task -> 'pass'/'fail' mapping from a run's raw results."""
    summary = _read_json(run_root / "rebench_v2_autonomous_summary.json") or _read_json(run_root / "summary.json")
    raw_path_str = summary.get("raw_results_path", str(run_root / "rebench" / "raw_results.merged.jsonl"))
    rows = _read_results_jsonl(Path(raw_path_str))
    results: dict[str, str] = {}
    for row in rows:
        task_id = str(row.get("task", row.get("instance_id", "")))
        if task_id:
            results[task_id] = "pass" if _is_solved(row) else "fail"
    return results


def _run_metadata(run_root: Path) -> dict[str, Any]:
    summary = _read_json(run_root / "rebench_v2_autonomous_summary.json") or _read_json(run_root / "summary.json")
    run_id = summary.get("run_id") or run_root.name
    model = summary.get("model", "")
    agent_type = str(summary.get("agent_type", ""))
    agent_name = str(summary.get("agent_name", ""))
    try:
        mtime = run_root.stat().st_mtime
    except OSError:
        mtime = 0
    date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime)) if mtime else ""
    return {
        "id": run_id,
        "agent": agent_name or agent_type or "default",
        "model": model,
        "date": date,
        "mtime": mtime,
        "run_root": run_root,
    }


def _enumerate_and_filter(
    results_root: Path,
    run_ids: list[str] | None,
    last_n: int | None,
    agent_filter: str | None,
    model_filter: str | None,
) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    if not results_root.exists():
        return runs

    for candidate in results_root.iterdir():
        if not candidate.is_dir():
            continue
        if not (
            (candidate / "rebench_v2_autonomous_summary.json").exists()
            or (candidate / "summary.json").exists()
        ):
            continue
        meta = _run_metadata(candidate)

        # Filter by explicit run IDs
        if run_ids and meta["id"] not in run_ids:
            continue
        # Filter by agent
        if agent_filter and agent_filter.lower() not in meta["agent"].lower():
            continue
        # Filter by model
        if model_filter and model_filter.lower() not in meta["model"].lower():
            continue

        runs.append(meta)

    # Sort chronologically (oldest first)
    runs.sort(key=lambda r: r["mtime"])

    # Apply last_n
    if last_n and last_n > 0:
        runs = runs[-last_n:]

    return runs


def _compute_flakiness(cells: list[str]) -> float:
    non_missing = [c for c in cells if c != "missing"]
    if len(non_missing) < 2:
        return 0.0
    transitions = sum(1 for a, b in zip(non_missing, non_missing[1:]) if a != b)
    return round(transitions / (len(non_missing) - 1), 3)


def _compute_trend(cells: list[str]) -> str:
    non_missing = [c for c in cells if c != "missing"]
    if len(non_missing) < 2:
        return "stable"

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

    half = len(non_missing) // 2
    passes_first = sum(1 for c in non_missing[:half] if c == "pass")
    passes_second = sum(1 for c in non_missing[half:] if c == "pass")
    if passes_second > passes_first:
        return "improving"
    if passes_second < passes_first:
        return "regressing"

    return "stable"


def _compute_pass_rate(cells: list[str]) -> float:
    non_missing = [c for c in cells if c != "missing"]
    if not non_missing:
        return 0.0
    return round(sum(1 for c in non_missing if c == "pass") / len(non_missing), 3)


def _compute_streak(cells: list[str]) -> int:
    non_missing = [c for c in cells if c != "missing"]
    if not non_missing:
        return 0
    streak = 1
    for i in range(len(non_missing) - 1, 0, -1):
        if non_missing[i] == non_missing[i - 1]:
            streak += 1
        else:
            break
    return streak


def _first_non_missing(cells: list[str], run_ids: list[str]) -> str | None:
    for cell, rid in zip(cells, run_ids):
        if cell != "missing":
            return rid
    return None


def _last_non_missing_status(cells: list[str]) -> str:
    for cell in reversed(cells):
        if cell != "missing":
            return cell
    return "missing"


def _extract_category(task_id: str) -> str:
    parts = task_id.split("__")
    return parts[0] if parts else ""


def _compute_summary(task_rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"total_tasks": 0, "stable_pass": 0, "stable_fail": 0, "improving": 0, "regressing": 0, "flaky": 0}
    for row in task_rows:
        counts["total_tasks"] += 1
        trend = row["trend"]
        if trend == "improving":
            counts["improving"] += 1
        elif trend == "regressing":
            counts["regressing"] += 1
        elif trend == "flaky":
            counts["flaky"] += 1
        elif row["last_status"] == "pass":
            counts["stable_pass"] += 1
        else:
            counts["stable_fail"] += 1
    return counts


def build_regression_matrix(
    results_root: Path,
    run_ids: list[str] | None = None,
    last_n: int | None = None,
    agent_filter: str | None = None,
    model_filter: str | None = None,
) -> dict[str, Any]:
    runs = _enumerate_and_filter(results_root, run_ids, last_n, agent_filter, model_filter)

    run_results: dict[str, dict[str, str]] = {}
    for run in runs:
        run_results[run["id"]] = _load_task_results(run["run_root"])

    all_tasks: set[str] = set()
    for results in run_results.values():
        all_tasks.update(results.keys())

    ordered_run_ids = [r["id"] for r in runs]
    task_rows: list[dict[str, Any]] = []
    for task_id in sorted(all_tasks):
        cells = []
        for rid in ordered_run_ids:
            status = run_results[rid].get(task_id, "missing")
            cells.append(status)

        task_rows.append({
            "instance_id": task_id,
            "cells": cells,
            "flakiness_score": _compute_flakiness(cells),
            "trend": _compute_trend(cells),
            "pass_rate": _compute_pass_rate(cells),
            "streak": _compute_streak(cells),
            "first_seen": _first_non_missing(cells, ordered_run_ids),
            "last_status": _last_non_missing_status(cells),
            "category": _extract_category(task_id),
        })

    summary = _compute_summary(task_rows)

    return {
        "run_ids": ordered_run_ids,
        "run_metadata": [
            {"id": r["id"], "date": r["date"], "agent": r["agent"], "model": r["model"]}
            for r in runs
        ],
        "tasks": task_rows,
        "summary": summary,
    }
