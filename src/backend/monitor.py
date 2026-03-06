"""Production monitor: webhook ingestion, drift detection, rolling averages."""

import collections
import json
import os
import pathlib
import statistics
import threading
import time
import datetime
import uuid

RESULTS_ROOT = pathlib.Path(os.environ.get("RESULTS_ROOT", "/tmp/results"))
MONITOR_DIR = RESULTS_ROOT / ".monitor"
EVENTS_FILE = MONITOR_DIR / "events.jsonl"

_lock = threading.Lock()
_events: collections.deque[dict] = collections.deque(maxlen=5000)
_alerts: collections.deque[dict] = collections.deque(maxlen=100)
_loaded_from_disk = False


def _ensure_dirs():
    MONITOR_DIR.mkdir(parents=True, exist_ok=True)


def _load_events_from_disk():
    """Load persisted events from disk on first access."""
    global _loaded_from_disk
    if _loaded_from_disk:
        return
    _loaded_from_disk = True
    if not EVENTS_FILE.exists():
        return
    try:
        with open(EVENTS_FILE, "r") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        _events.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except OSError:
        pass


def _utcnow_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def ingest_webhook(payload: dict) -> dict:
    """Ingest a webhook event from a production system.

    Expected payload:
        {
            "model": str,
            "metric": str (e.g., "accuracy", "latency", "error_rate"),
            "value": float,
            "source": str (optional),
            "timestamp": str (optional, ISO format)
        }

    Returns:
        {"status": "ok", "event_id": str, "alerts": [...]}
    """
    _ensure_dirs()

    try:
        value = float(payload.get("value", 0))
    except (ValueError, TypeError):
        return {"status": "error", "error": "invalid value: must be a number"}

    event = {
        "event_id": f"evt_{uuid.uuid4().hex[:12]}",
        "model": payload.get("model", "unknown"),
        "metric": payload.get("metric", "unknown"),
        "value": value,
        "source": payload.get("source", "webhook"),
        "timestamp": payload.get("timestamp", _utcnow_iso()),
        "ingested_at": time.time(),
    }

    with _lock:
        _load_events_from_disk()
        _events.append(event)
        # Persist to disk
        with open(EVENTS_FILE, "a") as f:
            f.write(json.dumps(event) + "\n")

    # Check for drift
    alerts = detect_drift(event["model"], event["metric"])

    return {"status": "ok", "event_id": event["event_id"], "alerts": alerts}


def detect_drift(model: str, metric: str, window: int = 50, threshold: float = 2.0) -> list:
    """Detect metric drift using z-score over a rolling window.

    Args:
        model: Model name to filter events.
        metric: Metric name to analyze.
        window: Number of recent events to consider.
        threshold: Z-score threshold for drift detection.

    Returns:
        List of alert dicts.
    """
    with _lock:
        _load_events_from_disk()
        relevant = [e for e in _events if e["model"] == model and e["metric"] == metric]

    if len(relevant) < 5:
        return []

    values = [e["value"] for e in relevant[-window:]]
    if len(values) < 5:
        return []

    mean = statistics.mean(values[:-1])
    stdev = statistics.stdev(values[:-1]) if len(values) > 2 else 0.001
    if stdev < 0.001:
        stdev = 0.001

    latest = values[-1]
    z_score = abs(latest - mean) / stdev

    alerts = []
    if z_score > threshold:
        direction = "above" if latest > mean else "below"
        alert = {
            "type": "drift",
            "model": model,
            "metric": metric,
            "value": latest,
            "mean": round(mean, 4),
            "z_score": round(z_score, 2),
            "direction": direction,
            "severity": "warning" if z_score < 3.0 else "critical",
            "timestamp": _utcnow_iso(),
        }
        alerts.append(alert)
        with _lock:
            _alerts.append(alert)

    return alerts


def get_rolling_averages(model: str = None, metric: str = None, window: int = 20) -> dict:
    """Get rolling averages for metrics.

    Uses in-memory events only (which are loaded from disk on first access).

    Returns:
        Dict with per-model, per-metric rolling averages and time series.
    """
    with _lock:
        _load_events_from_disk()
        events = list(_events)

    # Filter
    if model:
        events = [e for e in events if e.get("model") == model]
    if metric:
        events = [e for e in events if e.get("metric") == metric]

    # Group by model+metric
    groups: dict[tuple, list] = {}
    for e in events:
        key = (e.get("model", "?"), e.get("metric", "?"))
        if key not in groups:
            groups[key] = []
        groups[key].append(e)

    result = {}
    for (m, met), group_events in groups.items():
        group_events.sort(key=lambda x: x.get("ingested_at", 0))
        values = [e["value"] for e in group_events]

        # Rolling average
        rolling = []
        for i in range(len(values)):
            start = max(0, i - window + 1)
            rolling.append(round(statistics.mean(values[start:i+1]), 4))

        key_str = f"{m}/{met}"
        result[key_str] = {
            "model": m,
            "metric": met,
            "count": len(values),
            "current": values[-1] if values else 0,
            "rolling_avg": rolling[-1] if rolling else 0,
            "min": min(values) if values else 0,
            "max": max(values) if values else 0,
            "time_series": [
                {"value": group_events[i]["value"], "rolling_avg": rolling[i],
                 "timestamp": group_events[i].get("timestamp", "")}
                for i in range(len(group_events))
            ][-100:],  # Last 100 points
        }

    return result


def get_alerts(limit: int = 50) -> list:
    """Get recent alerts."""
    with _lock:
        return list(_alerts)[-limit:]


def get_monitor_summary() -> dict:
    """Get a summary of the monitoring state."""
    with _lock:
        _load_events_from_disk()
        total_events = len(_events)
        total_alerts = len(_alerts)
        models = set()
        metrics = set()
        for e in _events:
            models.add(e.get("model", "?"))
            metrics.add(e.get("metric", "?"))

    return {
        "total_events": total_events,
        "total_alerts": total_alerts,
        "models_tracked": sorted(models),
        "metrics_tracked": sorted(metrics),
    }
