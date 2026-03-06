"""ADK test: launch an agent locally against a task file and validate output.

Provides a fast local feedback loop without Docker or the full server.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from adk_validate import validate_config
from agent_command import build_agent_command, install_marker_path


def _validate_output_jsonl(output_path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate agent output JSONL and return (rows, errors)."""
    if not output_path.exists():
        return [], ["Output file was not created by agent."]

    rows: list[dict[str, Any]] = []
    errors: list[str] = []

    with output_path.open(encoding="utf-8", errors="replace") as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"Line {line_no}: invalid JSON — {exc}")
                continue

            if not isinstance(obj, dict):
                errors.append(f"Line {line_no}: expected object, got {type(obj).__name__}")
                continue

            # Check task identifier
            task_id = obj.get("task") or obj.get("instance_id")
            if not task_id:
                errors.append(f"Line {line_no}: missing 'task' or 'instance_id' field.")

            # Check resolved field
            resolved = obj.get("resolved")
            if resolved is None:
                resolved = obj.get("solved")
            if resolved is None:
                resolved = obj.get("success")
            if resolved is None:
                errors.append(f"Line {line_no}: missing 'resolved', 'solved', or 'success' field.")

            rows.append(obj)

    return rows, errors


def run(
    config_path: Path | None = None,
    timeout: int = 300,
) -> int:
    """Entry point for the test subcommand."""
    if config_path is None:
        config_path = Path.cwd() / "rebench-agent.json"

    # Step 1: Validate config
    config, errors, warnings = validate_config(config_path)
    if errors:
        print("Config validation failed:")
        for e in errors:
            print(f"  [FAIL] {e}")
        return 1

    assert config is not None
    for w in warnings:
        print(f"  [WARN] {w}")

    config_dir = config_path.parent

    # Step 2: Create temporary run directory
    timestamp = int(time.time())
    run_dir = Path(f"/tmp/rebench-adk-test-{timestamp}")
    run_dir.mkdir(parents=True, exist_ok=True)
    output_jsonl = run_dir / "agent_output.jsonl"

    # Step 3: Run install command if needed
    install_cmd = str(config.get("install_command", "")).strip()
    if install_cmd:
        marker = install_marker_path(config)
        if marker.exists():
            print(f"Install already completed (marker: {marker.name}), skipping.")
        else:
            print(f"Running install: {install_cmd}")
            try:
                proc = subprocess.run(
                    shlex.split(install_cmd),
                    cwd=str(config_dir),
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if proc.returncode != 0:
                    print(f"Install failed (exit {proc.returncode}):")
                    print(proc.stderr[:500] if proc.stderr else "(no stderr)")
                    return 1
                marker.touch()
                print("Install succeeded.")
            except subprocess.TimeoutExpired:
                print("Install timed out after 120s.")
                return 1
            except OSError as exc:
                print(f"Install error: {exc}")
                return 1

    # Step 4: Build and run agent command
    run_vars = {
        "model": "adk-test",
        "workers": "1",
        "output_jsonl": str(output_jsonl),
        "run_id": f"adk-test-{timestamp}",
        "results_root": str(run_dir),
    }

    cmd = build_agent_command(config, run_vars)
    print(f"\nRunning: {' '.join(cmd)}")
    print(f"Working dir: {config_dir}")
    print(f"Output: {output_jsonl}")
    print("-" * 60)

    start_time = time.monotonic()
    exit_code = -1
    timed_out = False
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(config_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            preexec_fn=os.setsid,
        )

        assert proc.stdout is not None
        stdout_log = run_dir / "agent_stdout.log"

        # Stream stdout in a daemon thread so the main thread can enforce the timeout
        def _stream_output() -> None:
            with open(stdout_log, "w") as log_f:
                for line in proc.stdout:  # type: ignore[union-attr]
                    sys.stdout.write(line)
                    log_f.write(line)

        reader = threading.Thread(target=_stream_output, daemon=True)
        reader.start()

        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            # Kill process group
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    pass

        # Wait for the reader thread to finish draining output
        reader.join(timeout=5)
        exit_code = proc.returncode if proc.returncode is not None else -1

        if timed_out:
            print(f"\nAgent timed out after {timeout}s.")
    except OSError as exc:
        print(f"\nAgent launch error: {exc}")

    elapsed = round(time.monotonic() - start_time, 1)
    print("-" * 60)

    # Step 5: Validate output
    rows, output_errors = _validate_output_jsonl(output_jsonl)

    resolved = sum(1 for r in rows if r.get("resolved") is True or r.get("solved") is True or r.get("success") is True)
    total = len(rows)
    rate = (resolved / total * 100) if total > 0 else 0

    output_valid = len(output_errors) == 0 and total > 0

    # Step 6: Print summary
    print(f"""
Agent Test Results
==================
Exit code:       {exit_code}
Tasks completed: {total}
Resolved:        {resolved} ({rate:.0f}%)
Output valid:    {"YES" if output_valid else "NO"}
Elapsed:         {elapsed}s
Run directory:   {run_dir}
""")

    if output_errors:
        print("Output validation errors:")
        for e in output_errors:
            print(f"  {e}")

    return 0 if (exit_code == 0 and output_valid) else 1
