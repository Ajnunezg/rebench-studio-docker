"""Dispatch council prompts to dmux/tmux top pane and harvest results."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import time
from pathlib import Path
from typing import Any


def _run_tmux(args: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["tmux", *args],
        text=True,
        input=input_text,
        capture_output=True,
        check=False,
    )


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def _list_panes() -> list[dict[str, str]]:
    proc = _run_tmux(
        [
            "list-panes",
            "-a",
            "-F",
            "#{session_name}\t#{window_name}\t#{pane_id}\t#{pane_title}",
        ]
    )
    if proc.returncode != 0:
        return []
    panes: list[dict[str, str]] = []
    for raw in (proc.stdout or "").splitlines():
        parts = raw.split("\t")
        if len(parts) != 4:
            continue
        panes.append(
            {
                "session_name": parts[0].strip(),
                "window_name": parts[1].strip(),
                "pane_id": parts[2].strip(),
                "pane_title": parts[3].strip(),
            }
        )
    return panes


def _title_match(candidate: str, expected: str) -> bool:
    if not expected.strip():
        return bool(candidate.strip())
    return expected.strip().lower() in candidate.strip().lower()


def discover_top_pane(
    *,
    panes: list[dict[str, str]],
    dmux_top_pane_id: str,
    dmux_max_session: str,
    dmux_top_pane_title: str,
    prefer_dmux_max: bool,
) -> dict[str, Any]:
    top_id = dmux_top_pane_id.strip()
    explicit_session = dmux_max_session.strip()
    title = dmux_top_pane_title.strip() or "Codex (Top)"

    if top_id:
        for pane in panes:
            if pane.get("pane_id", "").strip() == top_id:
                return {"found": True, "strategy": "explicit_pane_id", "pane": pane}
        return {"found": False, "strategy": "explicit_pane_id", "reason": "pane_id_not_found"}

    if explicit_session:
        for pane in panes:
            if pane.get("session_name") == explicit_session and _title_match(pane.get("pane_title", ""), title):
                return {"found": True, "strategy": "session_plus_title", "pane": pane}

    if prefer_dmux_max:
        for pane in panes:
            session_name = pane.get("session_name", "")
            if session_name.startswith("dmux-max") and _title_match(pane.get("pane_title", ""), title):
                return {"found": True, "strategy": "dmux_max_session_title", "pane": pane}

    for pane in panes:
        if _title_match(pane.get("pane_title", ""), title):
            return {"found": True, "strategy": "title_only_fallback", "pane": pane}
    return {"found": False, "strategy": "title_only_fallback", "reason": "matching_title_not_found"}


def dispatch_council_prompt(
    *,
    prompt_path: Path,
    report_path: Path,
    dmux_top_pane_id: str,
    dmux_max_session: str,
    dmux_top_pane_title: str,
    prefer_dmux_max: bool,
) -> dict[str, Any]:
    """Dispatch council prompt to target tmux pane and write report."""
    payload = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else ""
    report: dict[str, Any] = {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prompt_path": prompt_path.as_posix(),
        "status": "pending",
        "target": {},
        "errors": [],
    }

    version = _run_tmux(["-V"])
    if version.returncode != 0:
        report["status"] = "tmux_unavailable"
        report["errors"].append((version.stderr or version.stdout or "tmux not installed").strip())
        _write_json(report_path, report)
        return report

    panes = _list_panes()
    discovery = discover_top_pane(
        panes=panes,
        dmux_top_pane_id=dmux_top_pane_id,
        dmux_max_session=dmux_max_session,
        dmux_top_pane_title=dmux_top_pane_title,
        prefer_dmux_max=prefer_dmux_max,
    )
    report["target"] = discovery
    if not discovery.get("found"):
        report["status"] = "pane_not_found"
        _write_json(report_path, report)
        return report

    pane = discovery["pane"]
    pane_id = str(pane.get("pane_id", "")).strip()
    load = _run_tmux(["load-buffer", "-b", "itx-council", "-"], input_text=payload)
    if load.returncode != 0:
        report["status"] = "dispatch_failed"
        report["errors"].append((load.stderr or load.stdout or "load-buffer failed").strip())
        _write_json(report_path, report)
        return report

    paste = _run_tmux(["paste-buffer", "-d", "-b", "itx-council", "-t", pane_id])
    if paste.returncode != 0:
        report["status"] = "dispatch_failed"
        report["errors"].append((paste.stderr or paste.stdout or "paste-buffer failed").strip())
        _write_json(report_path, report)
        return report

    send = _run_tmux(["send-keys", "-t", pane_id, "Enter"])
    if send.returncode != 0:
        report["status"] = "dispatch_failed"
        report["errors"].append((send.stderr or send.stdout or "send-keys failed").strip())
        _write_json(report_path, report)
        return report

    report["status"] = "dispatched"
    report["target"]["pane_id"] = pane_id
    _write_json(report_path, report)
    return report


def _capture_pane_excerpt(pane_id: str) -> str:
    proc = _run_tmux(["capture-pane", "-p", "-t", pane_id, "-S", "-200"])
    if proc.returncode != 0:
        return ""
    return (proc.stdout or "")[-8000:]


def harvest_council_output(
    *,
    output_path: Path,
    excerpt_path: Path,
    pane_id: str,
    timeout_seconds: int,
    marker: str = "DMUX_COUNCIL_DONE",
) -> dict[str, Any]:
    """Wait for council completion marker or output path."""
    start = time.monotonic()
    pane_id_text = pane_id.strip()
    last_excerpt = ""
    poll_interval = 3.0  # Start at 3s
    poll_max = 30.0      # Cap at 30s
    poll_backoff = 1.5   # Multiplier after 60s elapsed
    while (time.monotonic() - start) < max(1, timeout_seconds):
        if output_path.exists() and output_path.stat().st_size > 0:
            result = {
                "status": "output_present",
                "output_path": output_path.as_posix(),
                "elapsed_seconds": int(time.monotonic() - start),
            }
            if last_excerpt:
                excerpt_path.write_text(last_excerpt, encoding="utf-8")
                result["excerpt_path"] = excerpt_path.as_posix()
            return result
        if pane_id_text:
            last_excerpt = _capture_pane_excerpt(pane_id_text)
            if marker in last_excerpt:
                if last_excerpt:
                    excerpt_path.write_text(last_excerpt, encoding="utf-8")
                return {
                    "status": "marker_seen",
                    "output_path": output_path.as_posix(),
                    "excerpt_path": excerpt_path.as_posix(),
                    "elapsed_seconds": int(time.monotonic() - start),
                }
        time.sleep(poll_interval)
        elapsed = time.monotonic() - start
        if elapsed > 60.0:
            poll_interval = min(poll_interval * poll_backoff, poll_max)
    if last_excerpt:
        excerpt_path.write_text(last_excerpt, encoding="utf-8")
    return {
        "status": "timeout",
        "output_path": output_path.as_posix(),
        "excerpt_path": excerpt_path.as_posix() if last_excerpt else "",
        "elapsed_seconds": int(time.monotonic() - start),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)

    dispatch_parser = subparsers.add_parser("dispatch", help="Dispatch council prompt into tmux pane.")
    dispatch_parser.add_argument("--prompt-path", required=True)
    dispatch_parser.add_argument("--report-path", required=True)
    dispatch_parser.add_argument("--dmux-top-pane-id", default="")
    dispatch_parser.add_argument("--dmux-max-session", default="")
    dispatch_parser.add_argument("--dmux-top-pane-title", default="Codex (Top)")
    dispatch_parser.add_argument("--prefer-dmux-max", action="store_true")

    harvest_parser = subparsers.add_parser("harvest", help="Harvest council completion output.")
    harvest_parser.add_argument("--output-path", required=True)
    harvest_parser.add_argument("--excerpt-path", required=True)
    harvest_parser.add_argument("--pane-id", default="")
    harvest_parser.add_argument("--timeout-seconds", type=int, default=1800)
    harvest_parser.add_argument("--report-path", default="")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.mode == "dispatch":
        report = dispatch_council_prompt(
            prompt_path=Path(args.prompt_path).resolve(),
            report_path=Path(args.report_path).resolve(),
            dmux_top_pane_id=str(args.dmux_top_pane_id),
            dmux_max_session=str(args.dmux_max_session),
            dmux_top_pane_title=str(args.dmux_top_pane_title),
            prefer_dmux_max=bool(args.prefer_dmux_max),
        )
        print(json.dumps(report, indent=2, ensure_ascii=True))
        return 0 if report.get("status") == "dispatched" else 1

    harvest = harvest_council_output(
        output_path=Path(args.output_path).resolve(),
        excerpt_path=Path(args.excerpt_path).resolve(),
        pane_id=str(args.pane_id),
        timeout_seconds=max(1, int(args.timeout_seconds)),
    )
    if str(args.report_path).strip():
        _write_json(Path(args.report_path).resolve(), harvest)
    print(json.dumps(harvest, indent=2, ensure_ascii=True))
    return 0 if harvest.get("status") in {"output_present", "marker_seen"} else 1


if __name__ == "__main__":
    raise SystemExit(main())

