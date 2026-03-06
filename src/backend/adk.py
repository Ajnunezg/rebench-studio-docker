#!/usr/bin/env python3
"""Rebench Agent Development Kit (ADK).

Local agent development tooling: validate config, test locally, replay runs.

Usage:
    python3 adk.py validate ./my-agent/
    python3 adk.py test ./my-agent/ --tasks sample.jsonl --max-tasks 3
    python3 adk.py replay --run-id <id>
    python3 adk.py replay --output-jsonl results/run-1/agent_output.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adk_schemas import (
    CONFIG_SCHEMA,
    DANGEROUS_TOKENS,
    INSTANCE_ID_ALIASES,
    SUPPORTED_PLACEHOLDERS,
    VALID_RESOLVED_VALUES,
)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ValidationIssue:
    level: str  # "error", "warning", "pass"
    check: str
    message: str


@dataclass
class LocalTestReport:
    agent_name: str = ""
    tasks_processed: int = 0
    valid_results: int = 0
    invalid_results: int = 0
    resolved_count: int = 0
    total_time: float = 0.0
    exit_code: int = 0
    line_reports: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ReplayReport:
    total: int = 0
    resolved: int = 0
    failed: int = 0
    resolve_rate: float = 0.0
    cost_total: float = 0.0
    line_reports: list[dict[str, Any]] = field(default_factory=list)
    regressions: dict[str, Any] = field(default_factory=dict)
    leaderboard: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# ANSI colors
# ---------------------------------------------------------------------------

_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_RED = "\033[31m"
_CYAN = "\033[36m"
_BOLD = "\033[1m"
_RESET = "\033[0m"

_PASS = f"  {_GREEN}[PASS]{_RESET}"
_WARN = f"  {_YELLOW}[WARN]{_RESET}"
_FAIL = f"  {_RED}[FAIL]{_RESET}"


# ---------------------------------------------------------------------------
# validate_config
# ---------------------------------------------------------------------------

def _extract_script_file(entry_point: str) -> str | None:
    """Extract the script filename from an entry_point command.

    Scans for parts ending in .py or .sh rather than naively taking the
    last token (which breaks for "python3 agent.py --verbose").
    """
    parts = shlex.split(entry_point)
    for part in parts:
        if part.endswith(".py") or part.endswith(".sh"):
            return part
    # Fallback: if only one part, use it directly
    if len(parts) == 1:
        return parts[0]
    return None


def validate_config(config_path: Path, agent_dir: Path) -> list[ValidationIssue]:
    """Validate a rebench-agent.json config file.

    Checks:
    1. JSON syntax validity
    2. Required fields present: name, entry_point
    3. entry_point file exists relative to agent_dir
    4. args_template contains supported placeholders only
    5. install_command does not contain dangerous tokens
    6. env values are strings (not nested objects)
    7. Placeholder {AGENT_NAME} has been replaced
    8. If requirements.txt exists, verify it's parseable
    """
    issues: list[ValidationIssue] = []
    dangerous_re = re.compile(DANGEROUS_TOKENS)

    # 1. JSON syntax
    if not config_path.exists():
        issues.append(ValidationIssue("error", "JSON syntax", f"Config file not found: {config_path}"))
        return issues

    try:
        raw = config_path.read_text(encoding="utf-8")
        config = json.loads(raw)
    except json.JSONDecodeError as exc:
        issues.append(ValidationIssue("error", "JSON syntax", f"Invalid JSON: {exc}"))
        return issues
    except OSError as exc:
        issues.append(ValidationIssue("error", "JSON syntax", f"Cannot read file: {exc}"))
        return issues

    if not isinstance(config, dict):
        issues.append(ValidationIssue("error", "JSON syntax", "Config must be a JSON object"))
        return issues

    issues.append(ValidationIssue("pass", "JSON syntax", "JSON syntax valid"))

    # 2. Required fields
    missing = [f for f in CONFIG_SCHEMA["required"] if not config.get(f)]
    if missing:
        issues.append(ValidationIssue("error", "Required fields", f"Missing required fields: {', '.join(missing)}"))
    else:
        issues.append(ValidationIssue("pass", "Required fields", f"Required fields: {', '.join(CONFIG_SCHEMA['required'])}"))

    # 3. entry_point file exists
    entry_point = str(config.get("entry_point", "")).strip()
    if entry_point:
        script_file = _extract_script_file(entry_point)
        if script_file:
            script_path = agent_dir / script_file
            if script_path.exists():
                issues.append(ValidationIssue("pass", "Entry point exists", f"Entry point exists: {script_file}"))
            else:
                issues.append(ValidationIssue("error", "Entry point exists", f"Entry point file not found: {script_path}"))

    # 4. args_template placeholders
    args_template = str(config.get("args_template", ""))
    if args_template:
        found = set(re.findall(r"\{(\w+)\}", args_template))
        unsupported = found - SUPPORTED_PLACEHOLDERS
        if unsupported:
            issues.append(ValidationIssue("error", "Placeholders", f"Unsupported placeholders: {unsupported}"))
        else:
            issues.append(ValidationIssue("pass", "Placeholders", "All placeholders supported"))

        if "{results_root}" not in args_template:
            issues.append(ValidationIssue("warning", "Placeholders", "args_template missing {results_root} placeholder"))
    else:
        issues.append(ValidationIssue("warning", "Placeholders", "No args_template defined"))

    # 5. install_command safety
    install_cmd = str(config.get("install_command", ""))
    if install_cmd:
        if dangerous_re.search(install_cmd):
            issues.append(ValidationIssue("error", "Dangerous tokens", "install_command contains forbidden shell tokens"))
        else:
            issues.append(ValidationIssue("pass", "Dangerous tokens", "No dangerous tokens in install_command"))
    else:
        issues.append(ValidationIssue("pass", "Dangerous tokens", "No install_command (skip check)"))

    # Also check entry_point for dangerous tokens
    if entry_point and dangerous_re.search(entry_point):
        issues.append(ValidationIssue("error", "Dangerous tokens", "entry_point contains forbidden shell tokens"))

    # 6. env values are strings
    env = config.get("env")
    if env is not None:
        if not isinstance(env, dict):
            issues.append(ValidationIssue("error", "Env values", "env must be a JSON object"))
        else:
            bad_keys = [k for k, v in env.items() if not isinstance(v, str)]
            if bad_keys:
                issues.append(ValidationIssue("error", "Env values", f"env values must be strings, not objects: {bad_keys}"))
            else:
                issues.append(ValidationIssue("pass", "Env values", f"env values valid ({len(env)} keys)"))

    # 7. Check for unreplaced {AGENT_NAME} placeholder
    if "{AGENT_NAME}" in raw:
        for key, val in config.items():
            if isinstance(val, str) and "{AGENT_NAME}" in val:
                issues.append(ValidationIssue("error", "Placeholder replacement", f"{{AGENT_NAME}} not replaced in field '{key}'"))
        for py_file in agent_dir.glob("*.py"):
            try:
                content = py_file.read_text(encoding="utf-8")
                for line_no, line in enumerate(content.splitlines(), 1):
                    if "{AGENT_NAME}" in line:
                        issues.append(ValidationIssue("error", "Placeholder replacement", f"{{AGENT_NAME}} not replaced in {py_file.name}:{line_no}"))
                        break
            except OSError:
                pass
    else:
        issues.append(ValidationIssue("pass", "Placeholder replacement", "No unreplaced {AGENT_NAME} placeholders"))

    # 8. requirements.txt parseable
    req_path = agent_dir / "requirements.txt"
    if req_path.exists():
        try:
            lines = req_path.read_text(encoding="utf-8").splitlines()
            pkg_count = sum(1 for line in lines if line.strip() and not line.strip().startswith("#"))
            issues.append(ValidationIssue("pass", "requirements.txt", f"requirements.txt parseable ({pkg_count} packages)"))
        except OSError as exc:
            issues.append(ValidationIssue("warning", "requirements.txt", f"Cannot read requirements.txt: {exc}"))

    return issues


# ---------------------------------------------------------------------------
# validate_output_line
# ---------------------------------------------------------------------------

def validate_output_line(line: str, line_no: int) -> dict[str, Any]:
    """Validate a single JSONL output line from an agent."""
    report: dict[str, Any] = {"line": line_no, "valid": False, "errors": []}

    line = line.strip()
    if not line:
        report["errors"].append("Empty line")
        return report

    try:
        obj = json.loads(line)
    except json.JSONDecodeError as exc:
        report["errors"].append(f"Invalid JSON: {exc}")
        return report

    if not isinstance(obj, dict):
        report["errors"].append("Line must be a JSON object")
        return report

    # Check for instance_id (or task alias) — use presence check, not truthiness
    has_id = any(alias in obj for alias in INSTANCE_ID_ALIASES)
    if not has_id:
        report["errors"].append("Missing instance_id (or task)")

    instance_id = obj.get("instance_id") or obj.get("task", "")
    report["instance_id"] = instance_id

    # Check for resolved field
    resolved_raw = obj.get("resolved")
    if resolved_raw is None:
        report["errors"].append("Missing resolved field")
    else:
        resolved_str = str(resolved_raw).lower()
        if isinstance(resolved_raw, bool):
            report["resolved"] = resolved_raw
        elif resolved_str in VALID_RESOLVED_VALUES:
            report["resolved"] = resolved_str in {"true", "yes", "1", "ok", "success", "solved"}
        else:
            report["errors"].append(f"Invalid resolved value: {resolved_raw!r}")

    if not report["errors"]:
        report["valid"] = True
        report["resolved"] = report.get("resolved", False)

    return report


# ---------------------------------------------------------------------------
# run_local_test
# ---------------------------------------------------------------------------

def run_local_test(
    config_path: Path,
    tasks_file: Path,
    output_dir: Path | None = None,
    timeout: int = 300,
    max_tasks: int | None = None,
) -> LocalTestReport:
    """Run an agent locally on sample tasks."""
    report = LocalTestReport()
    agent_dir = config_path.parent

    # 1. Validate config first
    issues = validate_config(config_path, agent_dir)
    errors = [i for i in issues if i.level == "error"]
    if errors:
        print(f"\n{_RED}Config validation failed:{_RESET}")
        for issue in errors:
            print(f"  {_FAIL} {issue.message}")
        report.exit_code = 1
        return report

    config = json.loads(config_path.read_text(encoding="utf-8"))
    agent_name = config.get("name", "Agent")
    report.agent_name = agent_name

    # Check tasks_file exists
    if not tasks_file.exists():
        print(f"\n{_RED}Tasks file not found: {tasks_file}{_RESET}")
        report.exit_code = 1
        return report

    # 2. Create temp output dir if not specified
    if output_dir is None:
        tmp = tempfile.mkdtemp(prefix="rebench_adk_")
        output_dir = Path(tmp)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_jsonl = output_dir / "agent_output.jsonl"

    # 3. If max_tasks set, create a truncated copy of tasks_file
    actual_tasks_file = tasks_file
    with open(tasks_file) as f:
        all_lines = [line for line in f if line.strip()]
    task_count = len(all_lines)

    if max_tasks is not None and max_tasks < task_count:
        truncated = output_dir / "tasks_truncated.jsonl"
        with open(truncated, "w") as f:
            for line in all_lines[:max_tasks]:
                f.write(line if line.endswith("\n") else line + "\n")
        actual_tasks_file = truncated
        task_count = max_tasks

    # 4. Build command using the shared builder
    try:
        from agent_command import build_agent_command
        run_vars = {
            "model": "test-model",
            "workers": "1",
            "output_jsonl": str(output_jsonl),
            "run_id": "adk-test",
            "results_root": str(output_dir),
        }
        cmd = build_agent_command(config, run_vars)
    except ImportError:
        # Fallback: inline build with shlex.split for safety
        entry_point = str(config["entry_point"]).strip()
        cmd = shlex.split(entry_point)
        args_template = str(config.get("args_template", "")).strip()
        if args_template:
            run_vars = {
                "model": "test-model",
                "workers": "1",
                "output_jsonl": str(output_jsonl),
                "run_id": "adk-test",
                "results_root": str(output_dir),
            }
            rendered = args_template.format_map(run_vars)
            cmd.extend(shlex.split(rendered))

    qualifier = f" ({task_count} of {len(all_lines)} tasks)" if max_tasks and max_tasks < len(all_lines) else ""
    print(f"\n{_BOLD}Using config:{_RESET} {config_path}")
    print(f"{_BOLD}Agent:{_RESET} {agent_name} {config.get('version', '')}")
    print(f"{_BOLD}Entry point:{_RESET} {config['entry_point']}")
    print(f"{_BOLD}Tasks:{_RESET} {tasks_file}{qualifier}")
    print(f"{_BOLD}Output:{_RESET} {output_jsonl}")
    print()

    # 5. Launch subprocess with Popen for streaming output
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(agent_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        # Stream output in a daemon thread
        def _stream_output() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                sys.stdout.write(line)

        reader = threading.Thread(target=_stream_output, daemon=True)
        reader.start()

        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            print(f"\n{_RED}Agent timed out after {timeout}s{_RESET}")
            report.exit_code = -1
            report.total_time = timeout
            reader.join(timeout=2)
            return report

        reader.join(timeout=5)
        report.exit_code = proc.returncode if proc.returncode is not None else -1
    except OSError as exc:
        print(f"\n{_RED}Agent launch error: {exc}{_RESET}")
        report.exit_code = -2
        return report

    report.total_time = round(time.monotonic() - start, 1)

    # 6. Validate output JSONL
    if output_jsonl.exists():
        print(f"\n{_BOLD}Output Validation:{_RESET}")
        lines = output_jsonl.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            lr = validate_output_line(line, i)
            report.line_reports.append(lr)
            report.tasks_processed += 1
            if lr["valid"]:
                report.valid_results += 1
                status = f"{_GREEN}VALID{_RESET}"
                resolved_str = lr.get("resolved", False)
                instance_id = lr.get("instance_id", "?")
                print(f"  Line {i}: {status}  {{instance_id: \"{instance_id}\", resolved: {str(resolved_str).lower()}}}")
                if lr.get("resolved"):
                    report.resolved_count += 1
            else:
                report.invalid_results += 1
                status = f"{_RED}INVALID{_RESET}"
                print(f"  Line {i}: {status}  {'; '.join(lr['errors'])}")
    else:
        print(f"\n{_YELLOW}No output file generated at {output_jsonl}{_RESET}")

    # 7. Summary
    print(f"\n{_BOLD}Summary:{_RESET} {report.valid_results}/{report.tasks_processed} tasks completed, "
          f"{report.valid_results}/{report.tasks_processed} results valid, "
          f"{report.resolved_count}/{report.tasks_processed} resolved")
    avg = report.total_time / report.tasks_processed if report.tasks_processed > 0 else 0
    print(f"{_BOLD}Total time:{_RESET} {report.total_time}s | Avg: {avg:.1f}s/task")

    return report


# ---------------------------------------------------------------------------
# replay_run
# ---------------------------------------------------------------------------

def replay_run(
    run_id: str | None = None,
    output_jsonl: Path | None = None,
    results_root: Path = Path("results"),
) -> ReplayReport:
    """Re-process existing run output through validation and scoring."""
    report = ReplayReport()

    # 1. Locate the output file
    jsonl_path: Path | None = None
    run_dir: Path | None = None
    if output_jsonl is not None:
        jsonl_path = output_jsonl
    elif run_id is not None:
        run_dir = results_root / run_id
        candidates = [
            run_dir / "agent_output.jsonl",
            run_dir / "rebench" / "raw_results.merged.jsonl",
        ]
        for c in candidates:
            if c.exists():
                jsonl_path = c
                break
        if jsonl_path is None:
            print(f"{_RED}No output file found for run '{run_id}' in {run_dir}{_RESET}")
            return report
    else:
        print(f"{_RED}Must specify --run-id or --output-jsonl{_RESET}")
        return report

    if not jsonl_path.exists():
        print(f"{_RED}File not found: {jsonl_path}{_RESET}")
        return report

    # 2. Parse and validate
    print(f"\n{_BOLD}Replaying:{_RESET} {jsonl_path}")
    raw_rows: list[dict[str, Any]] = []
    file_lines = jsonl_path.read_text(encoding="utf-8").splitlines()

    for i, line in enumerate(file_lines, 1):
        if not line.strip():
            continue
        lr = validate_output_line(line, i)
        report.line_reports.append(lr)
        report.total += 1

        if lr["valid"]:
            if lr.get("resolved"):
                report.resolved += 1
            else:
                report.failed += 1

            # Parse the raw row for leaderboard/differ integration
            try:
                obj = json.loads(line)
                raw_rows.append(obj)
                cost = obj.get("cost")
                if cost is not None:
                    report.cost_total += float(cost)
            except (json.JSONDecodeError, ValueError, TypeError):
                pass
        else:
            report.failed += 1

    report.resolve_rate = (report.resolved / report.total * 100) if report.total > 0 else 0.0

    # 3. Display results
    print(f"\n{_BOLD}Results:{_RESET}")
    print(f"  Total tasks:    {report.total}")
    print(f"  Resolved:       {_GREEN}{report.resolved}{_RESET}")
    print(f"  Failed:         {_RED}{report.failed}{_RESET}")
    print(f"  Resolve rate:   {report.resolve_rate:.1f}%")
    if report.cost_total > 0:
        print(f"  Total cost:     ${report.cost_total:.4f}")

    # 4. Leaderboard scoring
    if run_id is not None and run_dir is not None:
        try:
            from leaderboard import build_leaderboard
            run_payload = {
                "run_id": run_id,
                "model": "unknown",
                "agent_type": "custom",
                "agent_name": "",
                "resolved_rebench_dataset": "",
                "updated_at": "",
                "raw_total_rows": report.total,
                "raw_failed_rows": report.failed,
            }
            # Try to get metadata from summary file
            for summary_name in ["rebench_v2_autonomous_summary.json", "summary.json"]:
                summary_path = run_dir / summary_name
                if summary_path.exists():
                    try:
                        summary = json.loads(summary_path.read_text(encoding="utf-8"))
                        run_payload["model"] = summary.get("model", "unknown")
                        run_payload["agent_name"] = summary.get("agent_name", "")
                        run_payload["agent_type"] = summary.get("agent_type", "custom")
                        run_payload["resolved_rebench_dataset"] = summary.get("resolved_rebench_dataset", "")
                        run_payload["updated_at"] = summary.get("timestamp", "")
                        break
                    except (json.JSONDecodeError, OSError):
                        pass

            lb = build_leaderboard([run_payload])
            report.leaderboard = lb
            entries = lb.get("entries", [])
            if entries:
                entry = entries[0]
                print(f"\n  {_BOLD}Leaderboard:{_RESET}")
                print(f"    Agent: {entry.get('agent', 'unknown')}")
                print(f"    Pass rate: {entry.get('pass_rate', 0) * 100:.1f}%")
                print(f"    Resolved: {entry.get('resolved', 0)}/{entry.get('total', 0)}")
        except ImportError:
            pass

    # 5. Check for regressions against a previous run
    if run_id is not None and run_dir is not None:
        try:
            all_runs = sorted(
                [d for d in results_root.iterdir() if d.is_dir() and d.name != ".trash" and d.name != run_id],
                key=lambda d: d.stat().st_mtime,
                reverse=True,
            )
            if all_runs:
                prev_run = all_runs[0]
                try:
                    from result_differ import compute_diff
                    diff = compute_diff(prev_run, run_dir)
                    report.regressions = diff
                    if diff.get("regression_detected"):
                        print(f"\n  {_RED}REGRESSION DETECTED{_RESET} vs {prev_run.name}")
                        rates = diff.get("pass_rates", {})
                        print(f"    Previous: {rates.get('run1', 0):.1f}%  Current: {rates.get('run2', 0):.1f}%  Delta: {rates.get('delta', 0):+.1f}%")
                    diff_summary = diff.get("summary", {})
                    if diff_summary.get("new_passes") or diff_summary.get("new_fails"):
                        print(f"\n  {_BOLD}Changes vs {prev_run.name}:{_RESET}")
                        if diff_summary.get("new_passes"):
                            print(f"    {_GREEN}New passes: {diff_summary['new_passes']}{_RESET}")
                        if diff_summary.get("new_fails"):
                            print(f"    {_RED}New fails: {diff_summary['new_fails']}{_RESET}")
                except ImportError:
                    pass
        except OSError:
            pass

    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        prog="rebench",
        description="Rebench Agent Development Kit",
    )
    sub = parser.add_subparsers(dest="command")

    # rebench validate
    val_p = sub.add_parser("validate", help="Validate agent config and code")
    val_p.add_argument("agent_dir", type=Path, help="Path to agent directory")

    # rebench test
    test_p = sub.add_parser("test", help="Run agent locally on sample tasks")
    test_p.add_argument("agent_dir", type=Path, help="Path to agent directory")
    test_p.add_argument("--tasks", type=Path, required=True, help="Path to tasks JSONL file")
    test_p.add_argument("--max-tasks", type=int, default=None, help="Max tasks to run")
    test_p.add_argument("--timeout", type=int, default=300, help="Timeout in seconds (default: 300)")
    test_p.add_argument("--output-dir", type=Path, default=None, help="Output directory")

    # rebench replay
    replay_p = sub.add_parser("replay", help="Re-process existing run output")
    replay_p.add_argument("--run-id", type=str, default=None, help="Run ID to replay")
    replay_p.add_argument("--output-jsonl", type=Path, default=None, help="Path to output JSONL file")
    replay_p.add_argument("--results-root", type=Path, default=Path("results"), help="Results root directory")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "validate":
        agent_dir = args.agent_dir.resolve()
        config_path = agent_dir / "rebench-agent.json"
        print(f"Validating {config_path} ...\n")
        issues = validate_config(config_path, agent_dir)

        errors = 0
        warnings = 0
        for issue in issues:
            if issue.level == "pass":
                print(f"{_PASS} {issue.message}")
            elif issue.level == "warning":
                print(f"{_WARN} {issue.message}")
                warnings += 1
            else:
                print(f"{_FAIL} {issue.message}")
                errors += 1

        print(f"\nResult: {errors} error(s), {warnings} warning(s).", end="")
        if errors:
            print(" Fix errors before deploying.")
            return 1
        elif warnings:
            print(" Consider fixing warnings.")
        else:
            print(" All checks passed.")
        return 0

    if args.command == "test":
        agent_dir = args.agent_dir.resolve()
        config_path = agent_dir / "rebench-agent.json"
        result = run_local_test(
            config_path=config_path,
            tasks_file=args.tasks.resolve(),
            output_dir=args.output_dir,
            timeout=args.timeout,
            max_tasks=args.max_tasks,
        )
        return result.exit_code

    if args.command == "replay":
        result = replay_run(
            run_id=args.run_id,
            output_jsonl=args.output_jsonl,
            results_root=args.results_root.resolve(),
        )
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
