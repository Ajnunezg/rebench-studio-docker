"""GSM8K benchmark: grade school math word problems with numeric answer extraction."""

import re
import typing

# Sample GSM8K problems
GSM8K_PROBLEMS = [
    {
        "instance_id": "gsm8k_001",
        "question": "Janet's ducks lay 16 eggs per day. She eats three for breakfast every morning and bakes muffins for her friends every day with four. She sells every egg she doesn't use at the farmers' market for $2 each. How much in dollars does she make every day at the farmers' market?",
        "answer": 18
    },
    {
        "instance_id": "gsm8k_002",
        "question": "A robe takes 2 bolts of blue fiber and half that much white fiber. How many bolts in total does it take?",
        "answer": 3
    },
    {
        "instance_id": "gsm8k_003",
        "question": "Josh decides to try flipping a house. He buys a house for $80,000 and then puts in $50,000 in repairs. This increased the value of the house by 150%. How much profit did he make?",
        "answer": 70000
    },
    {
        "instance_id": "gsm8k_004",
        "question": "James decides to run 3 sprints 3 times a week. He runs 60 meters each sprint. How many total meters does he run a week?",
        "answer": 540
    },
    {
        "instance_id": "gsm8k_005",
        "question": "Every day, Wendi feeds each of her chickens three cups of mixed chicken feed, containing seeds, mealworms and vegetables to help keep them healthy. She gives the chickens their feed in three separate meals. In the morning, she gives her flock of chickens 15 cups of feed. In the afternoon, she gives her chickens another 25 cups of feed. If the carry-over from yesterday was 10 cups, and the evening meal uses the leftover feed for the day, how many chickens does Wendi have?",
        "answer": 20
    },
]


def _extract_numeric_answer(response: str) -> typing.Optional[float]:
    """Extract the final numeric answer from a model response.

    Looks for patterns like:
    - "The answer is 42"
    - "#### 42"
    - "$42" or "42 dollars"
    - Final number in the response
    """
    # GSM8K format: #### <number>
    match = re.search(r'####\s*(-?[\d,]+\.?\d*)', response)
    if match:
        return float(match.group(1).replace(',', ''))

    # "The answer is X"
    match = re.search(r'(?:answer|result|total)\s+(?:is|=|:)\s*\$?(-?[\d,]+\.?\d*)', response, re.IGNORECASE)
    if match:
        return float(match.group(1).replace(',', ''))

    # Dollar amount
    match = re.search(r'\$(-?[\d,]+\.?\d*)', response)
    if match:
        return float(match.group(1).replace(',', ''))

    # Last number in the response (common pattern)
    numbers = re.findall(r'(-?[\d,]+\.?\d*)', response)
    if numbers:
        try:
            return float(numbers[-1].replace(',', ''))
        except ValueError:
            pass

    return None


def run_gsm8k(model_responses: typing.Optional[dict] = None) -> list:
    """Run GSM8K benchmark.

    Args:
        model_responses: Optional dict mapping instance_id -> model response text.

    Returns:
        List of EvalResult-compatible dicts.
    """
    results = []
    for problem in GSM8K_PROBLEMS:
        instance_id = problem["instance_id"]
        prompt = problem["question"] + "\nShow your work step by step. End with: #### <answer>"

        if model_responses and instance_id in model_responses:
            response = model_responses[instance_id]
            extracted = _extract_numeric_answer(response)
            correct = extracted is not None and abs(extracted - problem["answer"]) < 0.01
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": response,
                "score": 1.0 if correct else 0.0,
                "resolved": correct,
                "expected": problem["answer"],
                "extracted": extracted,
            })
        else:
            results.append({
                "instance_id": instance_id,
                "prompt": prompt,
                "response": "",
                "score": 0.0,
                "resolved": False,
                "expected": problem["answer"],
            })

    return results
