"""Heartbeat protocol for run status monitoring and failure pattern detection."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


_FAILURE_PATTERNS = [
    (re.compile(r"rate.?limit", re.I), "Rate limited"),
    (re.compile(r"429\s", re.I), "HTTP 429 — rate limited"),
    (re.compile(r"CUDA.?OOM|out.of.memory", re.I), "GPU out of memory"),
    (re.compile(r"connection.?refused", re.I), "Connection refused"),
    (re.compile(r"token.?limit|context.?length.?exceeded", re.I), "Token limit exceeded"),
    (re.compile(r"APIError|api_error", re.I), "API error"),
    (re.compile(r"timeout|timed?.?out", re.I), "Request timeout"),
    (re.compile(r"quota.?exceeded", re.I), "API quota exceeded"),
    (re.compile(r"insufficient.?funds|billing", re.I), "Billing/payment issue"),
    (re.compile(r"SIGKILL|killed|OOM.?killer", re.I), "Process killed (OOM?)"),
    (re.compile(r"docker.?daemon.?not.?running", re.I), "Docker daemon not running"),
]


def _tail_lines(path: Path, n: int = 20) -> list[str]:
    """Read the last *n* lines of a file efficiently."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            # Read last 8KB at most — plenty for 20 lines
            chunk_size = min(size, 8192)
            f.seek(max(0, size - chunk_size))
            data = f.read()
        lines = data.decode("utf-8", errors="replace").splitlines()
        return lines[-n:]
    except OSError:
        return []


def _atomic_write_json(path: Path, payload: dict | list) -> None:
    """Write JSON atomically via tmp+rename to avoid partial reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f, ensure_ascii=True)
            f.write("\n")
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _scan_for_issues(lines: list[str]) -> list[dict]:
    """Match lines against known failure patterns."""
    issues: list[dict] = []
    seen: set[str] = set()
    for line in lines:
        for pattern, label in _FAILURE_PATTERNS:
            if pattern.search(line):
                if label not in seen:
                    issues.append({"pattern": label, "line": line.strip()[:200]})
                    seen.add(label)
                break
    return issues


class HeartbeatWriter:
    """Lightweight heartbeat emitter for long-running agent processes."""

    def __init__(self, run_root: Path, interval_s: float = 30.0):
        self.run_root = run_root
        self.path = run_root / "heartbeat.json"
        self.warnings_path = run_root / "early_warnings.json"
        self.start_time = time.monotonic()
        self.interval = interval_s
        self._warnings: list[dict] = []
        self._tasks_completed: int = 0

    def tick(self, phase: str, pid: int, stderr_path: Path | None = None) -> dict:
        """Write heartbeat. Call every `interval` seconds from the poll loop."""
        # Count tasks completed by scanning output JSONL line count
        output_jsonl = self.run_root / "agent_output.jsonl"
        if output_jsonl.exists():
            try:
                with open(output_jsonl) as f:
                    self._tasks_completed = sum(1 for _ in f)
            except OSError:
                pass

        hb: dict = {
            "alive": True,
            "elapsed_s": round(time.monotonic() - self.start_time, 1),
            "phase": phase,
            "pid": pid,
            "tasks_completed": self._tasks_completed,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if stderr_path and stderr_path.exists():
            tail = _tail_lines(stderr_path, n=20)
            hb["last_stderr_lines"] = tail[-5:]
            issues = _scan_for_issues(tail)
            hb["detected_issues"] = issues
            # Persist new warnings to early_warnings.json (deduplicated)
            seen_labels = {w["pattern"] for w in self._warnings}
            new_warnings = [i for i in issues if i["pattern"] not in seen_labels]
            if new_warnings:
                for w in new_warnings:
                    self._warnings.append({
                        "pattern": w["pattern"],
                        "line": w.get("line", ""),
                        "detected_at_s": round(time.monotonic() - self.start_time, 1),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
                _atomic_write_json(self.warnings_path, self._warnings)
        hb["warnings"] = [w["pattern"] for w in self._warnings]
        _atomic_write_json(self.path, hb)
        return hb

    def finalize(self, exit_code: int) -> dict:
        """Write final heartbeat with exit status."""
        hb: dict = {
            "alive": False,
            "elapsed_s": round(time.monotonic() - self.start_time, 1),
            "phase": "finished",
            "exit_code": exit_code,
            "tasks_completed": self._tasks_completed,
            "warnings": [w["pattern"] for w in self._warnings],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_write_json(self.path, hb)
        return hb
