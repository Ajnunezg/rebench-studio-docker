"""Generic evaluation runner for Rebench Studio benchmarks.

Provides a unified interface for running evaluations across different
benchmark types and normalizing results to a common schema.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class EvalResult:
    """Normalized result from a single evaluation instance."""
    instance_id: str
    prompt: str
    response: str
    score: float  # 0.0 to 1.0
    resolved: bool
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class EvalRunResult:
    """Aggregated results from a full evaluation run."""
    benchmark_key: str
    model: str
    run_id: str
    results: list[EvalResult]
    started_at: str
    completed_at: str
    config: dict[str, Any] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def resolved_count(self) -> int:
        return sum(1 for r in self.results if r.resolved)

    @property
    def pass_rate(self) -> float:
        if not self.results:
            return 0.0
        return self.resolved_count / len(self.results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "benchmark_key": self.benchmark_key,
            "model": self.model,
            "run_id": self.run_id,
            "total": self.total,
            "resolved": self.resolved_count,
            "pass_rate": round(self.pass_rate, 4),
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "config": self.config,
            "results": [
                {
                    "instance_id": r.instance_id,
                    "prompt": r.prompt[:500],  # Truncate for storage
                    "response": r.response[:1000],
                    "score": r.score,
                    "resolved": r.resolved,
                    "metadata": r.metadata,
                }
                for r in self.results
            ],
        }


# --- Scoring functions ---

def pass_rate(results: list[EvalResult]) -> float:
    """Fraction of results that are resolved."""
    if not results:
        return 0.0
    return sum(1 for r in results if r.resolved) / len(results)


def accuracy(results: list[EvalResult]) -> float:
    """Average score across all results."""
    if not results:
        return 0.0
    return sum(r.score for r in results) / len(results)


def exact_match(results: list[EvalResult]) -> float:
    """Fraction of results with score == 1.0."""
    if not results:
        return 0.0
    return sum(1 for r in results if r.score == 1.0) / len(results)


SCORING_FNS = {
    "pass_rate": pass_rate,
    "accuracy": accuracy,
    "exact_match": exact_match,
}


_CORE_FIELDS = {"instance_id", "prompt", "response", "score", "resolved"}


def _dicts_to_eval_results(raw: list[dict[str, Any]]) -> list[EvalResult]:
    """Convert list of raw dicts to EvalResult objects."""
    return [
        EvalResult(
            instance_id=r["instance_id"],
            prompt=r.get("prompt", ""),
            response=r.get("response", ""),
            score=r.get("score", 0.0),
            resolved=r.get("resolved", False),
            metadata={k: v for k, v in r.items() if k not in _CORE_FIELDS},
        )
        for r in raw
    ]


def run_eval(
    benchmark_key: str,
    model: str,
    config: dict[str, Any] | None = None,
    results_root: Path | None = None,
) -> EvalRunResult:
    """Run an evaluation for the given benchmark and model.

    This is a dispatcher that routes to the appropriate benchmark runner
    based on the benchmark_key. Returns normalized EvalRunResult.
    """
    from benchmark_registry import get_benchmark

    config = config or {}
    spec = get_benchmark(benchmark_key)
    if spec is None:
        raise ValueError(f"Unknown benchmark: {benchmark_key}")

    run_id = config.get("run_id") or f"eval-{benchmark_key}-{uuid.uuid4().hex[:8]}"
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # Route to appropriate runner
    runner_type = spec.runner_type
    results: list[EvalResult] = []

    if runner_type == "humaneval":
        from benchmarks.humaneval_bench import run_humaneval
        results = run_humaneval(model, config)
    elif runner_type == "tool_bench":
        from benchmarks.tool_bench import run_tool_bench
        results = run_tool_bench(model, config)
    elif runner_type == "swebench":
        pass  # SWE-bench suites use the existing harness
    elif runner_type == "mmlu_pro":
        from benchmarks.mmlu_pro_bench import run_mmlu_pro
        results = _dicts_to_eval_results(run_mmlu_pro(config.get("model_responses")))
    elif runner_type == "gsm8k":
        from benchmarks.gsm8k_bench import run_gsm8k
        results = _dicts_to_eval_results(run_gsm8k(config.get("model_responses")))
    elif runner_type == "math500":
        from benchmarks.math500_bench import run_math500
        results = _dicts_to_eval_results(run_math500(config.get("model_responses")))
    elif runner_type == "ifeval":
        from benchmarks.ifeval_bench import run_ifeval
        results = _dicts_to_eval_results(run_ifeval(config.get("model_responses")))
    elif runner_type == "terminal_bench":
        from benchmarks.terminal_bench import run_terminal_bench
        results = _dicts_to_eval_results(run_terminal_bench(config.get("model_responses")))
    else:
        raise ValueError(f"Unknown runner_type: {runner_type}")

    completed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    run_result = EvalRunResult(
        benchmark_key=benchmark_key,
        model=model,
        run_id=run_id,
        results=results,
        started_at=started_at,
        completed_at=completed_at,
        config=config,
    )

    # Save results if results_root provided
    if results_root is not None:
        _save_results(run_result, results_root)

    return run_result


def _save_results(run_result: EvalRunResult, results_root: Path) -> None:
    """Save evaluation results to disk."""
    run_dir = results_root / run_result.run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Write summary
    summary = {
        "run_id": run_result.run_id,
        "benchmark_key": run_result.benchmark_key,
        "model": run_result.model,
        "status": "completed",
        "total": run_result.total,
        "resolved": run_result.resolved_count,
        "pass_rate": round(run_result.pass_rate, 4),
        "started_at": run_result.started_at,
        "completed_at": run_result.completed_at,
        "timestamp": run_result.completed_at,
        "raw_total_rows": run_result.total,
        "raw_failed_rows": run_result.total - run_result.resolved_count,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )

    # Write detailed results as JSONL
    results_dir = run_dir / "rebench"
    results_dir.mkdir(exist_ok=True)
    with (results_dir / "raw_results.merged.jsonl").open("w", encoding="utf-8") as f:
        for r in run_result.results:
            row = {
                "instance_id": r.instance_id,
                "resolved": r.resolved,
                "score": r.score,
                "metadata": r.metadata,
            }
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
