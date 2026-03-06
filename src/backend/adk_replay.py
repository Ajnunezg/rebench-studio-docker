"""ADK replay: re-render an existing run's results through scoring/display.

Lets agent authors inspect completed runs without the full UI server.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from leaderboard import build_leaderboard
from rebench_council import _build_focus_groups, _build_packet, _row_solved


def _load_results(run_dir: Path) -> list[dict[str, Any]]:
    """Load agent_output.jsonl or raw_results.merged.jsonl from a run dir."""
    # Try agent_output.jsonl first (custom agent runs)
    for candidate in [
        run_dir / "agent_output.jsonl",
        run_dir / "rebench" / "raw_results.merged.jsonl",
    ]:
        if candidate.exists():
            rows: list[dict[str, Any]] = []
            with candidate.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(obj, dict):
                        rows.append(obj)
            return rows
    return []


def _load_summary(run_dir: Path) -> dict[str, Any]:
    """Load the run summary JSON."""
    for name in ["rebench_v2_autonomous_summary.json", "summary.json"]:
        path = run_dir / name
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
    return {}


def _format_table(
    rows: list[dict[str, Any]],
    summary: dict[str, Any],
    focus_groups: list[dict[str, Any]],
    compare_diff: dict[str, Any] | None,
    leaderboard: dict[str, Any] | None = None,
) -> str:
    """Format results as an ASCII table."""
    lines: list[str] = []

    # Header
    run_id = summary.get("run_id", "unknown")
    model = summary.get("model", "unknown")
    agent = summary.get("agent_name", summary.get("agent_type", "unknown"))
    lines.append(f"Run: {run_id}  |  Model: {model}  |  Agent: {agent}")
    lines.append("=" * 60)

    # Pass rate
    total = len(rows)
    resolved = sum(1 for r in rows if _row_solved(r) is True)
    failed = total - resolved
    rate = (resolved / total * 100) if total > 0 else 0
    lines.append(f"Total tasks:  {total}")
    lines.append(f"Resolved:     {resolved} ({rate:.1f}%)")
    lines.append(f"Failed:       {failed}")
    lines.append("")

    # Category breakdown
    categories: dict[str, dict[str, int]] = {}
    for row in rows:
        cat = str(row.get("root_cause_category", "uncategorized"))
        if cat not in categories:
            categories[cat] = {"pass": 0, "fail": 0}
        if _row_solved(row) is True:
            categories[cat]["pass"] += 1
        else:
            categories[cat]["fail"] += 1

    if categories and len(categories) > 1:
        lines.append("Category Breakdown")
        lines.append("-" * 50)
        lines.append(f"{'Category':<30} {'Pass':>6} {'Fail':>6}")
        lines.append("-" * 50)
        for cat, counts in sorted(categories.items(), key=lambda x: -x[1]["fail"]):
            lines.append(f"{cat:<30} {counts['pass']:>6} {counts['fail']:>6}")
        lines.append("")

    # Focus groups (council analysis)
    if focus_groups:
        lines.append("Focus Groups (Council Priority)")
        lines.append("-" * 50)
        for fg in focus_groups[:5]:
            lines.append(
                f"  [{fg['group_priority']:>2}] {fg['root_cause_category']} "
                f"({fg['failure_count']} failures, {fg['bench_risk_profile']})"
            )
        lines.append("")

    # Leaderboard ranking
    if leaderboard:
        entries = leaderboard.get("entries", [])
        if entries:
            lines.append("Leaderboard Ranking")
            lines.append("-" * 50)
            for entry in entries[:10]:
                trend = ""
                if entry.get("trend_direction") == "up":
                    trend = " ^"
                elif entry.get("trend_direction") == "down":
                    trend = " v"
                pb = " *PB*" if entry.get("is_personal_best") else ""
                lines.append(
                    f"  #{entry['rank']:>2}  {entry['agent']:<20} "
                    f"{entry['pass_rate']*100:5.1f}% ({entry['resolved']}/{entry['total']})"
                    f"{trend}{pb}"
                )
            lines.append("")

    # Comparison diff
    if compare_diff:
        pr = compare_diff.get("pass_rates", {})
        lines.append("Comparison")
        lines.append("-" * 50)
        lines.append(f"  Baseline:    {pr.get('run1', 0):.1f}% ({pr.get('run1_passed', 0)}/{pr.get('run1_total', 0)})")
        lines.append(f"  Current:     {pr.get('run2', 0):.1f}% ({pr.get('run2_passed', 0)}/{pr.get('run2_total', 0)})")
        lines.append(f"  Delta:       {pr.get('delta', 0):+.1f}pp")
        s = compare_diff.get("summary", {})
        lines.append(f"  New passes:  {s.get('new_passes', 0)}")
        lines.append(f"  New fails:   {s.get('new_fails', 0)}")
        if compare_diff.get("regression_detected"):
            lines.append("  ** REGRESSION DETECTED **")
        lines.append("")

    return "\n".join(lines)


def _format_json(
    rows: list[dict[str, Any]],
    summary: dict[str, Any],
    focus_groups: list[dict[str, Any]],
    compare_diff: dict[str, Any] | None,
    leaderboard: dict[str, Any] | None = None,
) -> str:
    """Format results as JSON."""
    total = len(rows)
    resolved = sum(1 for r in rows if _row_solved(r) is True)
    payload = {
        "run_id": summary.get("run_id", "unknown"),
        "model": summary.get("model", "unknown"),
        "agent_name": summary.get("agent_name", ""),
        "total": total,
        "resolved": resolved,
        "pass_rate": round(resolved / total, 4) if total > 0 else 0,
        "focus_groups": [
            {k: v for k, v in fg.items() if k != "packets"}
            for fg in focus_groups[:10]
        ],
    }
    if leaderboard:
        payload["leaderboard"] = leaderboard
    if compare_diff:
        payload["comparison"] = compare_diff
    return json.dumps(payload, indent=2, ensure_ascii=True)


def _format_markdown(
    rows: list[dict[str, Any]],
    summary: dict[str, Any],
    focus_groups: list[dict[str, Any]],
    compare_diff: dict[str, Any] | None,
    leaderboard: dict[str, Any] | None = None,
) -> str:
    """Format results as markdown."""
    lines: list[str] = []
    run_id = summary.get("run_id", "unknown")
    model = summary.get("model", "unknown")
    agent = summary.get("agent_name", summary.get("agent_type", "unknown"))
    total = len(rows)
    resolved = sum(1 for r in rows if _row_solved(r) is True)
    rate = (resolved / total * 100) if total > 0 else 0

    lines.append(f"# Run Report: {run_id}")
    lines.append(f"**Agent:** {agent} | **Model:** {model}")
    lines.append(f"**Pass rate:** {resolved}/{total} ({rate:.1f}%)")
    lines.append("")

    if focus_groups:
        lines.append("## Focus Groups")
        lines.append("| Priority | Category | Failures | Profile |")
        lines.append("|----------|----------|----------|---------|")
        for fg in focus_groups[:10]:
            lines.append(
                f"| {fg['group_priority']} | {fg['root_cause_category']} "
                f"| {fg['failure_count']} | {fg['bench_risk_profile']} |"
            )
        lines.append("")

    if leaderboard:
        entries = leaderboard.get("entries", [])
        if entries:
            lines.append("## Leaderboard")
            lines.append("| Rank | Agent | Pass Rate | Resolved | Trend |")
            lines.append("|------|-------|-----------|----------|-------|")
            for entry in entries[:10]:
                trend = entry.get("trend_direction", "none")
                pb = " PB" if entry.get("is_personal_best") else ""
                lines.append(
                    f"| {entry['rank']} | {entry['agent']} "
                    f"| {entry['pass_rate']*100:.1f}% "
                    f"| {entry['resolved']}/{entry['total']} "
                    f"| {trend}{pb} |"
                )
            lines.append("")

    if compare_diff:
        pr = compare_diff.get("pass_rates", {})
        lines.append("## Comparison")
        lines.append(f"- Baseline: {pr.get('run1', 0):.1f}% -> Current: {pr.get('run2', 0):.1f}% (delta: {pr.get('delta', 0):+.1f}pp)")
        if compare_diff.get("regression_detected"):
            lines.append("- **REGRESSION DETECTED**")

    return "\n".join(lines)


def run(
    run_dir: Path,
    fmt: str = "table",
    compare_to: Path | None = None,
) -> int:
    """Entry point for the replay subcommand."""
    if not run_dir.exists():
        print(f"Run directory not found: {run_dir}", file=sys.stderr)
        return 1

    rows = _load_results(run_dir)
    if not rows:
        print(f"No results found in {run_dir}", file=sys.stderr)
        return 1

    summary = _load_summary(run_dir)

    # Build focus groups from failed rows
    failed_rows = [r for r in rows if _row_solved(r) is not True]
    category_counts = Counter(
        str(r.get("root_cause_category", "unknown")) for r in failed_rows
    )
    packets = [
        _build_packet(
            row=r,
            index=i + 1,
            category_frequency=category_counts[str(r.get("root_cause_category", "unknown"))],
        )
        for i, r in enumerate(failed_rows)
    ]
    focus_groups, _ = _build_focus_groups(
        packets=packets, bucket_min=1, top_limit=20
    )

    # Build leaderboard ranking from this run's data
    total = len(rows)
    failed_count = len(failed_rows)
    run_payload = {
        "run_id": summary.get("run_id", "unknown"),
        "model": summary.get("model", "unknown"),
        "agent_type": summary.get("agent_type", "custom"),
        "agent_name": summary.get("agent_name", ""),
        "resolved_rebench_dataset": summary.get("resolved_rebench_dataset", ""),
        "updated_at": summary.get("timestamp", ""),
        "raw_total_rows": total,
        "raw_failed_rows": failed_count,
    }
    leaderboard = build_leaderboard([run_payload])

    # Optional comparison
    compare_diff = None
    if compare_to is not None:
        if not compare_to.exists():
            print(f"Comparison directory not found: {compare_to}", file=sys.stderr)
            return 1
        try:
            from result_differ import compute_diff
            compare_diff = compute_diff(compare_to, run_dir)
        except Exception as exc:
            print(f"Comparison failed: {exc}", file=sys.stderr)

    # Format output
    formatters = {
        "table": _format_table,
        "json": _format_json,
        "markdown": _format_markdown,
    }
    formatter = formatters.get(fmt, _format_table)
    print(formatter(rows, summary, focus_groups, compare_diff, leaderboard))

    return 0
