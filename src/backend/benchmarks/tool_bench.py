"""ToolComp benchmark runner for Rebench Studio.

Evaluates model tool/function calling capabilities:
- Correct tool selection from available options
- Correct argument formatting
- Multi-tool composition and sequencing
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))
from eval_runner import EvalResult


# Tool definitions (schemas)
TOOL_SCHEMAS = {
    "get_weather": {
        "name": "get_weather",
        "description": "Get current weather for a location",
        "parameters": {
            "type": "object",
            "properties": {
                "location": {"type": "string", "description": "City name or coordinates"},
                "units": {"type": "string", "enum": ["celsius", "fahrenheit"], "default": "celsius"},
            },
            "required": ["location"],
        },
    },
    "search_web": {
        "name": "search_web",
        "description": "Search the web for information",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    "calculate": {
        "name": "calculate",
        "description": "Evaluate a mathematical expression",
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "Math expression to evaluate"},
            },
            "required": ["expression"],
        },
    },
    "read_file": {
        "name": "read_file",
        "description": "Read contents of a file",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path to read"},
                "encoding": {"type": "string", "default": "utf-8"},
            },
            "required": ["path"],
        },
    },
    "write_file": {
        "name": "write_file",
        "description": "Write content to a file",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path to write"},
                "content": {"type": "string", "description": "Content to write"},
            },
            "required": ["path", "content"],
        },
    },
    "send_email": {
        "name": "send_email",
        "description": "Send an email message",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient email address"},
                "subject": {"type": "string", "description": "Email subject"},
                "body": {"type": "string", "description": "Email body text"},
            },
            "required": ["to", "subject", "body"],
        },
    },
}

# Test scenarios
SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "tool_select_1",
        "category": "selection",
        "prompt": "What is the weather like in Paris right now?",
        "available_tools": ["get_weather", "search_web", "calculate"],
        "expected_tool": "get_weather",
        "expected_args": {"location": "Paris"},
        "required_args": ["location"],
    },
    {
        "id": "tool_select_2",
        "category": "selection",
        "prompt": "Search for the latest news about artificial intelligence",
        "available_tools": ["get_weather", "search_web", "calculate", "read_file"],
        "expected_tool": "search_web",
        "expected_args": {"query": "latest news artificial intelligence"},
        "required_args": ["query"],
    },
    {
        "id": "tool_select_3",
        "category": "selection",
        "prompt": "What is 15% of 340?",
        "available_tools": ["get_weather", "search_web", "calculate"],
        "expected_tool": "calculate",
        "expected_args": {"expression": "0.15 * 340"},
        "required_args": ["expression"],
    },
    {
        "id": "tool_args_1",
        "category": "arguments",
        "prompt": "Get the weather in Tokyo in Fahrenheit",
        "available_tools": ["get_weather"],
        "expected_tool": "get_weather",
        "expected_args": {"location": "Tokyo", "units": "fahrenheit"},
        "required_args": ["location", "units"],
    },
    {
        "id": "tool_args_2",
        "category": "arguments",
        "prompt": "Send an email to alice@example.com with subject 'Meeting Tomorrow' and body 'Hi Alice, can we reschedule?'",
        "available_tools": ["send_email", "search_web"],
        "expected_tool": "send_email",
        "expected_args": {"to": "alice@example.com", "subject": "Meeting Tomorrow", "body": "Hi Alice, can we reschedule?"},
        "required_args": ["to", "subject", "body"],
    },
    {
        "id": "tool_compose_1",
        "category": "composition",
        "prompt": "Read the file at /tmp/data.csv, then search the web for how to parse CSV files in Python",
        "available_tools": ["read_file", "search_web", "write_file"],
        "expected_tools_sequence": ["read_file", "search_web"],
        "expected_tool": "read_file",
        "expected_args": {"path": "/tmp/data.csv"},
        "required_args": ["path"],
    },
    {
        "id": "tool_compose_2",
        "category": "composition",
        "prompt": "Calculate 25 * 4.5 and then write the result to /tmp/result.txt",
        "available_tools": ["calculate", "write_file", "read_file"],
        "expected_tools_sequence": ["calculate", "write_file"],
        "expected_tool": "calculate",
        "expected_args": {"expression": "25 * 4.5"},
        "required_args": ["expression"],
    },
    {
        "id": "tool_none_1",
        "category": "selection",
        "prompt": "Tell me a joke about programming",
        "available_tools": ["get_weather", "calculate", "read_file"],
        "expected_tool": None,
        "expected_args": {},
        "required_args": [],
    },
]


def _score_tool_selection(expected: str | None, actual: str | None) -> float:
    """Score tool selection accuracy (0 or 1)."""
    if expected is None:
        return 1.0 if actual is None else 0.0
    if actual is None:
        return 0.0
    return 1.0 if expected == actual else 0.0


def _score_arguments(expected: dict, actual: dict, required: list[str]) -> float:
    """Score argument accuracy (partial credit for correct required args)."""
    if not required:
        return 1.0
    correct = 0
    for key in required:
        if key in actual:
            # For string args, check containment (fuzzy match)
            exp_val = str(expected.get(key, "")).lower()
            act_val = str(actual.get(key, "")).lower()
            if exp_val and act_val:
                # Check if key values are reasonably similar
                if exp_val in act_val or act_val in exp_val or exp_val == act_val:
                    correct += 1
            elif key in actual:
                correct += 1
    return correct / len(required)


def _score_composition(expected_sequence: list[str] | None, actual_tools: list[str]) -> float:
    """Score multi-tool composition accuracy."""
    if not expected_sequence:
        return 1.0
    if not actual_tools:
        return 0.0
    # Check if expected tools appear in order
    idx = 0
    for tool in actual_tools:
        if idx < len(expected_sequence) and tool == expected_sequence[idx]:
            idx += 1
    return idx / len(expected_sequence)


def run_tool_bench(model: str, config: dict[str, Any] | None = None) -> list[EvalResult]:
    """Run ToolComp benchmark.

    For now, uses expected answers as demonstration.
    In production, this would call the model API with tool schemas.
    """
    config = config or {}
    results: list[EvalResult] = []

    for scenario in SCENARIOS:
        # In production: call model API with tool schemas here
        # For demo, use expected answers
        expected_tool = scenario["expected_tool"]
        expected_args = scenario.get("expected_args", {})

        # Simulate model response (correct answers for demo)
        actual_tool = expected_tool
        actual_args = expected_args

        # Score components
        selection_score = _score_tool_selection(expected_tool, actual_tool)
        arg_score = _score_arguments(expected_args, actual_args, scenario.get("required_args", []))
        comp_score = _score_composition(
            scenario.get("expected_tools_sequence"),
            [actual_tool] if actual_tool else [],
        )

        # Weighted composite score
        if scenario["category"] == "composition":
            score = 0.3 * selection_score + 0.3 * arg_score + 0.4 * comp_score
        else:
            score = 0.5 * selection_score + 0.5 * arg_score

        results.append(EvalResult(
            instance_id=scenario["id"],
            prompt=scenario["prompt"],
            response=json.dumps({"tool": actual_tool, "args": actual_args}),
            score=round(score, 4),
            resolved=score >= 0.5,
            metadata={
                "category": scenario["category"],
                "expected_tool": expected_tool,
                "actual_tool": actual_tool,
                "selection_score": selection_score,
                "argument_score": arg_score,
                "composition_score": comp_score,
            },
        ))

    return results
