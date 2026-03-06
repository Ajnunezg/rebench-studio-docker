#!/usr/bin/env python3
"""Rebench Studio CLI — Agent Development Kit.

A local CLI toolkit for validating, testing, and replaying agent runs
without Docker.

Usage:
    python scripts/rebench-cli.py agent validate [--config PATH]
    python scripts/rebench-cli.py agent test [--config PATH] [--timeout 300]
    python scripts/rebench-cli.py agent replay --run-dir PATH [--format table|json|markdown] [--compare-to PATH]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure src/backend is importable
_BACKEND_DIR = Path(__file__).resolve().parent.parent / "src" / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


def _cmd_validate(args: argparse.Namespace) -> int:
    from adk_validate import run
    return run(config_path=Path(args.config) if args.config else None)


def _cmd_test(args: argparse.Namespace) -> int:
    from adk_test import run
    return run(
        config_path=Path(args.config) if args.config else None,
        timeout=args.timeout,
    )


def _cmd_replay(args: argparse.Namespace) -> int:
    from adk_replay import run
    return run(
        run_dir=Path(args.run_dir),
        fmt=args.format,
        compare_to=Path(args.compare_to) if args.compare_to else None,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="rebench-cli",
        description="Rebench Studio CLI — Agent Development Kit",
    )
    subparsers = parser.add_subparsers(dest="group")

    # --- agent group ---
    agent_parser = subparsers.add_parser("agent", help="Agent development commands")
    agent_sub = agent_parser.add_subparsers(dest="command")

    # agent validate
    val_parser = agent_sub.add_parser("validate", help="Validate rebench-agent.json")
    val_parser.add_argument(
        "--config", default=None,
        help="Path to rebench-agent.json (default: ./rebench-agent.json)",
    )

    # agent test
    test_parser = agent_sub.add_parser("test", help="Test agent locally")
    test_parser.add_argument(
        "--config", default=None,
        help="Path to rebench-agent.json (default: ./rebench-agent.json)",
    )
    test_parser.add_argument(
        "--timeout", type=int, default=300,
        help="Agent execution timeout in seconds (default: 300)",
    )

    # agent replay
    replay_parser = agent_sub.add_parser("replay", help="Replay an existing run")
    replay_parser.add_argument(
        "--run-dir", required=True,
        help="Path to a completed run directory",
    )
    replay_parser.add_argument(
        "--format", choices=["table", "json", "markdown"], default="table",
        help="Output format (default: table)",
    )
    replay_parser.add_argument(
        "--compare-to", default=None,
        help="Path to a baseline run directory for comparison",
    )

    args = parser.parse_args()

    if args.group != "agent":
        parser.print_help()
        return 1

    if args.command == "validate":
        return _cmd_validate(args)
    elif args.command == "test":
        return _cmd_test(args)
    elif args.command == "replay":
        return _cmd_replay(args)
    else:
        agent_parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
