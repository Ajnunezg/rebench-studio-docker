"""Shared agent command builder for Rebench Studio.

Centralizes the logic for building agent launch commands from
rebench-agent.json configuration. Used by run_agent.py, rebench_ui_server.py,
and the ADK test runner.
"""

from __future__ import annotations

import hashlib
import re
import shlex
from pathlib import Path
from typing import Any

SUPPORTED_PLACEHOLDERS = frozenset(
    {"model", "workers", "output_jsonl", "run_id", "results_root"}
)
DANGEROUS_TOKENS = re.compile(r"[;&|`]|\$\(|>>|<<|>\s|<\s")


def build_agent_command(config: dict[str, Any], run_vars: dict[str, str]) -> list[str]:
    """Build the agent subprocess command from config and run variables.

    Uses shlex.split for safe shell-like tokenization instead of str.split().

    Args:
        config: Parsed rebench-agent.json dict.
        run_vars: Mapping of placeholder names to values
                  (model, workers, output_jsonl, run_id, results_root).

    Returns:
        List of command parts ready for subprocess.
    """
    entry_point = str(config["entry_point"]).strip()
    parts = shlex.split(entry_point)

    args_template = str(config.get("args_template", "")).strip()
    if args_template:
        rendered = args_template.format_map(run_vars)
        parts.extend(shlex.split(rendered))

    return parts


def install_marker_path(config: dict[str, Any]) -> Path:
    """Return an install marker path scoped to the config's content hash.

    This prevents stale markers from persisting across config changes.
    """
    install_cmd = str(config.get("install_command", "")).strip()
    entry_point = str(config.get("entry_point", "")).strip()
    fingerprint = hashlib.sha256(f"{install_cmd}|{entry_point}".encode()).hexdigest()[:12]
    return Path(f"/tmp/rebench_agent_install_{fingerprint}.ok")
