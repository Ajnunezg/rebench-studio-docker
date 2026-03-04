"""One-command SWE-rebench-V2 orchestration for agent-improvement loops."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

repo_root = Path(__file__).resolve().parents[2]

try:
    from env_policy import build_bench_env
    from dmux_top_dispatch import dispatch_council_prompt, harvest_council_output
    from rebench_council import build_council_artifacts, build_implementation_prompt
except ModuleNotFoundError:  # pragma: no cover - module-style execution fallback
    sys.path.insert(0, repo_root.as_posix())
    from env_policy import build_bench_env
    from dmux_top_dispatch import dispatch_council_prompt, harvest_council_output
    from rebench_council import build_council_artifacts, build_implementation_prompt

AUTO_DATASET_VALUES = {"", "auto", "detect", "autodetect"}
REBENCH_ALIASES = (
    "swe-rebench-v2",
    "swe_rebench_v2",
    "swe-rebench",
    "swe_rebench",
    "rebench",
)


def parse_args() -> argparse.Namespace:
    """CLI argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="Model id passed through to swe_harness.")
    parser.add_argument("--source-dir", default=".", help="Repository root containing scripts/bench/swe_harness.py.")
    parser.add_argument("--results-root", default="results/bench/swe", help="SWE harness results root.")
    parser.add_argument(
        "--run-id",
        default=f"rebench-v2-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        help="Stable run identifier under results root.",
    )
    parser.add_argument("--workers", type=int, default=6, help="Per-suite worker count.")
    parser.add_argument("--parallel-suites", type=int, default=1, help="Harness parallel suite count.")
    parser.add_argument(
        "--task-limit",
        type=int,
        default=24,
        help="Optional Harbor task cap for faster local loops (0 = full suite).",
    )
    parser.add_argument(
        "--oracle-retry-budget",
        type=int,
        default=1,
        help="Retry rounds for oracle-only failures (0 disables retries).",
    )
    parser.add_argument(
        "--oracle-retry-candidates",
        type=int,
        default=2,
        help="Retry strategy count per round (clamped by swe_harness).",
    )
    parser.add_argument(
        "--harbor-provider",
        default="open-router",
        help="Harbor provider override (open-router|open-ai|fireworks|auto).",
    )
    parser.add_argument(
        "--rebench-dataset",
        default=os.environ.get("ITX_HARBOR_DATASET_REBENCH", "auto"),
        help="Rebench dataset id. `auto` resolves from `harbor datasets list`.",
    )
    parser.add_argument(
        "--harbor-datasets-list-command",
        default="harbor datasets list",
        help="Command used to list Harbor datasets for rebench auto-detection.",
    )
    parser.add_argument("--harbor-setup-timeout-sec", type=int, default=1800)
    parser.add_argument("--harbor-run-timeout-sec", type=int, default=900)
    parser.add_argument("--harbor-sync-timeout-sec", type=int, default=600)
    parser.add_argument("--harbor-build-timeout-sec", type=int, default=1200)
    parser.add_argument("--harbor-openrouter-timeout-sec", type=int, default=120)
    parser.add_argument(
        "--harbor-prebuild-itx-cli",
        default="true",
        help="Whether to prebuild local itx-cli if missing (true/false).",
    )
    parser.add_argument(
        "--harbor-preflight-enabled",
        default="true",
        help="Whether Harbor preflight checks run before model calls (true/false).",
    )
    parser.add_argument(
        "--harbor-bench-search-profile",
        default=os.environ.get("ITX_BENCH_SEARCH_PROFILE", "off"),
        help="Bench search profile (off|semantic|web_advanced|both).",
    )
    parser.add_argument("--focus-task-limit", type=int, default=25, help="How many failed task ids to emit.")
    parser.add_argument(
        "--dmux-council-mode",
        choices=["auto", "manual", "analysis"],
        default="auto",
        help="Council handoff mode: auto dispatches to dmux top pane when available.",
    )
    parser.add_argument(
        "--dmux-max-top",
        action="store_true",
        help="Prefer dmux-max session title matching when discovering top pane.",
    )
    parser.add_argument("--dmux-max-session", default="", help="Optional explicit dmux/tmux session name.")
    parser.add_argument(
        "--dmux-top-pane-title",
        default="Codex (Top)",
        help="Top-pane title match used during tmux discovery.",
    )
    parser.add_argument(
        "--dmux-implementation-pane-title",
        default="Codex",
        help="Implementation pane title match used during tmux discovery.",
    )
    parser.add_argument("--dmux-top-pane-id", default="", help="Optional explicit pane id (for example %%7).")
    parser.add_argument(
        "--council-top-limit",
        type=int,
        default=20,
        help="Max ranked packets included in council focus prompt.",
    )
    parser.add_argument(
        "--council-bucket-min",
        type=int,
        default=2,
        help="Minimum failed rows per root-cause bucket for direct inclusion.",
    )
    parser.add_argument(
        "--council-timeout-seconds",
        type=int,
        default=1800,
        help="Timeout for optional top-pane completion wait during auto mode.",
    )
    parser.add_argument("--preflight-only", action="store_true", help="Stop after preflight checks.")
    return parser.parse_args()


def run_command(cmd: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run command and capture output."""
    return subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _check_row(
    *,
    check_name: str,
    status: str,
    reason: str,
    evidence_text: str,
    blocking: bool,
) -> dict[str, Any]:
    return {
        "check_name": check_name,
        "status": status,
        "reason": reason,
        "evidence": evidence_text,
        "blocking": blocking,
    }


def _parse_harbor_dataset_rows(output: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("│") and line.endswith("│"):
            cells = [cell.strip() for cell in line.strip("│").split("│")]
        elif line.startswith("|") and line.endswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
        else:
            continue
        if len(cells) < 2:
            continue
        name = cells[0]
        version = cells[1]
        if not name or not version or name.lower() == "name":
            continue
        rows.append((name, version))
    return rows


def detect_rebench_dataset(list_output: str) -> str:
    """Select a rebench-like dataset id from Harbor dataset list output."""
    rows = _parse_harbor_dataset_rows(list_output)
    normalized_rows = [(name, version, name.lower().replace("_", "-")) for name, version in rows]
    for alias in REBENCH_ALIASES:
        alias_normalized = alias.lower().replace("_", "-")
        for name, version, normalized_name in normalized_rows:
            if normalized_name == alias_normalized:
                return f"{name}@{version}"
            if normalized_name.startswith(f"{alias_normalized}@"):
                return f"{name}@{version}"
    return ""


def dataset_present(list_output: str, requested_dataset: str) -> bool:
    """Check whether an explicit requested dataset appears in Harbor listing output."""
    requested = requested_dataset.strip()
    if not requested:
        return False
    requested_name, _, requested_version = requested.partition("@")
    requested_name_norm = requested_name.strip().lower().replace("_", "-")
    requested_version = requested_version.strip()
    for name, version in _parse_harbor_dataset_rows(list_output):
        if name.strip().lower().replace("_", "-") != requested_name_norm:
            continue
        if not requested_version:
            return True
        if version.strip() == requested_version:
            return True
    return False


def run_preflight(
    *,
    source_dir: Path,
    env: dict[str, str],
    harbor_provider: str,
    harbor_datasets_list_command: str,
    requested_rebench_dataset: str,
) -> dict[str, Any]:
    """Run minimal dependencies checks required for autonomous rebench runs."""
    checks: list[dict[str, Any]] = []

    docker_info = run_command(["docker", "info"], cwd=source_dir, env=env)
    checks.append(
        _check_row(
            check_name="docker_daemon_reachable",
            status="pass" if docker_info.returncode == 0 else "fail",
            reason=(
                "Docker daemon reachable"
                if docker_info.returncode == 0
                else "missing dependency: Docker daemon is not reachable"
            ),
            evidence_text=((docker_info.stdout or "") + "\n" + (docker_info.stderr or ""))[:800].strip(),
            blocking=True,
        )
    )

    harbor_help = run_command(["harbor", "--help"], cwd=source_dir, env=env)
    harbor_help_text = ((harbor_help.stdout or "") + "\n" + (harbor_help.stderr or "")).lower()
    harbor_help_ok = harbor_help.returncode == 0 and "run" in harbor_help_text and "datasets" in harbor_help_text
    checks.append(
        _check_row(
            check_name="harbor_cli_reachable",
            status="pass" if harbor_help_ok else "fail",
            reason="harbor CLI reachable" if harbor_help_ok else "missing dependency: harbor CLI unavailable/incompatible",
            evidence_text=((harbor_help.stdout or "") + "\n" + (harbor_help.stderr or ""))[:800].strip(),
            blocking=True,
        )
    )

    harbor_run_help = run_command(["harbor", "run", "--help"], cwd=source_dir, env=env)
    harbor_run_text = (harbor_run_help.stdout or "") + "\n" + (harbor_run_help.stderr or "")
    harbor_run_ok = harbor_run_help.returncode == 0 and (
        "--config" in harbor_run_text or "-c" in harbor_run_text
    )
    checks.append(
        _check_row(
            check_name="harbor_run_flag_compatibility",
            status="pass" if harbor_run_ok else "fail",
            reason=(
                "harbor run supports required flags (--config/-c)"
                if harbor_run_ok
                else "missing dependency: harbor run flag compatibility mismatch (--config/-c)"
            ),
            evidence_text=harbor_run_text[:800].strip(),
            blocking=True,
        )
    )

    provider_lower = harbor_provider.strip().lower()
    if provider_lower in {"open-router", "auto"}:
        has_openrouter_key = bool(str(env.get("OPENROUTER_API_KEY", "")).strip())
        checks.append(
            _check_row(
                check_name="openrouter_api_key_present",
                status="pass" if has_openrouter_key else "fail",
                reason="OPENROUTER_API_KEY is set" if has_openrouter_key else "missing dependency: OPENROUTER_API_KEY",
                evidence_text=(
                    "OPENROUTER_API_KEY present" if has_openrouter_key else "OPENROUTER_API_KEY not found in environment"
                ),
                blocking=True,
            )
        )

    dataset_list = run_command(shlex.split(harbor_datasets_list_command), cwd=source_dir, env=env)
    dataset_listing = ((dataset_list.stdout or "") + "\n" + (dataset_list.stderr or "")).strip()
    requested_value = requested_rebench_dataset.strip()
    requested_auto = requested_value.lower() in AUTO_DATASET_VALUES
    resolved_dataset = ""
    if dataset_list.returncode == 0:
        if requested_auto:
            resolved_dataset = detect_rebench_dataset(dataset_listing)
        elif dataset_present(dataset_listing, requested_value):
            resolved_dataset = requested_value

    dataset_check_ok = bool(resolved_dataset)
    if not requested_auto and not requested_value:
        dataset_check_ok = False
    checks.append(
        _check_row(
            check_name="harbor_dataset_rebench_v2",
            status="pass" if dataset_check_ok else "fail",
            reason=(
                f"rebench dataset resolved: {resolved_dataset}"
                if dataset_check_ok
                else (
                    "missing dependency: unable to resolve rebench dataset from Harbor listing"
                    if requested_auto
                    else f"missing dependency: Harbor dataset `{requested_value}` not found"
                )
            ),
            evidence_text=dataset_listing[:1200],
            blocking=True,
        )
    )

    hard_failures = [item for item in checks if item["status"] == "fail" and bool(item["blocking"])]
    soft_failures = [item for item in checks if item["status"] == "warn"]
    return {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "requested_rebench_dataset": requested_rebench_dataset,
        "resolved_rebench_dataset": resolved_dataset,
        "checks": checks,
        "hard_failures": hard_failures,
        "soft_failures": soft_failures,
        "hard_fail_count": len(hard_failures),
        "soft_fail_count": len(soft_failures),
        "hard_gate_passed": len(hard_failures) == 0,
    }


def load_json(path: Path) -> dict[str, Any]:
    """Load JSON object from path, returning empty object on decode failure."""
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def load_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    """Load JSONL rows from path."""
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            rows.append(payload)
    return rows


def _solved_value(row: dict[str, Any]) -> bool | None:
    for key in ("resolved", "solved", "success"):
        if key in row:
            value = row.get(key)
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return bool(value)
            if isinstance(value, str):
                lowered = value.strip().lower()
                if lowered in {"true", "1", "yes", "ok", "pass", "passed", "success", "solved"}:
                    return True
                if lowered in {"false", "0", "no", "fail", "failed", "error", "unsolved"}:
                    return False
    return None


def build_improvement_backlog(rows: list[dict[str, Any]], *, focus_task_limit: int) -> dict[str, Any]:
    """Summarize unresolved records into actionable focus lists."""
    root_cause_counts: dict[str, int] = {}
    infra_failures = 0
    patch_quality_failures = 0
    focus_task_ids: list[str] = []
    focus_seen: set[str] = set()

    for row in rows:
        solved = _solved_value(row)
        if solved is True:
            continue
        category = str(row.get("root_cause_category", "unknown")).strip() or "unknown"
        root_cause_counts[category] = root_cause_counts.get(category, 0) + 1
        if bool(row.get("infra_failure")):
            infra_failures += 1
            continue
        patch_quality_failures += 1
        instance_id = str(row.get("instance_id", "")).strip()
        if instance_id and instance_id not in focus_seen and len(focus_task_ids) < max(0, int(focus_task_limit)):
            focus_seen.add(instance_id)
            focus_task_ids.append(instance_id)

    top_root_causes = sorted(
        root_cause_counts.items(),
        key=lambda item: (-item[1], item[0]),
    )
    return {
        "records_total": len(rows),
        "unresolved_total": sum(root_cause_counts.values()),
        "infra_failures": infra_failures,
        "patch_quality_failures": patch_quality_failures,
        "root_cause_counts": [{"root_cause_category": key, "count": count} for key, count in top_root_causes],
        "focus_task_ids": focus_task_ids,
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n")


def run_dmux_council_handoff(
    *,
    rows: list[dict[str, Any]],
    run_root: Path,
    run_id: str,
    model: str,
    mode: str,
    top_limit: int,
    bucket_min: int,
    dmux_max_top: bool,
    dmux_max_session: str,
    dmux_top_pane_title: str,
    dmux_implementation_pane_title: str,
    dmux_top_pane_id: str,
    council_timeout_seconds: int,
) -> dict[str, Any]:
    """Generate council artifacts and optionally dispatch to dmux top pane."""
    council_dir = run_root / "rebench" / "council"
    council_dir.mkdir(parents=True, exist_ok=True)
    final_plan_path = council_dir / "council_plan.json"
    excerpt_path = council_dir / "council_top_capture_excerpt.txt"
    dispatch_report_path = council_dir / "dmux_dispatch_report.json"
    dispatch_report_legacy_path = council_dir / "council_dispatch_report.json"

    artifacts = build_council_artifacts(
        rows=rows,
        council_dir=council_dir,
        run_id=run_id,
        model=model,
        top_limit=max(1, int(top_limit)),
        bucket_min=max(1, int(bucket_min)),
        output_plan_path=final_plan_path,
    )
    output_paths = dict(artifacts.get("output_paths", {}))
    output_paths["dmux_dispatch_report"] = dispatch_report_path.as_posix()
    output_paths["council_dispatch_report"] = dispatch_report_legacy_path.as_posix()
    output_paths["council_top_capture_excerpt"] = excerpt_path.as_posix()

    status = "analysis_only"
    dispatch_status = "not_requested"
    implementation_dispatch_status = "not_requested"
    top_pane_target: dict[str, Any] = {}
    implementation_pane_target: dict[str, Any] = {}
    council_wait_status = "not_requested"

    if mode == "analysis":
        placeholder_report = {
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "status": "analysis_only",
            "reason": "council mode set to analysis",
        }
        _write_json(dispatch_report_path, placeholder_report)
        _write_json(dispatch_report_legacy_path, placeholder_report)
        return {
            "status": status,
            "mode": mode,
            "packets": int(artifacts.get("packets_total", 0)),
            "focus_groups": int(artifacts.get("focus_groups_total", 0)),
            "selected_packets": int(artifacts.get("selected_packet_total", 0)),
            "output_paths": output_paths,
            "top_pane_target": top_pane_target,
            "implementation_pane_target": implementation_pane_target,
            "dispatch_status": dispatch_status,
            "implementation_dispatch_status": implementation_dispatch_status,
            "final_plan_path": final_plan_path.as_posix(),
            "council_wait_status": council_wait_status,
        }

    if mode == "manual":
        status = "manual_ready"
        dispatch_status = "manual_ready"
        placeholder_report = {
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "status": "manual_ready",
            "reason": "council artifacts generated; dispatch skipped",
        }
        _write_json(dispatch_report_path, placeholder_report)
        _write_json(dispatch_report_legacy_path, placeholder_report)
        return {
            "status": status,
            "mode": mode,
            "packets": int(artifacts.get("packets_total", 0)),
            "focus_groups": int(artifacts.get("focus_groups_total", 0)),
            "selected_packets": int(artifacts.get("selected_packet_total", 0)),
            "output_paths": output_paths,
            "top_pane_target": top_pane_target,
            "implementation_pane_target": implementation_pane_target,
            "dispatch_status": dispatch_status,
            "implementation_dispatch_status": implementation_dispatch_status,
            "final_plan_path": final_plan_path.as_posix(),
            "council_wait_status": council_wait_status,
        }

    prefer_dmux_max = bool(dmux_max_top) or mode == "auto"
    dispatch_report = dispatch_council_prompt(
        prompt_path=Path(output_paths["council_prompt"]),
        report_path=dispatch_report_path,
        dmux_top_pane_id=dmux_top_pane_id,
        dmux_max_session=dmux_max_session,
        dmux_top_pane_title=dmux_top_pane_title,
        prefer_dmux_max=prefer_dmux_max,
    )
    _write_json(dispatch_report_legacy_path, dispatch_report)
    dispatch_status = str(dispatch_report.get("status", "unknown")).strip() or "unknown"
    top_pane_target = dispatch_report.get("target", {}) if isinstance(dispatch_report.get("target"), dict) else {}

    if dispatch_status == "dispatched":
        status = "dispatched"
        pane_id = ""
        pane_payload = top_pane_target.get("pane")
        if isinstance(pane_payload, dict):
            pane_id = str(pane_payload.get("pane_id", "")).strip()
        pane_id = pane_id or str(top_pane_target.get("pane_id", "")).strip()
        harvest = harvest_council_output(
            output_path=final_plan_path,
            excerpt_path=excerpt_path,
            pane_id=pane_id,
            timeout_seconds=max(1, int(council_timeout_seconds)),
        )
        council_wait_status = str(harvest.get("status", "unknown")).strip() or "unknown"
        
        if council_wait_status in ("output_present", "marker_seen") and final_plan_path.exists():
            impl_prompt = build_implementation_prompt(final_plan_path)
            if impl_prompt:
                impl_prompt_path = Path(output_paths["council_implementation_prompt"])
                impl_prompt_path.write_text(impl_prompt, encoding="utf-8")
                
                impl_dispatch_report_path = council_dir / "dmux_implementation_dispatch_report.json"
                impl_dispatch_report = dispatch_council_prompt(
                    prompt_path=impl_prompt_path,
                    report_path=impl_dispatch_report_path,
                    dmux_top_pane_id="",
                    dmux_max_session=dmux_max_session,
                    dmux_top_pane_title=dmux_implementation_pane_title,
                    prefer_dmux_max=prefer_dmux_max,
                )
                implementation_dispatch_status = str(impl_dispatch_report.get("status", "unknown")).strip() or "unknown"
                implementation_pane_target = impl_dispatch_report.get("target", {}) if isinstance(impl_dispatch_report.get("target"), dict) else {}
                output_paths["dmux_implementation_dispatch_report"] = impl_dispatch_report_path.as_posix()
    else:
        status = "dispatched_fallback"
        council_wait_status = "not_dispatched"

    return {
        "status": status,
        "mode": mode,
        "packets": int(artifacts.get("packets_total", 0)),
        "focus_groups": int(artifacts.get("focus_groups_total", 0)),
        "selected_packets": int(artifacts.get("selected_packet_total", 0)),
        "output_paths": output_paths,
        "top_pane_target": top_pane_target,
        "implementation_pane_target": implementation_pane_target,
        "dispatch_status": dispatch_status,
        "implementation_dispatch_status": implementation_dispatch_status,
        "final_plan_path": final_plan_path.as_posix(),
        "council_wait_status": council_wait_status,
    }


def main() -> int:
    """CLI entrypoint."""
    args = parse_args()
    source_dir = Path(args.source_dir).expanduser().resolve()
    results_root = Path(args.results_root).expanduser().resolve()
    run_root = results_root / str(args.run_id).strip()
    run_root.mkdir(parents=True, exist_ok=True)
    env = build_bench_env(source_dir, include_local_bin=True)

    preflight = run_preflight(
        source_dir=source_dir,
        env=env,
        harbor_provider=str(args.harbor_provider),
        harbor_datasets_list_command=str(args.harbor_datasets_list_command),
        requested_rebench_dataset=str(args.rebench_dataset),
    )
    preflight_path = run_root / "rebench_v2_preflight.json"
    preflight_path.write_text(json.dumps(preflight, indent=2, ensure_ascii=True) + "\n")
    if args.preflight_only:
        print(json.dumps({"status": "preflight_only", "preflight_path": preflight_path.as_posix()}, indent=2))
        return 0
    if not bool(preflight.get("hard_gate_passed")):
        print(
            json.dumps(
                {
                    "status": "no_go_preflight",
                    "preflight_path": preflight_path.as_posix(),
                    "hard_fail_count": int(preflight.get("hard_fail_count", 0)),
                },
                indent=2,
            )
        )
        return 2

    resolved_rebench_dataset = str(preflight.get("resolved_rebench_dataset", "")).strip() or str(args.rebench_dataset).strip()
    command = [
        sys.executable,
        "-m",
        "swe_harness",
        "--suite",
        "rebench",
        "--runner",
        "harbor",
        "--model",
        str(args.model),
        "--workers",
        str(max(1, int(args.workers))),
        "--parallel-suites",
        str(max(1, int(args.parallel_suites))),
        "--results-root",
        results_root.as_posix(),
        "--run-id",
        str(args.run_id),
        "--harbor-provider",
        str(args.harbor_provider),
        "--harbor-rebench-dataset",
        resolved_rebench_dataset,
        "--harbor-datasets-list-command",
        str(args.harbor_datasets_list_command),
        "--harbor-task-limit",
        str(max(0, int(args.task_limit))),
        "--harbor-setup-timeout-sec",
        str(max(1, int(args.harbor_setup_timeout_sec))),
        "--harbor-run-timeout-sec",
        str(max(1, int(args.harbor_run_timeout_sec))),
        "--harbor-sync-timeout-sec",
        str(max(1, int(args.harbor_sync_timeout_sec))),
        "--harbor-build-timeout-sec",
        str(max(1, int(args.harbor_build_timeout_sec))),
        "--harbor-openrouter-timeout-sec",
        str(max(1, int(args.harbor_openrouter_timeout_sec))),
        "--harbor-prebuild-itx-cli",
        str(args.harbor_prebuild_itx_cli),
        "--harbor-preflight-enabled",
        str(args.harbor_preflight_enabled),
        "--harbor-bench-search-profile",
        str(args.harbor_bench_search_profile),
        "--oracle-retry-budget",
        str(max(0, int(args.oracle_retry_budget))),
        "--oracle-retry-candidates",
        str(max(1, int(args.oracle_retry_candidates))),
    ]

    orchestrator_result = run_command(command, cwd=source_dir, env=env)
    (run_root / "rebench_v2_autonomous.command.txt").write_text(
        " ".join(shlex.quote(token) for token in command) + "\n"
    )
    (run_root / "rebench_v2_autonomous.stdout.txt").write_text(orchestrator_result.stdout or "")
    (run_root / "rebench_v2_autonomous.stderr.txt").write_text(orchestrator_result.stderr or "")
    (run_root / "rebench_v2_autonomous.return_code.txt").write_text(f"{int(orchestrator_result.returncode)}\n")

    metrics_path = run_root / "rebench" / "metrics.json"
    summary_path = run_root / "summary.json"
    metrics_payload = load_json(metrics_path)
    summary_payload = load_json(summary_path)
    raw_results_path = run_root / "rebench" / "raw_results.merged.jsonl"
    if not raw_results_path.exists():
        raw_results_path = run_root / "rebench" / "raw_results.jsonl"
    raw_rows = load_jsonl_rows(raw_results_path)
    backlog = build_improvement_backlog(
        raw_rows,
        focus_task_limit=max(0, int(args.focus_task_limit)),
    )
    focus_tasks_path = run_root / "rebench" / "next_focus_task_names.txt"
    focus_tasks_path.parent.mkdir(parents=True, exist_ok=True)
    focus_tasks_path.write_text("\n".join(backlog["focus_task_ids"]).strip() + "\n" if backlog["focus_task_ids"] else "")
    dmux_council = run_dmux_council_handoff(
        rows=raw_rows,
        run_root=run_root,
        run_id=str(args.run_id),
        model=str(args.model),
        mode=str(args.dmux_council_mode),
        top_limit=max(1, int(args.council_top_limit)),
        bucket_min=max(1, int(args.council_bucket_min)),
        dmux_max_top=bool(args.dmux_max_top),
        dmux_max_session=str(args.dmux_max_session),
        dmux_top_pane_title=str(args.dmux_top_pane_title),
        dmux_implementation_pane_title=str(args.dmux_implementation_pane_title),
        dmux_top_pane_id=str(args.dmux_top_pane_id),
        council_timeout_seconds=max(1, int(args.council_timeout_seconds)),
    )

    output = {
        "status": "completed" if orchestrator_result.returncode == 0 else "failed_command",
        "run_id": str(args.run_id),
        "model": str(args.model),
        "resolved_rebench_dataset": resolved_rebench_dataset,
        "results_root": results_root.as_posix(),
        "run_root": run_root.as_posix(),
        "metrics_path": metrics_path.as_posix(),
        "summary_path": summary_path.as_posix(),
        "raw_results_path": raw_results_path.as_posix(),
        "focus_tasks_path": focus_tasks_path.as_posix(),
        "preflight_path": preflight_path.as_posix(),
        "orchestrator_return_code": int(orchestrator_result.returncode),
        "instances": metrics_payload.get("instances", {}),
        "usage": metrics_payload.get("usage", {}),
        "improvement_backlog": backlog,
        "focus_task_ids": backlog.get("focus_task_ids", []),
        "summary_status": summary_payload.get("status", ""),
        "dmux_council": dmux_council,
    }
    summary_out = run_root / "rebench_v2_autonomous_summary.json"
    summary_out.write_text(json.dumps(output, indent=2, ensure_ascii=True) + "\n")
    output["autonomous_summary_path"] = summary_out.as_posix()
    print(json.dumps(output, indent=2, ensure_ascii=True))
    return 0 if orchestrator_result.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
