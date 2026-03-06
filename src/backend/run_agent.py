"""Generic agent runner for Rebench Studio.

Loads and validates /app/target/rebench-agent.json, runs the configured
agent entry point, captures logs, and writes a rebench_v2_autonomous_summary.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from agent_command import build_agent_command, install_marker_path
from heartbeat import HeartbeatWriter
from reproducibility import capture_snapshot, check_drift


class _JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
                  + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            entry["exception"] = self.formatException(record.exc_info)
        for key in ("run_id", "model", "workers", "exit_code", "elapsed_seconds", "result_count"):
            val = getattr(record, key, None)
            if val is not None:
                entry[key] = val
        return json.dumps(entry, ensure_ascii=True)


_log_handler = logging.StreamHandler(sys.stderr)
_log_handler.setFormatter(_JsonLogFormatter())
logging.root.handlers = [_log_handler]
logging.root.setLevel(logging.INFO)
logger = logging.getLogger("run_agent")

SUPPORTED_PLACEHOLDERS = frozenset(
    {"model", "workers", "output_jsonl", "run_id", "results_root"}
)
DANGEROUS_TOKENS = re.compile(r"[;&|`]|\$\(|>>|<<|>\s|<\s")
MAX_CONFIG_SIZE = 65536
TARGET_DIR = Path("/app/target")
CONFIG_FILENAME = "rebench-agent.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--model", default="")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--results-root", default="results")
    return parser.parse_args()


def validate_config(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    entry_point = config.get("entry_point", "")
    if not entry_point or not str(entry_point).strip():
        errors.append("entry_point is required and cannot be empty.")

    for field in ("entry_point", "install_command"):
        val = str(config.get(field, ""))
        if DANGEROUS_TOKENS.search(val):
            errors.append(f"{field} contains forbidden shell tokens.")

    args_template = str(config.get("args_template", ""))
    found = set(re.findall(r"\{(\w+)\}", args_template))
    unsupported = found - SUPPORTED_PLACEHOLDERS
    if unsupported:
        errors.append(f"Unsupported placeholders in args_template: {unsupported}")

    return errors


def load_config(config_path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    if not config_path.exists():
        return None, ["Config file not found."]
    if config_path.stat().st_size > MAX_CONFIG_SIZE:
        return None, ["Config file exceeds 64KB limit."]
    try:
        raw = config_path.read_text(encoding="utf-8")
        config = json.loads(raw)
    except (json.JSONDecodeError, OSError) as exc:
        return None, [f"Failed to parse config: {exc}"]
    if not isinstance(config, dict):
        return None, ["Config must be a JSON object."]
    errors = validate_config(config)
    if errors:
        return None, errors
    return config, []


def run_install(config: dict[str, Any], cwd: Path) -> bool:
    install_cmd = str(config.get("install_command", "")).strip()
    if not install_cmd:
        return True
    marker = install_marker_path(config)
    if marker.exists():
        logger.info("Install already completed (marker exists), skipping.")
        return True
    logger.info("Running install command: %s", install_cmd)
    try:
        proc = subprocess.run(
            shlex.split(install_cmd),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=300,
        )
        if proc.returncode != 0:
            logger.error("Install failed (exit %d): %s", proc.returncode, proc.stderr[:500])
            return False
        marker.touch()
        logger.info("Install succeeded.")
        return True
    except subprocess.TimeoutExpired:
        logger.error("Install timed out after 300s.")
        return False
    except OSError as exc:
        logger.error("Install error: %s", exc)
        return False


def build_command(config: dict[str, Any], run_vars: dict[str, str]) -> list[str]:
    """Build agent command. Delegates to shared agent_command module."""
    return build_agent_command(config, run_vars)


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f, indent=2, ensure_ascii=True)
            f.write("\n")
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> int:
    args = parse_args()
    results_root = Path(args.results_root).expanduser().resolve()
    run_root = results_root / str(args.run_id).strip()
    run_root.mkdir(parents=True, exist_ok=True)

    # Capture environment snapshot for reproducibility
    capture_snapshot(run_root)
    check_drift(run_root, results_root)

    config_path = TARGET_DIR / CONFIG_FILENAME
    config, errors = load_config(config_path)
    if config is None:
        logger.error("Config validation failed: %s", errors)
        _write_json_atomic(run_root / "rebench_v2_autonomous_summary.json", {
            "status": "failed",
            "run_id": args.run_id,
            "model": args.model,
            "agent_type": "custom",
            "agent_name": "Unknown",
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            "agent_metrics": {"error": "; ".join(errors), "exit_code": 1},
        })
        return 1

    agent_name = str(config.get("name", "Custom Agent"))
    model = args.model or str(config.get("model", ""))

    if not run_install(config, TARGET_DIR):
        _write_json_atomic(run_root / "rebench_v2_autonomous_summary.json", {
            "status": "failed",
            "run_id": args.run_id,
            "model": model,
            "agent_type": "custom",
            "agent_name": agent_name,
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            "agent_metrics": {"error": "install_command failed", "exit_code": 1},
        })
        return 1

    output_jsonl = str(run_root / "agent_output.jsonl")
    run_vars = {
        "model": model,
        "workers": str(args.workers),
        "output_jsonl": output_jsonl,
        "run_id": args.run_id,
        "results_root": str(results_root),
    }

    cmd = build_command(config, run_vars)
    logger.info(
        "Agent starting: %s", " ".join(cmd),
        extra={"run_id": args.run_id, "model": model, "workers": args.workers},
    )

    stdout_log = run_root / "agent_stdout.log"
    stderr_log = run_root / "agent_stderr.log"
    timeout = 7200

    # Write structured log to run directory BEFORE Popen (fixes CI#2-12)
    run_log_path = run_root / "rebench_server.log"
    try:
        file_handler = logging.FileHandler(str(run_log_path))
        file_handler.setFormatter(_JsonLogFormatter())
        logger.addHandler(file_handler)
    except OSError:
        pass

    start_time = time.monotonic()
    heartbeat = HeartbeatWriter(run_root)
    exit_code = -1
    try:
        with open(stdout_log, "w") as out_f, open(stderr_log, "w") as err_f:
            proc = subprocess.Popen(
                cmd,
                cwd=str(TARGET_DIR),
                stdout=out_f,
                stderr=err_f,
                start_new_session=True,
            )

            def _signal_handler(signum: int, frame: object) -> None:
                heartbeat.finalize(exit_code=-2)
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
                _write_json_atomic(run_root / "rebench_v2_autonomous_summary.json", {
                    "status": "cancelled",
                    "run_id": args.run_id,
                    "model": model,
                    "agent_type": "custom",
                    "agent_name": agent_name,
                    "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "agent_metrics": {"exit_code": -2, "signal": signum},
                })
                sys.exit(128 + signum)

            signal.signal(signal.SIGTERM, _signal_handler)
            signal.signal(signal.SIGINT, _signal_handler)

            deadline = time.monotonic() + timeout
            while True:
                try:
                    exit_code = proc.wait(timeout=heartbeat.interval)
                    break
                except subprocess.TimeoutExpired:
                    pass

                if time.monotonic() > deadline:
                    logger.error("Agent timed out after %ds.", timeout)
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except OSError:
                        proc.kill()
                    proc.wait(timeout=5)
                    exit_code = -1
                    break

                heartbeat.tick(phase="agent_execution", pid=proc.pid, stderr_path=stderr_log)

        heartbeat.finalize(exit_code)
    except OSError as exc:
        exit_code = -2
        logger.error("Agent launch error: %s", exc)
        heartbeat.finalize(exit_code)

    elapsed = round(time.monotonic() - start_time, 2)
    status = "completed" if exit_code == 0 else "failed"

    summary = {
        "status": status,
        "run_id": args.run_id,
        "model": model,
        "agent_type": "custom",
        "agent_name": agent_name,
        "resolved_rebench_dataset": "custom",
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "results_root": str(results_root),
        "run_root": str(run_root),
        "agent_metrics": {
            "agent_name": agent_name,
            "elapsed_seconds": elapsed,
            "exit_code": exit_code,
            "entry_point": config.get("entry_point", ""),
        },
        "instances": {},
        "usage": {},
        "improvement_backlog": {},
        "focus_task_ids": [],
    }

    _write_json_atomic(run_root / "rebench_v2_autonomous_summary.json", summary)

    logger.info(
        "Agent run complete: status=%s elapsed=%.1fs exit_code=%d", status, elapsed, exit_code,
        extra={"run_id": args.run_id, "exit_code": exit_code, "elapsed_seconds": elapsed},
    )
    print(json.dumps(summary, indent=2, ensure_ascii=True))
    return 0 if exit_code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
