"""MATH-500 benchmark: competition-level math with symbolic/numeric answer extraction."""

import re
import typing

MATH500_PROBLEMS = [
    {
        "instance_id": "math500_001",
        "question": "What is the sum of the first 100 positive integers?",
        "answer": "5050",
        "level": "easy",
        "topic": "algebra"
    },
    {
        "instance_id": "math500_002",
        "question": "Find the derivative of f(x) = x^3 + 2x^2 - 5x + 3.",
        "answer": "3x^2 + 4x - 5",
        "level": "medium",
        "topic": "calculus"
    },
    {
        "instance_id": "math500_003",
        "question": "How many ways can you choose 3 items from a set of 10?",
        "answer": "120",
        "level": "easy",
        "topic": "combinatorics"
    },
    {
        "instance_id": "math500_004",
        "question": "What is the value of sin(π/6)?",
        "answer": "1/2",
        "level": "easy",
        "topic": "trigonometry"
    },
    {
        "instance_id": "math500_005",
        "question": "Solve for x: 2^x = 32",
        "answer": "5",
        "level": "easy",
        "topic": "algebra"
    },
]


def _normalize_answer(text: str) -> str:
    """Normalize a math answer for comparison."""
    text = text.strip().lower()
    # Remove common wrappers
    text = re.sub(r'\\boxed\{(.*?)\}', r'\1', text)
    text = re.sub(r'\$+', '', text)
    text = text.replace(' ', '')
    # Normalize fractions
    text = text.replace('\\frac{', '').replace('}{', '/').replace('}', '')
    return text


def _extract_math_answer(response: str) -> str:
    """Extract the final answer from a math response."""
    # Look for \\boxed{...} (handles one level of nesting)
    match = re.search(r'\\boxed\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}', response)
    if match:
        return match.group(1).strip()

    # Look for "the answer is X"
    match = re.search(r'(?:answer|result)\s+(?:is|=|:)\s*(.+?)(?:\.|$)', response, re.IGNORECASE)
    if match:
        return match.group(1).strip()

    # Look for "= X" at end of line
    match = re.search(r'=\s*(.+?)(?:\.|$)', response, re.MULTILINE)
    if match:
        return match.group(1).strip()

    # Last line as fallback
    lines = [l.strip() for l in response.strip().split('\n') if l.strip()]
    return lines[-1] if lines else ""


def _answers_match(extracted: str, expected: str) -> bool:
    """Check if extracted answer matches expected, with normalization."""
    norm_ext = _normalize_answer(extracted)
    norm_exp = _normalize_answer(expected)

    if norm_ext == norm_exp:
        return True

    # Try numeric comparison
    try:
        # Handle fractions like "1/2"
        def eval_frac(s):
            if '/' in s:
                parts = s.split('/')
                return float(parts[0]) / float(parts[1])
            return float(s)

        val_ext = eval_frac(norm_ext)
        val_exp = eval_frac(norm_exp)
        return abs(val_ext - val_exp) < 1e-6
    except (ValueError, ZeroDivisionError):
        pass

    return False


def run_math500(model_responses: typing.Optional[dict] = None) -> list:
    """Run MATH-500 benchmark.

    Args:
        model_responses: Optional dict mapping instance_id -> model response text.

    Returns:
        List of EvalResult-compatible dicts.
    """
    results = []
    for problem in MATH500_PROBLEMS:
        instance_id = problem["instance_id"]
        prompt = problem["question"] + "\nPut your final answer in \\boxed{}."

        if model_responses and instance_id in model_responses:
            response = model_responses[instance_id]
            extracted = _extract_math_answer(response)
            correct = _answers_match(extracted, problem["answer"])
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": response,
                "score": 1.0 if correct else 0.0,
                "resolved": correct,
                "expected": problem["answer"],
                "extracted": extracted,
                "level": problem["level"],
                "topic": problem["topic"],
            })
        else:
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": "",
                "score": 0.0,
                "resolved": False,
                "expected": problem["answer"],
                "level": problem["level"],
                "topic": problem["topic"],
            })

    return results
