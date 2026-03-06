"""ADK validate: static validation of rebench-agent.json configuration.

Catches configuration errors in seconds without building Docker or launching runs.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any

from agent_command import DANGEROUS_TOKENS, SUPPORTED_PLACEHOLDERS

MAX_CONFIG_SIZE = 65536
_NAME_UNSAFE = re.compile(r"[/\\]|\.\.|\x00")


def validate_config(
    config_path: Path,
) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """Validate a rebench-agent.json file.

    Returns:
        (config_dict_or_None, errors_list, warnings_list)
    """
    errors: list[str] = []
    warnings: list[str] = []

    # --- File-level checks ---
    if not config_path.exists():
        return None, [f"Config not found: {config_path}"], warnings

    if config_path.stat().st_size > MAX_CONFIG_SIZE:
        return None, ["Config file exceeds 64KB limit."], warnings

    try:
        raw = config_path.read_text(encoding="utf-8")
        config = json.loads(raw)
    except (json.JSONDecodeError, OSError) as exc:
        return None, [f"Failed to parse config: {exc}"], warnings

    if not isinstance(config, dict):
        return None, ["Config must be a JSON object."], warnings

    config_dir = config_path.parent

    # --- Required fields ---
    name = config.get("name", "")
    if not name or not str(name).strip():
        errors.append("'name' is required and cannot be empty.")
    elif _NAME_UNSAFE.search(str(name)):
        errors.append("'name' contains path-traversal characters (/, \\, or ..).")

    entry_point = config.get("entry_point", "")
    if not entry_point or not str(entry_point).strip():
        errors.append("'entry_point' is required and cannot be empty.")
    else:
        ep_str = str(entry_point).strip()
        # Check the script file exists relative to config dir
        ep_parts = shlex.split(ep_str)
        # The actual script is the last part that looks like a file
        script_file = None
        for part in ep_parts:
            if part.endswith(".py") or part.endswith(".sh"):
                script_file = part
                break
        if script_file:
            script_path = config_dir / script_file
            if not script_path.exists():
                errors.append(f"entry_point script not found: {script_path}")
            elif not script_file.endswith(".py") and not os.access(script_path, os.X_OK):
                warnings.append(f"entry_point script is not executable: {script_path}")

    args_template = str(config.get("args_template", ""))

    # --- Dangerous token checks ---
    for field in ("entry_point", "install_command"):
        val = str(config.get(field, ""))
        if DANGEROUS_TOKENS.search(val):
            errors.append(f"'{field}' contains forbidden shell tokens.")

    # --- Placeholder checks ---
    found_placeholders = set(re.findall(r"\{(\w+)\}", args_template))
    unsupported = found_placeholders - SUPPORTED_PLACEHOLDERS
    if unsupported:
        errors.append(f"Unsupported placeholders in args_template: {unsupported}")

    if "output_jsonl" not in found_placeholders and args_template:
        warnings.append("args_template does not include {output_jsonl} - results may not be captured.")

    # --- Dry-run template expansion ---
    if args_template:
        dummy_vars = {p: f"__dummy_{p}__" for p in SUPPORTED_PLACEHOLDERS}
        try:
            rendered = args_template.format_map(dummy_vars)
            shlex.split(rendered)
        except (ValueError, KeyError) as exc:
            errors.append(f"args_template expansion failed: {exc}")

    # --- Install command ---
    install_cmd = str(config.get("install_command", "")).strip()
    if install_cmd:
        # Check referenced requirements.txt
        if "requirements.txt" in install_cmd:
            req_path = config_dir / "requirements.txt"
            if not req_path.exists():
                warnings.append(f"install_command references requirements.txt but {req_path} not found.")

    # --- env values must be strings ---
    env = config.get("env")
    if env is not None:
        if not isinstance(env, dict):
            errors.append("'env' must be a JSON object.")
        else:
            bad_keys = [k for k, v in env.items() if not isinstance(v, str)]
            if bad_keys:
                errors.append(f"'env' values must be strings, not objects: {bad_keys}")

    # --- {AGENT_NAME} placeholder replacement ---
    if "{AGENT_NAME}" in raw:
        for key, val in config.items():
            if isinstance(val, str) and "{AGENT_NAME}" in val:
                errors.append(f"{{AGENT_NAME}} not replaced in field '{key}'.")
        for py_file in config_dir.glob("*.py"):
            try:
                content = py_file.read_text(encoding="utf-8")
                for line_no, line in enumerate(content.splitlines(), 1):
                    if "{AGENT_NAME}" in line:
                        errors.append(f"{{AGENT_NAME}} not replaced in {py_file.name}:{line_no}")
                        break
            except OSError:
                pass

    # --- requirements.txt parseable ---
    req_path = config_dir / "requirements.txt"
    if req_path.exists():
        try:
            lines = req_path.read_text(encoding="utf-8").splitlines()
            pkg_count = sum(1 for l in lines if l.strip() and not l.strip().startswith("#"))
            if pkg_count == 0:
                warnings.append("requirements.txt has no package entries.")
        except OSError as exc:
            warnings.append(f"Cannot read requirements.txt: {exc}")

    return config, errors, warnings


def print_results(
    errors: list[str], warnings: list[str], config_path: Path
) -> int:
    """Print validation results and return exit code."""
    print(f"\nValidating: {config_path}\n")

    if not errors and not warnings:
        print("  [PASS] All checks passed.")
        return 0

    for w in warnings:
        print(f"  [WARN] {w}")

    for e in errors:
        print(f"  [FAIL] {e}")

    if errors:
        print(f"\n  {len(errors)} error(s), {len(warnings)} warning(s).")
        return 1

    print(f"\n  0 errors, {len(warnings)} warning(s).")
    return 0


def run(config_path: Path | None = None) -> int:
    """Entry point for the validate subcommand."""
    if config_path is None:
        config_path = Path.cwd() / "rebench-agent.json"

    config, errors, warnings = validate_config(config_path)
    return print_results(errors, warnings, config_path)
