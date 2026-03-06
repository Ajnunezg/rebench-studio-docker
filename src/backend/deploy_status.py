#!/usr/bin/env python3
"""Deployment readiness checks for Rebench Studio.

Provides ``check_deploy_status(results_root)`` which runs a battery of
lightweight environment probes and returns a structured report, plus
``print_deploy_status(status)`` for a human-readable summary.
"""

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def _check_python_version() -> dict[str, Any]:
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    ok = sys.version_info >= (3, 10)
    return {
        "name": "python_version",
        "status": "ok" if ok else "warning",
        "detail": version,
        "message": f"Python {version}" if ok else f"Python {version} (3.10+ recommended)",
    }


def _check_results_writable(results_root: Path) -> dict[str, Any]:
    try:
        results_root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(results_root), prefix=".deploy_check_")
        os.close(fd)
        os.unlink(tmp)
        return {
            "name": "results_writable",
            "status": "ok",
            "detail": str(results_root),
            "message": "Results directory is writable",
        }
    except OSError as exc:
        return {
            "name": "results_writable",
            "status": "error",
            "detail": str(results_root),
            "message": f"Results directory not writable: {exc}",
        }


def _check_tmux() -> dict[str, Any]:
    tmux_path = shutil.which("tmux")
    if tmux_path is None:
        return {
            "name": "tmux",
            "status": "warning",
            "detail": "not found",
            "message": "tmux not installed (dmux features unavailable)",
        }
    try:
        proc = subprocess.run(
            ["tmux", "-V"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        version = proc.stdout.strip() if proc.returncode == 0 else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        version = "unknown"
    return {
        "name": "tmux",
        "status": "ok",
        "detail": version,
        "message": f"tmux available ({version})",
    }


_API_KEY_NAMES = [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GOOGLE_API_KEY",
    "DEEPSEEK_API_KEY",
]


def _check_api_keys() -> dict[str, Any]:
    found: list[str] = []
    missing: list[str] = []
    for key in _API_KEY_NAMES:
        if os.environ.get(key):
            found.append(key)
        else:
            missing.append(key)
    # At least one key should be present
    if found:
        status = "ok"
        message = f"API keys configured: {', '.join(found)}"
    else:
        status = "warning"
        message = "No API keys configured"
    return {
        "name": "api_keys",
        "status": status,
        "detail": {"configured": found, "absent": missing},
        "message": message,
    }


def _check_docker_env() -> dict[str, Any]:
    in_docker = Path("/.dockerenv").exists() or os.environ.get("container") == "docker"
    return {
        "name": "docker_environment",
        "status": "ok",
        "detail": in_docker,
        "message": "Running inside Docker" if in_docker else "Running outside Docker",
    }


def _check_git_status() -> dict[str, Any]:
    target = os.environ.get("TARGET_CODEBASE", "")
    if not target or not Path(target).is_dir():
        return {
            "name": "git_status",
            "status": "ok",
            "detail": "no target codebase",
            "message": "No TARGET_CODEBASE configured",
        }
    try:
        proc = subprocess.run(
            ["git", "-C", target, "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return {
                "name": "git_status",
                "status": "warning",
                "detail": "not a git repo",
                "message": f"Target codebase at {target} is not a git repository",
            }
        dirty_count = len([line for line in proc.stdout.strip().splitlines() if line.strip()])
        if dirty_count:
            return {
                "name": "git_status",
                "status": "warning",
                "detail": f"{dirty_count} uncommitted changes",
                "message": f"Agent code has {dirty_count} uncommitted changes",
            }
        return {
            "name": "git_status",
            "status": "ok",
            "detail": "clean",
            "message": "Agent code working tree is clean",
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "name": "git_status",
            "status": "warning",
            "detail": str(exc),
            "message": f"Could not check git status: {exc}",
        }


_REQUIRED_PACKAGES = ["anthropic", "openai", "websockets"]


def _check_python_packages() -> dict[str, Any]:
    available: list[str] = []
    unavailable: list[str] = []
    for pkg in _REQUIRED_PACKAGES:
        try:
            __import__(pkg)
            available.append(pkg)
        except ImportError:
            unavailable.append(pkg)
    if unavailable:
        return {
            "name": "python_packages",
            "status": "warning",
            "detail": {"available": available, "missing": unavailable},
            "message": f"Missing packages: {', '.join(unavailable)}",
        }
    return {
        "name": "python_packages",
        "status": "ok",
        "detail": {"available": available, "missing": []},
        "message": f"All key packages available ({', '.join(available)})",
    }


def _check_disk_space(results_root: Path) -> dict[str, Any]:
    try:
        stat = os.statvfs(str(results_root))
        free_bytes = stat.f_bavail * stat.f_frsize
        free_gb = free_bytes / (1024 ** 3)
        if free_gb < 0.1:
            status = "error"
            message = f"Critically low disk space: {free_gb:.2f} GB free"
        elif free_gb < 1.0:
            status = "warning"
            message = f"Low disk space: {free_gb:.2f} GB free"
        else:
            status = "ok"
            message = f"Disk space: {free_gb:.1f} GB free"
        return {
            "name": "disk_space",
            "status": status,
            "detail": f"{free_gb:.2f} GB",
            "message": message,
        }
    except OSError as exc:
        return {
            "name": "disk_space",
            "status": "warning",
            "detail": str(exc),
            "message": f"Could not check disk space: {exc}",
        }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def check_deploy_status(results_root: Path) -> dict[str, Any]:
    """Run all readiness checks and return a structured report.

    Returns a dict with keys:
        overall: "ok" | "warning" | "error"
        checks: list of individual check dicts
        timestamp: ISO-8601 timestamp
    """
    checks = [
        _check_python_version(),
        _check_results_writable(results_root),
        _check_tmux(),
        _check_api_keys(),
        _check_docker_env(),
        _check_git_status(),
        _check_python_packages(),
        _check_disk_space(results_root),
    ]

    statuses = [c["status"] for c in checks]
    if "error" in statuses:
        overall = "error"
    elif "warning" in statuses:
        overall = "warning"
    else:
        overall = "ok"

    return {
        "overall": overall,
        "checks": checks,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


_STATUS_SYMBOLS = {
    "ok": "[OK]",
    "warning": "[WARN]",
    "error": "[ERR]",
}


def print_deploy_status(status: dict[str, Any]) -> None:
    """Print a human-readable status table to stdout."""
    overall = status.get("overall", "unknown")
    checks = status.get("checks", [])
    timestamp = status.get("timestamp", "")

    print("")
    print("=" * 60)
    print(f"  Deploy Readiness: {overall.upper()}")
    print(f"  Checked at: {timestamp}")
    print("=" * 60)
    for check in checks:
        symbol = _STATUS_SYMBOLS.get(check.get("status", ""), "[??]")
        name = check.get("name", "unknown")
        message = check.get("message", "")
        print(f"  {symbol:6s}  {name:<22s}  {message}")
    print("=" * 60)
    print("")
