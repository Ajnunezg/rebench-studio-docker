#!/usr/bin/env python3
"""Leaderboard builder for Rebench Studio.

Aggregates pass rates across runs, grouped by agent+model,
and provides sparkline history data for trend visualization.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _read_jsonl(path: Path, limit: int = 0) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                items.append(item)
            if limit and len(items) >= limit:
                break
    return items


def _compute_pass_rate(run_root: Path) -> float | None:
    """Compute pass rate for a single run from its raw results."""
    summary = _read_json(run_root / "rebench_v2_autonomous_summary.json") or _read_json(run_root / "summary.json")
    raw_path_str = summary.get("raw_results_path", str(run_root / "rebench" / "raw_results.merged.jsonl"))
    raw_path = Path(raw_path_str)
    rows = _read_jsonl(raw_path)
    if not rows:
        return None
    resolved = sum(1 for r in rows if isinstance(r, dict) and r.get("resolved") is True)
    return round(resolved / len(rows), 4)


def _add_pass_rate_history(entries: list[dict[str, Any]], results_root: Path) -> None:
    """Attach pass_rate_history (last 10 data points) to each leaderboard entry.

    Groups runs by agent+model key, collects pass_rate for each run
    in chronological order, and stores the last 10 as pass_rate_history.
    """
    # Collect all runs with their pass rates
    history_map: dict[str, list[tuple[float, float]]] = {}  # key -> [(mtime, pass_rate)]

    if not results_root.exists():
        return

    for candidate in results_root.iterdir():
        if not candidate.is_dir():
            continue
        summary = _read_json(candidate / "rebench_v2_autonomous_summary.json") or _read_json(candidate / "summary.json")
        if not summary:
            continue

        model = summary.get("model", "unknown")
        agent = summary.get("agent", "default")
        key = f"{agent}|{model}"

        pass_rate = _compute_pass_rate(candidate)
        if pass_rate is None:
            continue

        try:
            mtime = candidate.stat().st_mtime
        except OSError:
            continue

        if key not in history_map:
            history_map[key] = []
        history_map[key].append((mtime, pass_rate))

    # Sort each key's history by mtime
    for key in history_map:
        history_map[key].sort(key=lambda x: x[0])

    # Attach to entries
    for entry in entries:
        model = entry.get("model", "unknown")
        agent = entry.get("agent", "default")
        key = f"{agent}|{model}"
        history = history_map.get(key, [])
        # Last 10 data points, just the pass_rate values
        entry["pass_rate_history"] = [pr for _, pr in history[-10:]]


def build_leaderboard(results_root: Path) -> list[dict[str, Any]]:
    """Build a leaderboard from all runs in results_root.

    Returns a list of entries sorted by pass_rate descending.
    """
    if not results_root.exists():
        return []

    # Group by agent+model
    groups: dict[str, dict[str, Any]] = {}

    for candidate in results_root.iterdir():
        if not candidate.is_dir():
            continue
        summary = _read_json(candidate / "rebench_v2_autonomous_summary.json") or _read_json(candidate / "summary.json")
        if not summary:
            continue

        model = summary.get("model", "unknown")
        agent = summary.get("agent", "default")
        key = f"{agent}|{model}"

        pass_rate = _compute_pass_rate(candidate)
        if pass_rate is None:
            continue

        try:
            mtime = candidate.stat().st_mtime
        except OSError:
            continue

        # Keep the best (latest) run for each agent+model
        if key not in groups or mtime > groups[key].get("_mtime", 0):
            groups[key] = {
                "agent": agent,
                "model": model,
                "run_id": summary.get("run_id", candidate.name),
                "pass_rate": pass_rate,
                "status": str(summary.get("status", "unknown")),
                "_mtime": mtime,
            }

    entries = list(groups.values())
    # Remove internal mtime field
    for entry in entries:
        entry.pop("_mtime", None)

    # Sort by pass_rate descending
    entries.sort(key=lambda e: e.get("pass_rate", 0), reverse=True)

    # Add sparkline history data
    _add_pass_rate_history(entries, results_root)

    return entries
