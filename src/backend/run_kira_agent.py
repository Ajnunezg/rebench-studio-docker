"""DEPRECATED: Use run_agent.py with rebench-agent.json for new agents.

Bridge script for launching KIRA agent from the Rebench harness.

Accepts standard rebench args (--run-id, --model, --workers, --results-root, etc.),
imports and runs KIRA standalone (direct Python, no harbor CLI dependency),
and writes rebench_v2_autonomous_summary.json in the format the dashboard reads.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from reproducibility import capture_snapshot, check_drift

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_kira_agent")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, help="Stable run identifier.")
    parser.add_argument(
        "--model",
        default=os.environ.get("KIRA_MODEL", "anthropic/claude-sonnet-4-6"),
        help="Model id for KIRA (e.g. anthropic/claude-sonnet-4-6).",
    )
    parser.add_argument("--workers", type=int, default=1, help="Worker count (KIRA runs single-threaded).")
    parser.add_argument("--results-root", default="results", help="Results root directory.")
    parser.add_argument(
        "--time-limit",
        type=int,
        default=int(os.environ.get("KIRA_TIME_LIMIT", "1800")),
        help="Time limit per episode in seconds.",
    )
    parser.add_argument(
        "--max-episodes",
        type=int,
        default=int(os.environ.get("KIRA_MAX_EPISODES", "1")),
        help="Maximum number of episodes.",
    )
    parser.add_argument("--task", default="", help="Task description (or reads from stdin).")
    parser.add_argument("--task-file", default="", help="Path to a file containing the task description.")
    parser.add_argument(
        "--agent-type",
        default="kira",
        help="Agent type identifier.",
    )
    return parser.parse_args()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n")


def _load_task(args: argparse.Namespace) -> str:
    """Load task description from args, file, or generate a default."""
    if args.task:
        return args.task
    if args.task_file:
        task_path = Path(args.task_file)
        if task_path.exists():
            return task_path.read_text(encoding="utf-8").strip()
    # Default task for testing
    return (
        "Explore the current working directory structure and report what you find. "
        "List all files and directories, check for any README or documentation files, "
        "and summarize the project structure."
    )


def run_kira(args: argparse.Namespace) -> dict[str, Any]:
    """Import and run KIRA, returning episode results."""
    # Ensure KIRA is importable
    kira_package_path = Path(os.environ.get("KIRA_PACKAGE_PATH", "/app/target/kira"))
    if kira_package_path.exists():
        sys.path.insert(0, str(kira_package_path))

    try:
        from terminus_kira import TerminusKira
    except ImportError:
        logger.error(
            "Failed to import TerminusKira. Ensure the kira package is installed "
            "or available at %s", kira_package_path
        )
        return {
            "task_complete": False,
            "steps": 0,
            "total_commands": 0,
            "image_reads": 0,
            "elapsed_seconds": 0.0,
            "poll_time_saved_seconds": 0.0,
            "cache_stats": {},
            "trajectory": [],
            "error": "ImportError: terminus_kira not found",
        }

    task = _load_task(args)
    work_dir = os.environ.get("TARGET_CODEBASE", "/app/target")

    agent = TerminusKira(
        model=args.model,
        time_limit=args.time_limit,
        max_episodes=args.max_episodes,
        work_dir=work_dir,
    )

    logger.info(
        "Starting KIRA agent: model=%s time_limit=%d max_episodes=%d work_dir=%s",
        args.model,
        args.time_limit,
        args.max_episodes,
        work_dir,
    )

    start_time = time.monotonic()
    result = agent.run(task)
    wall_time = time.monotonic() - start_time

    result["wall_time_seconds"] = round(wall_time, 2)
    result["task_description"] = task
    return result


def build_summary(
    *,
    args: argparse.Namespace,
    run_root: Path,
    kira_result: dict[str, Any],
) -> dict[str, Any]:
    """Build the rebench_v2_autonomous_summary.json payload."""
    cache_stats = kira_result.get("cache_stats", {})
    trajectory = kira_result.get("trajectory", [])

    return {
        "status": "completed" if kira_result.get("task_complete") else "failed",
        "run_id": args.run_id,
        "model": args.model,
        "agent_type": "kira",
        "resolved_rebench_dataset": "terminalbench",
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "results_root": str(Path(args.results_root).resolve()),
        "run_root": str(run_root),
        "kira_metrics": {
            "task_complete": kira_result.get("task_complete", False),
            "steps": kira_result.get("steps", 0),
            "total_commands": kira_result.get("total_commands", 0),
            "image_reads": kira_result.get("image_reads", 0),
            "elapsed_seconds": kira_result.get("elapsed_seconds", 0.0),
            "wall_time_seconds": kira_result.get("wall_time_seconds", 0.0),
            "poll_time_saved_seconds": kira_result.get("poll_time_saved_seconds", 0.0),
            "episodes": kira_result.get("episode", 1),
            "max_episodes": args.max_episodes,
            "cache_creation_input_tokens": cache_stats.get("cache_creation_input_tokens", 0),
            "cache_read_input_tokens": cache_stats.get("cache_read_input_tokens", 0),
            "total_input_tokens": cache_stats.get("total_input_tokens", 0),
            "total_output_tokens": cache_stats.get("total_output_tokens", 0),
            "api_calls": cache_stats.get("api_calls", 0),
        },
        "instances": {},
        "usage": {
            "input_tokens": cache_stats.get("total_input_tokens", 0),
            "output_tokens": cache_stats.get("total_output_tokens", 0),
            "cache_read_tokens": cache_stats.get("cache_read_input_tokens", 0),
        },
        "improvement_backlog": {},
        "focus_task_ids": [],
        "trajectory_length": len(trajectory),
    }


def main() -> int:
    args = parse_args()
    results_root = Path(args.results_root).expanduser().resolve()
    run_root = results_root / str(args.run_id).strip()
    run_root.mkdir(parents=True, exist_ok=True)

    logger.info("KIRA run starting: run_id=%s model=%s", args.run_id, args.model)

    # Capture environment snapshot for reproducibility
    capture_snapshot(run_root)
    check_drift(run_root, results_root)

    # Run the agent
    kira_result = run_kira(args)

    # Write trajectory
    trajectory_path = run_root / "kira_trajectory.json"
    _write_json(trajectory_path, {
        "run_id": args.run_id,
        "model": args.model,
        "trajectory": kira_result.get("trajectory", []),
        "cache_stats": kira_result.get("cache_stats", {}),
    })

    # Build and write summary
    summary = build_summary(args=args, run_root=run_root, kira_result=kira_result)
    summary_path = run_root / "rebench_v2_autonomous_summary.json"
    _write_json(summary_path, summary)

    logger.info("KIRA run complete: status=%s", summary["status"])
    logger.info(
        "Metrics: steps=%d commands=%d images=%d poll_saved=%.1fs cache_reads=%d",
        kira_result.get("steps", 0),
        kira_result.get("total_commands", 0),
        kira_result.get("image_reads", 0),
        kira_result.get("poll_time_saved_seconds", 0.0),
        kira_result.get("cache_stats", {}).get("cache_read_input_tokens", 0),
    )

    print(json.dumps(summary, indent=2, ensure_ascii=True))
    return 0 if summary["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
