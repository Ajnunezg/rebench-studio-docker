"""IFEval benchmark: instruction following constraint checking."""

import re
import typing

IFEVAL_PROBLEMS = [
    {
        "instance_id": "ifeval_001",
        "prompt": "Write a short poem about the ocean. Your response must be exactly 4 lines long.",
        "constraints": [
            {"type": "line_count", "value": 4}
        ]
    },
    {
        "instance_id": "ifeval_002",
        "prompt": "Explain what machine learning is. Your response must contain at least 50 words and include the word 'algorithm' at least twice.",
        "constraints": [
            {"type": "min_words", "value": 50},
            {"type": "keyword_count", "keyword": "algorithm", "min_count": 2}
        ]
    },
    {
        "instance_id": "ifeval_003",
        "prompt": "List 5 fruits. Each fruit must be on its own line. Do not use any bullet points or numbers.",
        "constraints": [
            {"type": "line_count", "value": 5},
            {"type": "no_pattern", "pattern": r"^[\d\-\*\•]"}
        ]
    },
    {
        "instance_id": "ifeval_004",
        "prompt": "Write a sentence that is a palindrome (reads the same forwards and backwards, ignoring spaces and punctuation).",
        "constraints": [
            {"type": "palindrome"}
        ]
    },
    {
        "instance_id": "ifeval_005",
        "prompt": "Describe your favorite season in ALL CAPS. The response must be between 20 and 40 words.",
        "constraints": [
            {"type": "all_caps"},
            {"type": "min_words", "value": 20},
            {"type": "max_words", "value": 40}
        ]
    },
]


def _check_constraint(response: str, constraint: dict) -> typing.Tuple[bool, str]:
    """Check a single constraint against a response.

    Returns:
        (passed, explanation) tuple.
    """
    ctype = constraint["type"]

    if ctype == "line_count":
        lines = [l for l in response.strip().split('\n') if l.strip()]
        expected = constraint["value"]
        passed = len(lines) == expected
        return (passed, f"Line count: {len(lines)} (expected {expected})")

    if ctype == "min_words":
        words = len(response.split())
        min_val = constraint["value"]
        passed = words >= min_val
        return (passed, f"Word count: {words} (min {min_val})")

    if ctype == "max_words":
        words = len(response.split())
        max_val = constraint["value"]
        passed = words <= max_val
        return (passed, f"Word count: {words} (max {max_val})")

    if ctype == "keyword_count":
        keyword = constraint["keyword"].lower()
        count = response.lower().count(keyword)
        min_count = constraint.get("min_count", 1)
        passed = count >= min_count
        return (passed, f"Keyword '{keyword}' found {count} times (min {min_count})")

    if ctype == "no_pattern":
        pattern = constraint["pattern"]
        lines = response.strip().split('\n')
        violations = [l for l in lines if re.match(pattern, l.strip())]
        passed = len(violations) == 0
        return (passed, f"Pattern violations: {len(violations)}")

    if ctype == "all_caps":
        alpha_chars = [c for c in response if c.isalpha()]
        if not alpha_chars:
            return (False, "No alphabetic characters found")
        caps_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
        passed = caps_ratio == 1.0
        return (passed, f"Caps ratio: {caps_ratio:.1%}")

    if ctype == "palindrome":
        cleaned = re.sub(r'[^a-zA-Z]', '', response).lower()
        passed = cleaned == cleaned[::-1] and len(cleaned) > 0
        return (passed, f"Palindrome check: {'yes' if passed else 'no'}")

    return (False, f"Unknown constraint type: {ctype}")


def run_ifeval(model_responses: typing.Optional[dict] = None) -> list:
    """Run IFEval benchmark.

    Args:
        model_responses: Optional dict mapping instance_id -> model response text.

    Returns:
        List of EvalResult-compatible dicts.
    """
    results = []
    for problem in IFEVAL_PROBLEMS:
        instance_id = problem["instance_id"]

        if model_responses and instance_id in model_responses:
            response = model_responses[instance_id]
            constraint_results = []
            all_passed = True
            for c in problem["constraints"]:
                passed, explanation = _check_constraint(response, c)
                constraint_results.append({"constraint": c["type"], "passed": passed, "detail": explanation})
                if not passed:
                    all_passed = False

            total_constraints = len(problem["constraints"])
            passed_constraints = sum(1 for cr in constraint_results if cr["passed"])
            score = passed_constraints / max(total_constraints, 1)

            results.append({
                "instance_id": instance_id,
                "prompt": problem["prompt"],
                "response": response,
                "score": score,
                "resolved": all_passed,
                "constraint_results": constraint_results,
            })
        else:
            results.append({
                "instance_id": instance_id,
                "prompt": problem["prompt"],
                "response": "",
                "score": 0.0,
                "resolved": False,
                "constraints": [c["type"] for c in problem["constraints"]],
            })

    return results
