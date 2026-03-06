"""Latency tracker with thread-safe ring buffer."""

import collections
import json
import os
import pathlib
import threading
import time

RESULTS_ROOT = pathlib.Path(os.environ.get("RESULTS_ROOT", "/tmp/results"))
LOG_PATH = RESULTS_ROOT / ".latency_log.jsonl"

_lock = threading.Lock()
_buffer: list[dict] = []
_FLUSH_INTERVAL = 50  # Flush every 50 entries


def record(model, ttft_ms, tokens_per_sec, total_latency_ms, tokens_in=0, tokens_out=0):
    """Record a latency measurement."""
    entry = {
        "model": model,
        "ttft_ms": round(ttft_ms, 2),
        "tokens_per_sec": round(tokens_per_sec, 2),
        "total_latency_ms": round(total_latency_ms, 2),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "timestamp": time.time(),
    }
    with _lock:
        _buffer.append(entry)
        if len(_buffer) >= _FLUSH_INTERVAL:
            _flush_to_disk()


def _flush_to_disk():
    """Append current buffer contents to the JSONL log file and clear buffer."""
    if not _buffer:
        return
    RESULTS_ROOT.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        for entry in _buffer:
            f.write(json.dumps(entry) + "\n")
    _buffer.clear()


def get_stats(model=None):
    """Compute P50/P95/P99 percentiles for latency metrics.

    Args:
        model: Optional model name to filter by. If None, returns stats for all models.

    Returns:
        dict with per-model stats including percentiles.
    """
    # Load all data: unflushed buffer + historical disk data
    # Use a dict keyed by timestamp to deduplicate
    seen_timestamps = set()
    entries = []

    with _lock:
        for e in _buffer:
            ts = e.get("timestamp", 0)
            if ts not in seen_timestamps:
                seen_timestamps.add(ts)
                entries.append(e)

    if LOG_PATH.exists():
        try:
            with open(LOG_PATH, "r") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            e = json.loads(line)
                            ts = e.get("timestamp", 0)
                            if ts not in seen_timestamps:
                                seen_timestamps.add(ts)
                                entries.append(e)
                        except json.JSONDecodeError:
                            pass
        except OSError:
            pass

    if model:
        entries = [e for e in entries if e.get("model") == model]

    # Group by model
    by_model: dict[str, list] = {}
    for e in entries:
        m = e.get("model", "unknown")
        if m not in by_model:
            by_model[m] = []
        by_model[m].append(e)

    result = {}
    for m, model_entries in by_model.items():
        ttft_values = [e["ttft_ms"] for e in model_entries if "ttft_ms" in e]
        tps_values = [e["tokens_per_sec"] for e in model_entries if "tokens_per_sec" in e]
        latency_values = [e["total_latency_ms"] for e in model_entries if "total_latency_ms" in e]

        def percentiles(values):
            if not values:
                return {"p50": 0, "p95": 0, "p99": 0, "count": 0}
            sorted_vals = sorted(values)
            n = len(sorted_vals)
            return {
                "p50": round(sorted_vals[int(n * 0.5)] if n > 0 else 0, 2),
                "p95": round(sorted_vals[min(int(n * 0.95), n - 1)] if n > 0 else 0, 2),
                "p99": round(sorted_vals[min(int(n * 0.99), n - 1)] if n > 0 else 0, 2),
                "count": n,
            }

        result[m] = {
            "ttft": percentiles(ttft_values),
            "tokens_per_sec": percentiles(tps_values),
            "total_latency": percentiles(latency_values),
            "total_requests": len(model_entries),
        }

    return result


def flush():
    """Force flush the buffer to disk."""
    with _lock:
        _flush_to_disk()
