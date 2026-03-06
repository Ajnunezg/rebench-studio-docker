"""MMLU-Pro benchmark: multiple-choice knowledge evaluation."""

import re
import typing

# Sample MMLU-Pro problems across domains
MMLU_PRO_PROBLEMS = [
    {
        "instance_id": "mmlu_pro_001",
        "question": "In quantum mechanics, the Heisenberg uncertainty principle states that:",
        "choices": ["A) Position and momentum can both be measured with arbitrary precision",
                    "B) The product of uncertainties in position and momentum is at least \u210f/2",
                    "C) Energy is always conserved in quantum systems",
                    "D) Wave functions always collapse upon measurement"],
        "answer": "B",
        "domain": "physics"
    },
    {
        "instance_id": "mmlu_pro_002",
        "question": "Which data structure provides O(1) average-case time for insertion, deletion, and lookup?",
        "choices": ["A) Binary search tree", "B) Linked list", "C) Hash table", "D) Sorted array"],
        "answer": "C",
        "domain": "computer_science"
    },
    {
        "instance_id": "mmlu_pro_003",
        "question": "The Treaty of Westphalia (1648) is significant because it:",
        "choices": ["A) Ended World War I", "B) Established the concept of state sovereignty in international relations",
                    "C) Created the United Nations", "D) Unified the Holy Roman Empire"],
        "answer": "B",
        "domain": "history"
    },
    {
        "instance_id": "mmlu_pro_004",
        "question": "In organic chemistry, a reaction that adds H\u2082 across a double bond is called:",
        "choices": ["A) Oxidation", "B) Dehydration", "C) Hydrogenation", "D) Polymerization"],
        "answer": "C",
        "domain": "chemistry"
    },
    {
        "instance_id": "mmlu_pro_005",
        "question": "Bayes' theorem relates prior probability to posterior probability through:",
        "choices": ["A) Marginal likelihood only", "B) Prior times likelihood divided by evidence",
                    "C) Joint probability minus conditional", "D) Entropy maximization"],
        "answer": "B",
        "domain": "mathematics"
    },
]


def _extract_answer(response: str) -> str:
    """Extract the answer letter from a model response."""
    # Look for patterns like "A)", "B)", "(A)", "Answer: B", etc.
    match = re.search(r'(?:answer|choice|correct)[:\s]*\(?([A-D])\)?', response, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    # Look for standalone letter at start or end
    match = re.search(r'\b([A-D])\)', response)
    if match:
        return match.group(1).upper()
    # Last resort: first capital letter A-D found
    match = re.search(r'\b([A-D])\b', response)
    if match:
        return match.group(1).upper()
    return ""


def run_mmlu_pro(model_responses: typing.Optional[dict] = None) -> list:
    """Run MMLU-Pro benchmark.

    Args:
        model_responses: Optional dict mapping instance_id -> model response text.
            If None, returns problems for prompting.

    Returns:
        List of EvalResult-compatible dicts.
    """
    results = []
    for problem in MMLU_PRO_PROBLEMS:
        instance_id = problem["instance_id"]
        prompt = problem["question"] + "\n" + "\n".join(problem["choices"]) + "\nAnswer:"

        if model_responses and instance_id in model_responses:
            response = model_responses[instance_id]
            extracted = _extract_answer(response)
            correct = extracted == problem["answer"]
            score = 1.0 if correct else 0.0
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": response,
                "score": score,
                "resolved": correct,
                "expected": problem["answer"],
                "extracted": extracted,
                "domain": problem["domain"],
            })
        else:
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": "",
                "score": 0.0,
                "resolved": False,
                "expected": problem["answer"],
                "domain": problem["domain"],
            })

    return results
