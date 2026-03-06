"""Council Replay Dashboard — timeline of council tweaks across runs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from solved_utils import row_solved


def _tweak_key(tweak: dict[str, Any]) -> str:
    """Generate a stable key via SHA-256 of module + title."""
    module = str(tweak.get("impacted_module", "")).strip().lower()
    title = str(tweak.get("title", "")).strip().lower()
    raw = f"{module}::{title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _load_council_plan(run_path: Path) -> dict[str, Any] | None:
    """Load council_plan.json from a run directory."""
    plan_path = run_path / "rebench" / "council" / "council_plan.json"
    if not plan_path.exists():
        return None
    try:
        data = json.loads(plan_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        pass
    return None


def _load_run_metrics(run_path: Path) -> dict[str, Any]:
    """Load run metrics for delta computation.

    Returns dict with 'total', 'passed', 'failed', 'pass_rate'.
    """
    metrics: dict[str, Any] = {"total": 0, "passed": 0, "failed": 0, "pass_rate": 0.0}

    # Try summary first
    for summary_name in ("rebench_v2_autonomous_summary.json", "summary.json"):
        summary_path = run_path / summary_name
        if not summary_path.exists():
            continue
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(summary, dict):
            continue

        instances = summary.get("instances", {})
        if isinstance(instances, dict):
            total = int(instances.get("total", 0))
            resolved = int(instances.get("resolved", 0))
            if total > 0:
                metrics["total"] = total
                metrics["passed"] = resolved
                metrics["failed"] = total - resolved
                metrics["pass_rate"] = round(resolved / total * 100, 2)
                return metrics

    # Fall back to raw results
    raw_path = run_path / "rebench" / "raw_results.merged.jsonl"
    if raw_path.exists():
        total = 0
        passed = 0
        try:
            with raw_path.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(row, dict):
                        continue
                    total += 1
                    solved = row_solved(row)
                    if solved is True:
                        passed += 1
        except OSError:
            pass
        if total > 0:
            metrics["total"] = total
            metrics["passed"] = passed
            metrics["failed"] = total - passed
            metrics["pass_rate"] = round(passed / total * 100, 2)

    return metrics


def _discover_council_runs(results_root: Path, last_n: int) -> list[dict[str, Any]]:
    """Find runs that have council artifacts, sorted by mtime descending."""
    if not results_root.exists():
        return []

    candidates: list[tuple[float, Path]] = []
    for entry in results_root.iterdir():
        if not entry.is_dir():
            continue
        council_plan = entry / "rebench" / "council" / "council_plan.json"
        if not council_plan.exists():
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        candidates.append((mtime, entry))

    # Sort by mtime descending (most recent first)
    candidates.sort(key=lambda x: x[0], reverse=True)
    # Take last_n most recent
    selected = candidates[:max(1, last_n)]
    # Reverse to chronological order (oldest first) for timeline
    selected.reverse()

    runs: list[dict[str, Any]] = []
    for _mtime, path in selected:
        run_id = path.name
        runs.append({"run_id": run_id, "path": path.as_posix()})
    return runs


def _compute_delta(
    first_run: str,
    last_run: str,
    run_ids: list[str],
    run_metrics: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compute pass_rate delta between first and last appearance."""
    first_metrics = run_metrics.get(first_run, {})
    last_metrics = run_metrics.get(last_run, {})
    first_rate = float(first_metrics.get("pass_rate", 0.0))
    last_rate = float(last_metrics.get("pass_rate", 0.0))
    delta = round(last_rate - first_rate, 2)
    direction = "improved" if delta > 0 else ("regressed" if delta < 0 else "unchanged")
    return {
        "first_pass_rate": first_rate,
        "last_pass_rate": last_rate,
        "delta": delta,
        "direction": direction,
    }


def _build_tweak_entry(
    key: str,
    appearances: dict[str, dict[str, Any]],
    run_ids: list[str],
    run_metrics: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build a timeline entry for a tweak.

    appearances: {run_id: {priority, title, module, ...}}
    run_ids: ordered list of all run IDs in the timeline
    """
    present_run_ids = sorted(
        appearances.keys(),
        key=lambda rid: run_ids.index(rid) if rid in run_ids else len(run_ids),
    )
    recurrence_count = len(present_run_ids)
    first_seen = present_run_ids[0] if present_run_ids else ""
    last_seen = present_run_ids[-1] if present_run_ids else ""

    # Build presence bitmap
    presence: list[bool] = []
    for rid in run_ids:
        presence.append(rid in appearances)

    # Determine status
    last_two = run_ids[-2:] if len(run_ids) >= 2 else run_ids
    in_last_two = any(rid in appearances for rid in last_two)
    in_last_run = run_ids[-1] in appearances if run_ids else False

    if recurrence_count >= 3:
        status = "escalated"
    elif not in_last_two and recurrence_count > 1:
        status = "resolved"
    elif in_last_run and recurrence_count == 1:
        status = "new"
    elif recurrence_count == 1:
        status = "one-time"
    else:
        status = "recurring"

    # Use the first appearance for title/module
    first_appearance = appearances.get(first_seen, {})
    title = str(first_appearance.get("title", ""))
    module = str(first_appearance.get("module", ""))

    delta_signal = _compute_delta(first_seen, last_seen, run_ids, run_metrics)

    # Build per-run detail for frontend (priority in each run)
    run_detail: list[dict[str, Any]] = []
    for rid in run_ids:
        if rid in appearances:
            run_detail.append({
                "run_id": rid,
                "present": True,
                "priority": appearances[rid].get("priority", 0),
            })
        else:
            run_detail.append({
                "run_id": rid,
                "present": False,
                "priority": None,
            })

    return {
        "id": key,
        "title": title,
        "module": module,
        "appearances": recurrence_count,
        "presence": presence,
        "recurrence_count": recurrence_count,
        "first_seen": first_seen,
        "last_seen": last_seen,
        "status": status,
        "delta_signal": delta_signal,
        "run_detail": run_detail,
    }


def build_council_replay(
    results_root: Path | str,
    last_n: int = 20,
) -> dict[str, Any]:
    """Scan council_plan.json across run directories and build timeline.

    Returns structure with runs, tweaks, and summary.
    """
    results_root = Path(results_root).resolve()
    last_n = max(1, min(last_n, 50))

    council_runs = _discover_council_runs(results_root, last_n)
    run_ids = [r["run_id"] for r in council_runs]

    # Load metrics for each run
    run_metrics: dict[str, dict[str, Any]] = {}
    for run_info in council_runs:
        run_path = Path(run_info["path"])
        run_metrics[run_info["run_id"]] = _load_run_metrics(run_path)

    # Scan all tweaks across runs
    # key -> {run_id -> {priority, title, module}}
    tweak_appearances: dict[str, dict[str, dict[str, Any]]] = {}

    for run_info in council_runs:
        run_path = Path(run_info["path"])
        plan = _load_council_plan(run_path)
        if plan is None:
            continue
        ranked_tweaks = plan.get("ranked_tweaks", [])
        if not isinstance(ranked_tweaks, list):
            continue
        for tweak in ranked_tweaks:
            if not isinstance(tweak, dict):
                continue
            key = _tweak_key(tweak)
            if key not in tweak_appearances:
                tweak_appearances[key] = {}
            tweak_appearances[key][run_info["run_id"]] = {
                "priority": tweak.get("priority", 0),
                "title": str(tweak.get("title", "")),
                "module": str(tweak.get("impacted_module", "")),
            }

    # Build tweak entries
    tweaks: list[dict[str, Any]] = []
    for key, appearances in tweak_appearances.items():
        entry = _build_tweak_entry(key, appearances, run_ids, run_metrics)
        tweaks.append(entry)

    # Sort: escalated first, then recurring, then by recurrence desc
    status_order = {"escalated": 0, "recurring": 1, "new": 2, "one-time": 3, "resolved": 4}
    tweaks.sort(key=lambda t: (status_order.get(t["status"], 5), -t["recurrence_count"]))

    # Build summary
    status_counts = {"escalated": 0, "recurring": 0, "resolved": 0, "new": 0, "one_time": 0}
    for t in tweaks:
        count_key = t["status"].replace("-", "_")
        if count_key in status_counts:
            status_counts[count_key] += 1

    return {
        "runs": council_runs,
        "tweaks": tweaks,
        "summary": {
            "total_tweaks_seen": len(tweaks),
            "resolved": status_counts["resolved"],
            "recurring": status_counts["recurring"],
            "escalated": status_counts["escalated"],
            "new": status_counts["new"],
            "one_time": status_counts["one_time"],
        },
    }
