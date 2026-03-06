#!/usr/bin/env python3
"""Minimal example agent for Rebench Studio.

This agent demonstrates the simplest possible custom agent integration.
It echoes its configuration, lists the working directory, and writes
a basic results file.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Mini example agent")
    parser.add_argument("--model", default="echo-model")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output-jsonl", required=True)
    parser.add_argument("--run-id", default="example-run")
    parser.add_argument("--results-root", default="results")
    args = parser.parse_args()

    print(f"[mini-agent] Starting run: {args.run_id}")
    print(f"[mini-agent] Model: {args.model}, Workers: {args.workers}")
    print(f"[mini-agent] Working directory: {os.getcwd()}")
    print(f"[mini-agent] Files here: {sorted(os.listdir('.'))}")

    time.sleep(2)

    output_path = Path(args.output_jsonl)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        f.write(json.dumps({
            "task": "example-task-1",
            "resolved": True,
            "model": args.model,
        }) + "\n")
    print(f"[mini-agent] Wrote results to {output_path}")

    print("[mini-agent] Done!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
