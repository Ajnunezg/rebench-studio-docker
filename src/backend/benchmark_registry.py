"""Benchmark registry for Rebench Studio.

Central catalog of all supported benchmark suites with metadata,
category grouping, and lookup functions.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

@dataclass(frozen=True)
class BenchmarkSpec:
    """Descriptor for a single benchmark suite."""
    key: str
    label: str
    category: str  # coding, knowledge, math, agentic, tool_use
    split: str
    runner_type: str
    metrics_schema: list[str]
    scoring_fn: str

_registry: dict[str, BenchmarkSpec] = {}
_loaded = False
_load_lock = threading.Lock()

def _ensure_loaded() -> None:
    """Load benchmarks from benchmarks.json on first access (thread-safe)."""
    global _loaded
    if _loaded:
        return
    with _load_lock:
        if _loaded:
            return
        json_path = Path(__file__).parent / "benchmarks.json"
        if json_path.exists():
            data = json.loads(json_path.read_text(encoding="utf-8"))
            for item in data.get("benchmarks", []):
                spec = BenchmarkSpec(
                    key=item["key"],
                    label=item["label"],
                    category=item["category"],
                    split=item.get("split", ""),
                    runner_type=item.get("runner_type", ""),
                    metrics_schema=item.get("metrics_schema", []),
                    scoring_fn=item.get("scoring_fn", "pass_rate"),
                )
                _registry[spec.key] = spec
        _loaded = True

def get_benchmark(key: str) -> BenchmarkSpec | None:
    """Get a benchmark by key, or None."""
    _ensure_loaded()
    return _registry.get(key)

def list_benchmarks() -> list[dict[str, Any]]:
    """Return all benchmarks as serializable dicts."""
    _ensure_loaded()
    return [
        {
            "key": s.key,
            "label": s.label,
            "category": s.category,
            "split": s.split,
            "runner_type": s.runner_type,
            "metrics_schema": s.metrics_schema,
            "scoring_fn": s.scoring_fn,
        }
        for s in sorted(_registry.values(), key=lambda s: (s.category, s.key))
    ]

def list_by_category(category: str) -> list[dict[str, Any]]:
    """Return benchmarks filtered by category."""
    return [b for b in list_benchmarks() if b["category"] == category]
