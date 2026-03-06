"""Terminal-Bench: multi-turn CLI task evaluation."""

import re
import typing

TERMINAL_PROBLEMS = [
    {
        "instance_id": "terminal_001",
        "task": "Create a directory called 'project' and inside it create a file called 'README.md' with the content 'Hello World'.",
        "expected_commands": ["mkdir project", "echo 'Hello World' > project/README.md"],
        "validation": {
            "files_exist": ["project/README.md"],
            "file_contents": {"project/README.md": "Hello World"}
        }
    },
    {
        "instance_id": "terminal_002",
        "task": "Find all .py files in the current directory and count them.",
        "expected_commands": ["find . -name '*.py' | wc -l"],
        "validation": {
            "command_patterns": [r"find.*\.py", r"wc\s+-l|count|len"]
        }
    },
    {
        "instance_id": "terminal_003",
        "task": "Create a git repository, add a .gitignore file that ignores .env files, and make an initial commit.",
        "expected_commands": ["git init", "echo '.env' > .gitignore", "git add .", "git commit -m 'Initial commit'"],
        "validation": {
            "command_patterns": [r"git\s+init", r"\.gitignore", r"git\s+add", r"git\s+commit"]
        }
    },
    {
        "instance_id": "terminal_004",
        "task": "Write a Python one-liner that prints the numbers 1 through 10, each on a separate line.",
        "expected_commands": ["python3 -c \"for i in range(1,11): print(i)\""],
        "validation": {
            "command_patterns": [r"python3?\s+-c", r"range\(1\s*,\s*11\)|range\(10\)"]
        }
    },
    {
        "instance_id": "terminal_005",
        "task": "Use curl to download the contents of example.com and save it to a file called page.html.",
        "expected_commands": ["curl -o page.html https://example.com"],
        "validation": {
            "command_patterns": [r"curl.*example\.com", r"-o\s+page\.html|>\s*page\.html"]
        }
    },
]


def _score_terminal_response(response: str, problem: dict) -> typing.Tuple[float, str]:
    """Score a terminal benchmark response.

    Checks if the response contains the expected command patterns.
    """
    validation = problem.get("validation", {})
    total_checks = 0
    passed_checks = 0
    details = []

    # Check command patterns
    patterns = validation.get("command_patterns", [])
    for pat in patterns:
        total_checks += 1
        if re.search(pat, response, re.IGNORECASE):
            passed_checks += 1
            details.append(f"PASS  pattern '{pat}'")
        else:
            details.append(f"FAIL  pattern '{pat}'")

    # Check file existence mentions
    files = validation.get("files_exist", [])
    for f in files:
        total_checks += 1
        if f in response:
            passed_checks += 1
            details.append(f"PASS  file '{f}' mentioned")
        else:
            details.append(f"FAIL  file '{f}' not mentioned")

    # Check file content references
    contents = validation.get("file_contents", {})
    for fname, expected_content in contents.items():
        total_checks += 1
        if expected_content in response:
            passed_checks += 1
            details.append(f"PASS  content '{expected_content}' present")
        else:
            details.append(f"FAIL  content '{expected_content}' not found")

    if total_checks == 0:
        return (0.5, "No validation checks defined")

    score = passed_checks / total_checks
    explanation = "; ".join(details)
    return (score, explanation)


def run_terminal_bench(model_responses: typing.Optional[dict] = None) -> list:
    """Run Terminal-Bench benchmark.

    Args:
        model_responses: Optional dict mapping instance_id -> model response text.

    Returns:
        List of EvalResult-compatible dicts.
    """
    results = []
    for problem in TERMINAL_PROBLEMS:
        instance_id = problem["instance_id"]
        prompt = f"Task: {problem['task']}\n\nProvide the exact terminal commands needed to accomplish this task."

        if model_responses and instance_id in model_responses:
            response = model_responses[instance_id]
            score, explanation = _score_terminal_response(response, problem)
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": response,
                "score": score,
                "resolved": score >= 0.8,
                "explanation": explanation,
                "expected_commands": problem["expected_commands"],
            })
        else:
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": "",
                "score": 0.0,
                "resolved": False,
                "expected_commands": problem["expected_commands"],
            })

    return results
