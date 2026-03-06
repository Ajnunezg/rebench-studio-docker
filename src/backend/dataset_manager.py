"""Dataset manager for Rebench Studio benchmarks.

Handles downloading, caching, and serving benchmark datasets.
Datasets are cached in results/.datasets/ directory.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger("rebench-datasets")

# Known datasets with their metadata (actual download URLs would be configured per-deployment)
DATASET_CATALOG: dict[str, dict[str, Any]] = {
    "humaneval": {
        "name": "HumanEval",
        "description": "164 Python programming problems from OpenAI",
        "format": "jsonl",
        "size_hint": "~100KB",
        "instances": 164,
    },
    "mmlu_pro": {
        "name": "MMLU-Pro",
        "description": "Challenging multi-task language understanding",
        "format": "jsonl",
        "size_hint": "~50MB",
        "instances": 12032,
    },
    "gsm8k": {
        "name": "GSM8K",
        "description": "Grade school math word problems",
        "format": "jsonl",
        "size_hint": "~10MB",
        "instances": 1319,
    },
    "math_500": {
        "name": "MATH-500",
        "description": "500 competition math problems",
        "format": "jsonl",
        "size_hint": "~5MB",
        "instances": 500,
    },
    "ifeval": {
        "name": "IFEval",
        "description": "Instruction following evaluation",
        "format": "jsonl",
        "size_hint": "~2MB",
        "instances": 541,
    },
    "tool_comp": {
        "name": "ToolComp",
        "description": "Tool use and function calling benchmark",
        "format": "jsonl",
        "size_hint": "~1MB",
        "instances": 200,
    },
}

_download_lock = threading.Lock()


def _datasets_dir(results_root: Path) -> Path:
    """Return the datasets cache directory."""
    d = results_root / ".datasets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_dataset(key: str, results_root: Path) -> Path | None:
    """Ensure a dataset is available locally. Returns path or None if unavailable.

    For now, this creates a placeholder manifest. In production, this would
    download from a configured source.
    """
    if key not in DATASET_CATALOG:
        return None

    ds_dir = _datasets_dir(results_root) / key
    manifest = ds_dir / "manifest.json"

    if manifest.exists():
        return ds_dir

    with _download_lock:
        # Double-check after acquiring lock
        if manifest.exists():
            return ds_dir

        ds_dir.mkdir(parents=True, exist_ok=True)
        catalog_entry = DATASET_CATALOG[key]

        manifest_data = {
            "key": key,
            "name": catalog_entry["name"],
            "status": "stub",
            "instances": catalog_entry["instances"],
            "format": catalog_entry["format"],
            "description": catalog_entry["description"],
        }
        manifest.write_text(
            json.dumps(manifest_data, indent=2) + "\n",
            encoding="utf-8",
        )
        logger.info("Created dataset stub for %s at %s", key, ds_dir)
        return ds_dir


def list_datasets(results_root: Path) -> list[dict[str, Any]]:
    """List all known datasets with their availability status."""
    result = []
    ds_dir = _datasets_dir(results_root)

    for key, info in sorted(DATASET_CATALOG.items()):
        entry = {
            "key": key,
            "name": info["name"],
            "description": info["description"],
            "format": info["format"],
            "size_hint": info["size_hint"],
            "instances": info["instances"],
            "available": (ds_dir / key / "manifest.json").exists(),
        }
        result.append(entry)

    return result


def get_dataset_path(key: str, results_root: Path) -> Path | None:
    """Get the path to a cached dataset, or None if not cached."""
    ds_dir = _datasets_dir(results_root) / key
    if (ds_dir / "manifest.json").exists():
        return ds_dir
    return None
