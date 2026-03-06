#!/usr/bin/env python3
"""{AGENT_NAME} - An LLM-based Rebench Studio agent using the Anthropic Claude API.

This agent demonstrates how to build a benchmark agent that uses Claude with
tool use and structured output. It sends each task to Claude, lets the model
use tools to solve it, and records the results as JSONL.

Usage (launched automatically by Rebench Studio):
    python3 agent.py --model <model> --workers <n> --output-jsonl <path> --run-id <id>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

try:
    import anthropic
except ImportError:
    print(
        "Error: the 'anthropic' package is required.\n"
        "Install it: pip install anthropic>=0.39.0",
        file=sys.stderr,
    )
    sys.exit(1)


# This constant is replaced by the scaffold tool with your agent's name.
AGENT_NAME = "{AGENT_NAME}"

# ---- Configuration ----

# Default model if none provided via --model
DEFAULT_MODEL = "claude-sonnet-4-6"

# Maximum tokens for model response
MAX_TOKENS = 4096

# ---- Define your tasks here ----
# In a real agent, load these from a file, database, or API.
TASKS = [
    {
        "task": "code-review-001",
        "description": "Review this Python function and suggest improvements:\n\ndef calc(x, y, op):\n    if op == 'add': return x + y\n    if op == 'sub': return x - y\n    if op == 'mul': return x * y\n    if op == 'div': return x / y",
    },
    {
        "task": "bug-fix-001",
        "description": "Find and fix the bug in this code:\n\ndef get_average(numbers):\n    total = 0\n    for n in numbers:\n        total += n\n    return total / len(numbers)  # crashes on empty list",
    },
    {
        "task": "explain-001",
        "description": "Explain what a Python decorator is and provide a simple example.",
    },
    {
        "task": "generate-001",
        "description": "Write a Python function that checks if a string is a palindrome, handling edge cases.",
    },
    {
        "task": "refactor-001",
        "description": "Refactor this code to use list comprehension:\n\nresult = []\nfor i in range(10):\n    if i % 2 == 0:\n        result.append(i ** 2)",
    },
]


# ---- Tool Definitions ----
# These tools let Claude interact with the environment.
# Add your own tools as needed.

TOOLS = [
    {
        "name": "read_file",
        "description": "Read the contents of a file at the given path.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative file path to read.",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Write content to a file at the given path.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative file path to write.",
                },
                "content": {
                    "type": "string",
                    "description": "Content to write to the file.",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "run_command",
        "description": "Execute a shell command and return its output.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The shell command to execute.",
                },
            },
            "required": ["command"],
        },
    },
]


def handle_tool_call(tool_name: str, tool_input: dict[str, Any]) -> str:
    """Execute a tool call and return the result as a string.

    Replace or extend these handlers with your own tool implementations.
    """
    if tool_name == "read_file":
        path = tool_input.get("path", "")
        try:
            return Path(path).read_text(encoding="utf-8")[:8000]
        except (OSError, UnicodeDecodeError) as exc:
            return f"Error reading file: {exc}"

    if tool_name == "write_file":
        path = tool_input.get("path", "")
        content = tool_input.get("content", "")
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return f"Successfully wrote {len(content)} characters to {path}"
        except OSError as exc:
            return f"Error writing file: {exc}"

    if tool_name == "run_command":
        import subprocess
        command = tool_input.get("command", "")
        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            output = (result.stdout or "") + (result.stderr or "")
            return output[:4000] or "(no output)"
        except subprocess.TimeoutExpired:
            return "Error: command timed out after 30 seconds"
        except OSError as exc:
            return f"Error running command: {exc}"

    return f"Unknown tool: {tool_name}"


def solve_task(client: anthropic.Anthropic, task: dict, model: str) -> dict:
    """Use Claude to solve a single task with tool use.

    Sends the task description to Claude, handles tool use in a loop,
    and determines if the task was resolved based on the model's response.

    Returns a result dictionary suitable for JSONL output.
    """
    task_id = task["task"]
    description = task.get("description", task_id)

    system_prompt = (
        "You are a skilled software engineer solving coding tasks. "
        "Use the available tools when needed. Be concise and precise. "
        "After solving the task, clearly state whether it was resolved successfully."
    )

    messages: list[dict[str, Any]] = [
        {"role": "user", "content": description},
    ]

    tool_call_count = 0
    tool_result_count = 0
    start_time = time.monotonic()

    # Agentic loop: keep going while Claude wants to use tools
    for turn in range(10):  # Max 10 turns to prevent infinite loops
        try:
            response = client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system_prompt,
                tools=TOOLS,
                messages=messages,
            )
        except anthropic.APIError as exc:
            elapsed = round(time.monotonic() - start_time, 2)
            return {
                "task": task_id,
                "resolved": False,
                "model": model,
                "root_cause_category": "api_error",
                "exception_type": type(exc).__name__,
                "exception_message": str(exc)[:400],
                "tool_call_count": tool_call_count,
                "tool_result_count": tool_result_count,
                "elapsed_seconds": elapsed,
            }

        # Check if the model wants to use tools
        if response.stop_reason == "tool_use":
            # Process all tool use blocks in the response
            assistant_content = response.content
            tool_results = []

            for block in assistant_content:
                if block.type == "tool_use":
                    tool_call_count += 1
                    tool_result = handle_tool_call(block.name, block.input)
                    tool_result_count += 1
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": tool_result,
                    })

            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": tool_results})
            continue

        # Model is done (stop_reason == "end_turn" or similar)
        break

    elapsed = round(time.monotonic() - start_time, 2)

    # Extract the final text response
    final_text = ""
    for block in response.content:
        if hasattr(block, "text"):
            final_text += block.text

    # Determine if the task was resolved.
    # Simple heuristic: look for positive signals in the response.
    # Replace this with domain-specific evaluation logic.
    resolved = _evaluate_response(final_text)

    result: dict[str, Any] = {
        "task": task_id,
        "resolved": resolved,
        "model": model,
        "tool_call_count": tool_call_count,
        "tool_result_count": tool_result_count,
        "elapsed_seconds": elapsed,
        "response_length": len(final_text),
    }

    if not resolved:
        result["root_cause_category"] = "incomplete_solution"
        result["root_cause_reason"] = "Model response did not indicate successful completion"
        result["trial_log_excerpt"] = final_text[:1200]

    return result


def _evaluate_response(text: str) -> bool:
    """Evaluate whether the model's response indicates success.

    This is a simple heuristic. Replace with your own evaluation logic
    (e.g., run tests, check output, use a verifier model).
    """
    if not text.strip():
        return False

    text_lower = text.lower()

    # Positive signals
    positive = any(
        phrase in text_lower
        for phrase in [
            "here's the",
            "here is the",
            "the fix is",
            "corrected version",
            "improved version",
            "refactored",
            "solution",
            "resolved",
            "fixed",
            "def ",  # Contains actual code
        ]
    )

    # Negative signals
    negative = any(
        phrase in text_lower
        for phrase in [
            "i cannot",
            "i'm unable",
            "i don't have access",
            "error occurred",
        ]
    )

    return positive and not negative


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        default=os.environ.get("AGENT_MODEL", DEFAULT_MODEL),
        help=f"Anthropic model identifier (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument("--workers", type=int, default=1, help="Number of concurrent workers.")
    parser.add_argument("--output-jsonl", required=True, help="Path to write JSONL results.")
    parser.add_argument("--run-id", default="", help="Run identifier.")
    parser.add_argument("--results-root", default="", help="Results root directory.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    # Verify API key is available
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        print(
            "Error: ANTHROPIC_API_KEY environment variable is not set.\n"
            "Set it in your .env file:\n"
            "  ANTHROPIC_API_KEY=sk-ant-...",
            file=sys.stderr,
        )
        return 1

    client = anthropic.Anthropic(api_key=api_key)

    model = args.model or DEFAULT_MODEL
    workers = max(1, args.workers)

    print(f"[{AGENT_NAME}] Starting run: {args.run_id}")
    print(f"[{AGENT_NAME}] Model: {model}, Workers: {workers}")
    print(f"[{AGENT_NAME}] Tasks: {len(TASKS)}")

    output_path = Path(args.output_jsonl)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0

    # Stream results to JSONL as they complete
    with open(output_path, "w") as out_f:
        def _record(result: dict[str, Any]) -> None:
            nonlocal passed, failed
            results.append(result)
            out_f.write(json.dumps(result, ensure_ascii=True) + "\n")
            out_f.flush()
            if result.get("resolved"):
                passed += 1
            else:
                failed += 1

        # Use thread pool for concurrent task execution
        if workers > 1 and len(TASKS) > 1:
            print(f"[{AGENT_NAME}] Running with {workers} concurrent workers")
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {
                    executor.submit(solve_task, client, task, model): task
                    for task in TASKS
                }
                for future in as_completed(futures):
                    task = futures[future]
                    try:
                        result = future.result()
                    except Exception as exc:
                        result = {
                            "task": task["task"],
                            "resolved": False,
                            "model": model,
                            "root_cause_category": "agent_error",
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc)[:400],
                        }
                    _record(result)
                    print(
                        f"[{AGENT_NAME}] [{len(results)}/{len(TASKS)}] "
                        f"{task['task']}: {'PASS' if result.get('resolved') else 'FAIL'}"
                    )
        else:
            # Sequential execution
            for i, task in enumerate(TASKS, 1):
                print(f"[{AGENT_NAME}] [{i}/{len(TASKS)}] Solving: {task['task']}")
                try:
                    result = solve_task(client, task, model)
                except Exception as exc:
                    result = {
                        "task": task["task"],
                        "resolved": False,
                        "model": model,
                        "root_cause_category": "agent_error",
                        "exception_type": type(exc).__name__,
                        "exception_message": str(exc)[:400],
                    }
                _record(result)

    total = len(results)
    rate = (passed / total * 100) if total > 0 else 0
    print(f"[{AGENT_NAME}] Completed: {passed}/{total} passed ({rate:.1f}%)")
    print(f"[{AGENT_NAME}] Results written to: {output_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
