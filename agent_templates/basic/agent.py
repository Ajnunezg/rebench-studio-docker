#!/usr/bin/env python3
"""{AGENT_NAME} - A basic Rebench Studio agent.

This agent iterates over a predefined set of tasks and writes JSONL results.
Replace the task list and solve() function with your own logic.

Usage (launched automatically by Rebench Studio):
    python3 agent.py --model <model> --workers <n> --output-jsonl <path> --run-id <id>
"""

import argparse
import json
import sys
import time
from pathlib import Path

# This constant is replaced by the scaffold tool with your agent's name.
AGENT_NAME = "{AGENT_NAME}"


# ---- Define your tasks here ----
# Each task is a dictionary with at least a "task" key.
# In a real agent, you might load these from a file or API.
TASKS = [
    {"task": "example-task-001", "description": "Verify basic arithmetic: 2 + 2 = 4"},
    {"task": "example-task-002", "description": "Check string reversal: 'hello' -> 'olleh'"},
    {"task": "example-task-003", "description": "Validate list sorting: [3,1,2] -> [1,2,3]"},
    {"task": "example-task-004", "description": "Test dictionary merge"},
    {"task": "example-task-005", "description": "Confirm file I/O round-trip"},
]


def solve(task: dict, model: str) -> dict:
    """Attempt to solve a single task.

    Replace this function with your actual agent logic.

    Args:
        task: Task dictionary with at least a "task" key.
        model: The model identifier from the launch configuration.

    Returns:
        A result dictionary. Must include "task" and "resolved" fields.
        Optional fields: "root_cause_category", "model", and any custom metadata.
    """
    task_id = task["task"]
    description = task.get("description", "")

    # Simulate work
    time.sleep(0.5)

    # Simulate a mix of passes and failures for demonstration.
    # Replace this with your actual solving logic.
    resolved = hash(task_id) % 3 != 0  # ~67% pass rate

    result = {
        "task": task_id,
        "resolved": resolved,
        "model": model,
        "description": description,
    }

    if not resolved:
        result["root_cause_category"] = "not_implemented"
        result["root_cause_reason"] = "Placeholder logic - replace with real agent"

    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="", help="Model identifier.")
    parser.add_argument("--workers", type=int, default=1, help="Worker count (unused in basic template).")
    parser.add_argument("--output-jsonl", required=True, help="Path to write JSONL results.")
    parser.add_argument("--run-id", default="", help="Run identifier.")
    parser.add_argument("--results-root", default="", help="Results root directory.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    print(f"[{AGENT_NAME}] Starting run: {args.run_id}")
    print(f"[{AGENT_NAME}] Model: {args.model}, Workers: {args.workers}")
    print(f"[{AGENT_NAME}] Tasks: {len(TASKS)}")

    output_path = Path(args.output_jsonl)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    results = []
    passed = 0
    failed = 0

    with open(output_path, "w") as f:
        for i, task in enumerate(TASKS, 1):
            print(f"[{AGENT_NAME}] [{i}/{len(TASKS)}] Solving: {task['task']}")

            try:
                result = solve(task, args.model)
            except Exception as exc:
                result = {
                    "task": task["task"],
                    "resolved": False,
                    "model": args.model,
                    "root_cause_category": "agent_error",
                    "exception_type": type(exc).__name__,
                    "exception_message": str(exc)[:400],
                }

            f.write(json.dumps(result, ensure_ascii=True) + "\n")
            f.flush()
            results.append(result)

            if result.get("resolved"):
                passed += 1
            else:
                failed += 1

    total = len(results)
    rate = (passed / total * 100) if total > 0 else 0
    print(f"[{AGENT_NAME}] Completed: {passed}/{total} passed ({rate:.1f}%)")
    print(f"[{AGENT_NAME}] Results written to: {output_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
