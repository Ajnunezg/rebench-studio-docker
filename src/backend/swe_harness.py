"""Run SWE benchmark suites with a standardized metrics schema.

This script provides a single harness layer for:
- SWE-bench Verified
- SWE-bench Pro (public)
- SWE-rebench

It supports two runner styles:
- `swebench` command template
- `swe-rex` command template with configurable worker parallelism

The harness is intentionally template-driven so teams can plug in their own
runner invocation while keeping output metrics consistent.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from env_policy import build_bench_env
except ModuleNotFoundError:  # pragma: no cover - module-style execution fallback
    from .env_policy import build_bench_env


@dataclass(frozen=True)
class SuiteSpec:
    """Logical benchmark suite descriptor."""

    key: str
    label: str
    split: str


SUITES: dict[str, SuiteSpec] = {
    "verified": SuiteSpec("verified", "SWE-bench Verified", "verified"),
    "pro_public": SuiteSpec("pro_public", "SWE-bench Pro (public)", "pro_public"),
    "rebench": SuiteSpec("rebench", "SWE-rebench", "rebench"),
}

DEFAULT_SWEBENCH_TEMPLATE = (
    "swebench evaluate --split {split} --model {model} --output {output_jsonl} --workers {workers}"
)
DEFAULT_SWEREX_TEMPLATE = (
    "swe-rex run --suite {suite} --split {split} --model {model} --output {output_jsonl} --workers {workers}"
)
DEFAULT_HARBOR_TEMPLATE = (
    "python3 -m swe_harbor_bridge "
    "--suite {suite} --split {split} --model {model} --output-jsonl {output_jsonl} "
    "--provider {harbor_provider} "
    "--verified-dataset {harbor_verified_dataset} "
    "--pro-public-dataset {harbor_pro_public_dataset} "
    "--rebench-dataset {harbor_rebench_dataset} "
    "--harbor-datasets-list-command '{harbor_datasets_list_command}' "
    "--workers {workers} --task-limit {task_limit} "
    "--setup-timeout-sec {harbor_setup_timeout_sec} "
    "--run-timeout-sec {harbor_run_timeout_sec} "
    "--sync-timeout-sec {harbor_sync_timeout_sec} "
    "--build-timeout-sec {harbor_build_timeout_sec} "
    "--openrouter-timeout-sec {harbor_openrouter_timeout_sec} "
    "--prebuild-itx-cli={harbor_prebuild_itx_cli} "
    "--preflight-enabled={harbor_preflight_enabled} "
    "--bench-search-profile {harbor_bench_search_profile}"
)
ORACLE_RETRY_STRATEGIES = ("minimal_patch", "relocalize_alt")
INFRA_ROOT_CAUSE_CATEGORIES = {
    "missing_docker_daemon",
    "docker_storage_exhausted",
    "missing_docker_binary",
    "network_unreachable",
    "provider_timeout",
    "provider_rate_limited",
    "provider_api_error",
    "upstream_overloaded",
    "docker_storage_failure",
    "docker_registry_tls_timeout",
    "docker_registry_unreachable",
    "verifier_tests_copy_failure",
    "verifier_network_bootstrap_failure",
}
FAILURE_STATUSES = {"failed_command", "runner_missing", "completed_no_records"}


def parse_args() -> argparse.Namespace:
    """CLI argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", default="all", choices=["all", *SUITES.keys()])
    parser.add_argument("--runner", default="swe-rex", choices=["swe-rex", "swebench", "harbor"])
    parser.add_argument("--model", required=True, help="Model identifier passed to runner")
    parser.add_argument("--workers", type=int, default=8, help="Per-suite runner worker count")
    parser.add_argument(
        "--parallel-suites",
        type=int,
        default=3,
        help="Number of suites to execute in parallel",
    )
    parser.add_argument(
        "--results-root",
        default="results/bench/swe",
        help="Root output directory for standardized metrics",
    )
    parser.add_argument(
        "--run-id",
        default=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S"),
        help="Run identifier under results root",
    )
    parser.add_argument(
        "--skip-exec",
        action="store_true",
        help="Skip command execution and only parse existing output files if present",
    )
    parser.add_argument(
        "--allow-missing-output",
        action="store_true",
        help="Do not fail when runner output files are absent",
    )
    parser.add_argument(
        "--allow-suite-failure-status",
        action="append",
        choices=sorted(FAILURE_STATUSES),
        default=[],
        help=(
            "Explicitly allow suite terminal statuses that normally fail harness exit "
            f"({', '.join(sorted(FAILURE_STATUSES))}). Repeat flag to allow multiple."
        ),
    )
    parser.add_argument(
        "--swebench-command-template",
        default=DEFAULT_SWEBENCH_TEMPLATE,
        help="Command template for swebench runner",
    )
    parser.add_argument(
        "--swe-rex-command-template",
        default=DEFAULT_SWEREX_TEMPLATE,
        help="Command template for swe-rex runner",
    )
    parser.add_argument(
        "--swe-rex-auth-token",
        default=os.environ.get(
            "ITX_SWEBENCH_SWEREX_AUTH_TOKEN",
            os.environ.get("SWEREX_AUTH_TOKEN", ""),
        ),
        help="Auth token passed to swe-rex (or fallback env ITX_SWEBENCH_SWEREX_AUTH_TOKEN/SWEREX_AUTH_TOKEN).",
    )
    parser.add_argument(
        "--harbor-command-template",
        default=DEFAULT_HARBOR_TEMPLATE,
        help="Command template for Harbor-backed runner bridge",
    )
    parser.add_argument(
        "--harbor-task-limit",
        type=int,
        default=0,
        help="Optional per-suite task cap for Harbor bridge runner (0 = full suite).",
    )
    parser.add_argument(
        "--harbor-setup-timeout-sec",
        type=int,
        default=1800,
        help="Harbor agent setup timeout passed to bridge/config.",
    )
    parser.add_argument(
        "--harbor-run-timeout-sec",
        type=int,
        default=900,
        help="Harbor agent run timeout passed to bridge/config.",
    )
    parser.add_argument(
        "--harbor-sync-timeout-sec",
        type=int,
        default=600,
        help="Harbor workspace sync timeout passed to bridge/config.",
    )
    parser.add_argument(
        "--harbor-build-timeout-sec",
        type=int,
        default=1200,
        help="Harbor prebuild timeout for local itx-cli binary.",
    )
    parser.add_argument(
        "--harbor-openrouter-timeout-sec",
        type=int,
        default=120,
        help="OpenRouter request/fallback timeout passed to Harbor agent.",
    )
    parser.add_argument(
        "--harbor-prebuild-itx-cli",
        default="true",
        help="Whether Harbor bridge should prebuild local itx-cli when missing (true/false).",
    )
    parser.add_argument(
        "--harbor-preflight-enabled",
        default="true",
        help="Whether Harbor bridge should run preflight checks before model calls.",
    )
    parser.add_argument(
        "--harbor-provider",
        default="open-router",
        help="Provider passed to Harbor bridge agent kwargs (open-router|open-ai|fireworks|auto).",
    )
    parser.add_argument(
        "--harbor-datasets-list-command",
        default="harbor datasets list",
        help="Command used by Harbor bridge to list datasets for auto-detection.",
    )
    parser.add_argument(
        "--harbor-verified-dataset",
        default=os.environ.get("ITX_HARBOR_DATASET_VERIFIED", "swebench-verified@1.0"),
        help="Harbor dataset id for verified suite.",
    )
    parser.add_argument(
        "--harbor-pro-public-dataset",
        default=os.environ.get("ITX_HARBOR_DATASET_PRO_PUBLIC", "swebenchpro@1.0"),
        help="Harbor dataset id for pro_public suite.",
    )
    parser.add_argument(
        "--harbor-rebench-dataset",
        default=os.environ.get("ITX_HARBOR_DATASET_REBENCH", "auto"),
        help="Harbor dataset id for rebench suite (`auto` attempts dataset auto-detection).",
    )
    parser.add_argument(
        "--harbor-task-name",
        action="append",
        default=[],
        help="Optional Harbor dataset task-name filter (repeatable).",
    )
    parser.add_argument(
        "--harbor-exclude-task-name",
        action="append",
        default=[],
        help="Optional Harbor dataset task-name exclusion filter (repeatable).",
    )
    parser.add_argument(
        "--harbor-bench-search-profile",
        default=os.environ.get("ITX_BENCH_SEARCH_PROFILE", "off"),
        help="Benchmark search profile passed through to itx exec (off|semantic|web_advanced|both).",
    )
    parser.add_argument(
        "--oracle-retry-budget",
        type=int,
        default=0,
        help="Optional retry rounds for oracle-only failures (0 disables retries).",
    )
    parser.add_argument(
        "--oracle-retry-candidates",
        type=int,
        default=2,
        help="Number of retry prompt strategies to evaluate per retry round (clamped to 1..2).",
    )
    parser.add_argument(
        "--auto-cleanup-before-limited-run",
        default=os.environ.get("ITX_SWE_AUTO_CLEANUP_BEFORE_LIMITED_RUN", "true"),
        help=(
            "When true, prune stale results/jobs/temp Harbor directories before starting "
            "a task-limited Harbor run."
        ),
    )
    parser.add_argument(
        "--cleanup-trigger-task-limit",
        type=int,
        default=int(os.environ.get("ITX_SWE_CLEANUP_TRIGGER_TASK_LIMIT", "24")),
        help="Task limit value that triggers pre-run cleanup (0 disables trigger check).",
    )
    parser.add_argument(
        "--cleanup-keep-results-runs",
        type=int,
        default=int(os.environ.get("ITX_SWE_CLEANUP_KEEP_RESULTS_RUNS", "8")),
        help="How many recent Harbor run folders under results root to retain.",
    )
    parser.add_argument(
        "--cleanup-keep-job-dirs",
        type=int,
        default=int(os.environ.get("ITX_SWE_CLEANUP_KEEP_JOB_DIRS", "8")),
        help="How many recent Harbor job folders under jobs root to retain.",
    )
    parser.add_argument(
        "--cleanup-jobs-root",
        default=os.environ.get("ITX_SWE_CLEANUP_JOBS_ROOT", "jobs"),
        help="Jobs root path used for stale Harbor job pruning.",
    )
    parser.add_argument(
        "--cleanup-temp-workspace",
        default=os.environ.get("ITX_SWE_CLEANUP_TEMP_WORKSPACE", "/tmp/itx-harbor-workspace-swe"),
        help="Harbor temp workspace directory to delete before each limited run.",
    )
    parser.add_argument(
        "--cleanup-temp-runtime-home-prefix",
        default=os.environ.get("ITX_SWE_CLEANUP_TEMP_RUNTIME_HOME_PREFIX", "/tmp/itx-harbor-home-swe"),
        help="Prefix for Harbor runtime-home directories to prune.",
    )
    return parser.parse_args()


def _prefixed_directories(root: Path, prefixes: tuple[str, ...]) -> list[Path]:
    if not root.exists():
        return []
    dirs: list[Path] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        if any(entry.name.startswith(prefix) for prefix in prefixes):
            dirs.append(entry)
    dirs.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return dirs


def prune_prefixed_directories(
    *,
    root: Path,
    prefixes: tuple[str, ...],
    keep_recent: int,
    preserve_names: set[str] | None = None,
) -> dict[str, Any]:
    """Delete stale prefixed directories while retaining newest N entries."""
    keep_recent = max(0, int(keep_recent))
    preserve = preserve_names or set()
    removed: list[str] = []
    kept: list[str] = []
    errors: list[str] = []
    for index, directory in enumerate(_prefixed_directories(root, prefixes)):
        if directory.name in preserve or index < keep_recent:
            kept.append(directory.as_posix())
            continue
        try:
            shutil.rmtree(directory)
            removed.append(directory.as_posix())
        except OSError as err:
            errors.append(f"{directory.as_posix()}: {err}")
    return {
        "root": root.as_posix(),
        "prefixes": list(prefixes),
        "keep_recent": keep_recent,
        "removed_count": len(removed),
        "kept_count": len(kept),
        "error_count": len(errors),
        "removed": removed,
        "errors": errors,
    }


def cleanup_limited_harbor_artifacts(args: argparse.Namespace, run_id: str) -> dict[str, Any]:
    """Prune stale Harbor artifacts before launching a new limited run."""
    enabled = _parse_bool(getattr(args, "auto_cleanup_before_limited_run", "true"))
    if enabled is None:
        enabled = True
    if not enabled:
        return {"status": "disabled"}
    if str(args.runner) != "harbor":
        return {"status": "skipped_non_harbor"}
    if bool(args.skip_exec):
        return {"status": "skipped_skip_exec"}

    trigger_limit = max(0, int(getattr(args, "cleanup_trigger_task_limit", 24)))
    current_limit = max(0, int(getattr(args, "harbor_task_limit", 0)))
    if trigger_limit > 0 and current_limit != trigger_limit:
        return {
            "status": "skipped_task_limit_mismatch",
            "trigger_task_limit": trigger_limit,
            "current_task_limit": current_limit,
        }

    results_root = Path(args.results_root).resolve()
    jobs_root = Path(getattr(args, "cleanup_jobs_root", "jobs")).expanduser().resolve()
    runtime_prefix_path = Path(
        str(getattr(args, "cleanup_temp_runtime_home_prefix", "/tmp/itx-harbor-home-swe"))
    )
    runtime_parent = runtime_prefix_path.parent
    runtime_prefix = f"{runtime_prefix_path.name}-"
    workspace_path = Path(
        str(getattr(args, "cleanup_temp_workspace", "/tmp/itx-harbor-workspace-swe"))
    )

    keep_results = max(0, int(getattr(args, "cleanup_keep_results_runs", 8)))
    keep_jobs = max(0, int(getattr(args, "cleanup_keep_job_dirs", 8)))
    results_cleanup = prune_prefixed_directories(
        root=results_root,
        prefixes=("swe-harbor-",),
        keep_recent=keep_results,
        preserve_names={run_id},
    )
    jobs_cleanup = prune_prefixed_directories(
        root=jobs_root,
        prefixes=("swe-harbor-",),
        keep_recent=keep_jobs,
    )
    runtime_cleanup = prune_prefixed_directories(
        root=runtime_parent,
        prefixes=(runtime_prefix,),
        keep_recent=max(1, keep_jobs),
    )

    workspace_removed = False
    workspace_error = ""
    if workspace_path.exists():
        try:
            shutil.rmtree(workspace_path)
            workspace_removed = True
        except OSError as err:
            workspace_error = str(err)

    status = "completed"
    if results_cleanup["error_count"] or jobs_cleanup["error_count"] or runtime_cleanup["error_count"]:
        status = "completed_with_errors"
    if workspace_error:
        status = "completed_with_errors"

    return {
        "status": status,
        "trigger_task_limit": trigger_limit,
        "current_task_limit": current_limit,
        "results_cleanup": results_cleanup,
        "jobs_cleanup": jobs_cleanup,
        "runtime_cleanup": runtime_cleanup,
        "workspace_cleanup": {
            "path": workspace_path.as_posix(),
            "removed": workspace_removed,
            "error": workspace_error,
        },
    }


def selected_suites(selector: str) -> list[SuiteSpec]:
    """Resolve suite selector to suite specs."""
    if selector == "all":
        return [SUITES["verified"], SUITES["pro_public"], SUITES["rebench"]]
    return [SUITES[selector]]


def render_command(template: str, **kwargs: str | int) -> list[str]:
    """Render a shell template with placeholders and split to argv."""
    rendered = template.format(**kwargs)
    return shlex.split(rendered)


def resolve_swe_rex_auth_token(explicit: str) -> str:
    """Resolve SWE-ReX auth token from CLI arg or environment fallback."""
    token = explicit.strip()
    if token:
        return token
    for env_name in ("ITX_SWEBENCH_SWEREX_AUTH_TOKEN", "SWEREX_AUTH_TOKEN"):
        candidate = os.environ.get(env_name, "").strip()
        if candidate:
            return candidate
    return ""


def redact_command_for_log(command: list[str]) -> list[str]:
    """Mask secrets in argv before writing command artifacts."""
    redacted: list[str] = []
    for idx, token in enumerate(command):
        if idx > 0 and command[idx - 1] == "--auth-token":
            redacted.append("<redacted>")
        else:
            redacted.append(token)
    return redacted


def _command_env(cwd: Path) -> dict[str, str]:
    """Build child process env bounded by shared benchmark env policy."""
    return build_bench_env(cwd, include_local_bin=True)


def _parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "ok", "pass", "passed", "success", "solved", "yes", "1"}:
            return True
        if lowered in {"false", "fail", "failed", "error", "unsolved", "no", "0"}:
            return False
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _nested_get(payload: dict[str, Any], path: str) -> Any:
    current: Any = payload
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _first_value(payload: dict[str, Any], candidates: list[str]) -> Any:
    for path in candidates:
        value = _nested_get(payload, path)
        if value is not None:
            return value
    return None


def record_solved(record: dict[str, Any]) -> bool | None:
    """Infer solved/pass state from known field aliases."""
    value = _first_value(
        record,
        [
            "resolved",
            "solved",
            "success",
            "passed",
            "is_success",
            "status.success",
            "result.solved",
            "result.passed",
        ],
    )
    parsed = _parse_bool(value)
    if parsed is not None:
        return parsed

    status = _first_value(record, ["status", "result.status"])  # string fallback
    if isinstance(status, str):
        parsed = _parse_bool(status)
        if parsed is not None:
            return parsed
    return None


def load_records(path: Path) -> list[dict[str, Any]]:
    """Load records from jsonl or json payload."""
    if not path.exists():
        return []

    if path.suffix == ".jsonl":
        rows: list[dict[str, Any]] = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                rows.append(payload)
        return rows

    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("records", "results", "instances", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def write_records_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write normalized rows to JSONL."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=True) + "\n")


def clamp_oracle_retry_candidates(value: int) -> int:
    """Clamp candidate count to deterministic bounds."""
    return max(1, min(2, int(value)))


def record_instance_id(record: dict[str, Any]) -> str:
    """Best-effort stable instance id extraction."""
    for key in ("instance_id", "task_name", "trial_name"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def is_infra_root_cause(category: str) -> bool:
    """Return true when category is infra/environment related."""
    return category.strip().lower() in INFRA_ROOT_CAUSE_CATEGORIES


def is_oracle_retry_eligible(record: dict[str, Any]) -> bool:
    """Eligibility filter for oracle-only retry pipeline."""
    solved = record_solved(record)
    if solved is True:
        return False
    category = str(record.get("root_cause_category", "")).strip().lower()
    if category != "oracle_failed_tests":
        return False
    patch_applied = _parse_bool(record.get("verifier_patch_applied"))
    if patch_applied is not True:
        return False
    return not is_infra_root_cause(category)


def rerank_key(record: dict[str, Any]) -> tuple[int, int, int, float]:
    """Deterministic candidate ranking key (lower tuple is better)."""
    solved = record_solved(record)
    if solved is None:
        solved = _parse_bool(record.get("verifier_resolved"))
    unresolved_rank = 0 if solved is True else 1

    pass_to_pass = _as_int(record.get("verifier_pass_to_pass_failures"))
    fail_to_pass = _as_int(record.get("verifier_fail_to_pass_failures"))
    elapsed = _as_float(record.get("elapsed_sec"))
    return (
        unresolved_rank,
        pass_to_pass if pass_to_pass is not None else 10**9,
        fail_to_pass if fail_to_pass is not None else 10**9,
        elapsed if elapsed is not None else 10**12,
    )


def merge_retry_candidates(
    *,
    baseline_records: list[dict[str, Any]],
    candidate_records_by_strategy: list[tuple[str, list[dict[str, Any]]]],
    retry_round: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge retry candidates with deterministic reranking."""
    merged_by_instance: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    passthrough_rows: list[dict[str, Any]] = []

    for row in baseline_records:
        instance_id = record_instance_id(row)
        if not instance_id:
            passthrough_rows.append(dict(row))
            continue
        if instance_id not in merged_by_instance:
            order.append(instance_id)
        baseline = dict(row)
        baseline["oracle_retry_source"] = "baseline"
        baseline["oracle_retry_strategy"] = "baseline"
        baseline["oracle_retry_round"] = 0
        merged_by_instance[instance_id] = baseline

    decision_rows: list[dict[str, Any]] = []
    for strategy, candidate_rows in candidate_records_by_strategy:
        for row in candidate_rows:
            instance_id = record_instance_id(row)
            if not instance_id:
                continue
            candidate = dict(row)
            candidate["oracle_retry_source"] = "retry"
            candidate["oracle_retry_strategy"] = strategy
            candidate["oracle_retry_round"] = retry_round
            current = merged_by_instance.get(instance_id)
            if current is None:
                merged_by_instance[instance_id] = candidate
                order.append(instance_id)
                decision_rows.append(
                    {
                        "instance_id": instance_id,
                        "winner_strategy": strategy,
                        "winner_round": retry_round,
                        "winner_reason": "new_instance",
                    }
                )
                continue
            if rerank_key(candidate) < rerank_key(current):
                merged_by_instance[instance_id] = candidate
                decision_rows.append(
                    {
                        "instance_id": instance_id,
                        "winner_strategy": strategy,
                        "winner_round": retry_round,
                        "winner_reason": "rerank_better",
                        "previous_strategy": str(current.get("oracle_retry_strategy", "baseline")),
                    }
                )

    merged_rows = [merged_by_instance[item] for item in order if item in merged_by_instance]
    merged_rows.extend(passthrough_rows)
    return merged_rows, decision_rows


def compute_standardized_metrics(
    *,
    suite: SuiteSpec,
    run_id: str,
    runner: str,
    model: str,
    records: list[dict[str, Any]],
    command: list[str],
    status: str,
    return_code: int | None,
    output_file: Path,
) -> dict[str, Any]:
    """Compute standardized pass/token/cost metrics across heterogeneous outputs."""
    solved_flags: list[bool] = []
    input_tokens: list[int] = []
    output_tokens: list[int] = []
    costs: list[float] = []
    reward_values: list[float] = []
    infra_excluded_flags: list[bool] = []

    for record in records:
        solved = record_solved(record)
        if solved is not None:
            solved_flags.append(solved)
        root_cause_category = str(record.get("root_cause_category", "")).strip()
        infra_excluded_flags.append(is_infra_root_cause(root_cause_category) and solved is not True)
        reward_raw = _as_float(record.get("reward"))
        if reward_raw is not None:
            reward_values.append(float(reward_raw))
        elif solved is not None:
            reward_values.append(1.0 if solved else 0.0)
        else:
            reward_values.append(0.0)

        in_tok = _as_int(
            _first_value(
                record,
                [
                    "usage.input_tokens",
                    "n_input_tokens",
                    "input_tokens",
                    "token_usage.prompt_tokens",
                    "tokens.input",
                ],
            )
        )
        if in_tok is not None:
            input_tokens.append(in_tok)

        out_tok = _as_int(
            _first_value(
                record,
                [
                    "usage.output_tokens",
                    "n_output_tokens",
                    "output_tokens",
                    "token_usage.completion_tokens",
                    "tokens.output",
                ],
            )
        )
        if out_tok is not None:
            output_tokens.append(out_tok)

        cost = _as_float(
            _first_value(
                record,
                [
                    "usage.total_cost_usd",
                    "total_cost_usd",
                    "cost_usd",
                    "pricing.total_cost_usd",
                    "cost",
                ],
            )
        )
        if cost is not None:
            costs.append(cost)

    n_records = len(records)
    solved_count = sum(1 for value in solved_flags if value)
    pass_at_1 = (solved_count / n_records) if n_records else 0.0
    infra_adjusted_records = [
        record for idx, record in enumerate(records) if idx < len(infra_excluded_flags) and not infra_excluded_flags[idx]
    ]
    infra_adjusted_solved_flags = [
        record_solved(record) is True for record in infra_adjusted_records
    ]
    infra_adjusted_rewards = [
        reward_values[idx]
        for idx in range(min(len(reward_values), len(infra_excluded_flags)))
        if not infra_excluded_flags[idx]
    ]
    pass_at_1_infra_adjusted = (
        sum(1 for solved in infra_adjusted_solved_flags if solved)
        / len(infra_adjusted_solved_flags)
        if infra_adjusted_solved_flags
        else 0.0
    )
    mean_reward_infra_adjusted = (
        sum(infra_adjusted_rewards) / len(infra_adjusted_rewards)
        if infra_adjusted_rewards
        else 0.0
    )
    n_trials_infra_excluded = sum(1 for value in infra_excluded_flags if value)

    total_in = sum(input_tokens)
    total_out = sum(output_tokens)
    total_cost = sum(costs)

    return {
        "run_id": run_id,
        "suite": suite.key,
        "suite_label": suite.label,
        "split": suite.split,
        "runner": runner,
        "model": model,
        "status": status,
        "return_code": return_code,
        "command": command,
        "output_file": output_file.as_posix(),
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mean_reward_infra_adjusted": mean_reward_infra_adjusted,
        "pass_at_k_infra_adjusted": pass_at_1_infra_adjusted,
        "n_trials_infra_excluded": n_trials_infra_excluded,
        "instances": {
            "total": n_records,
            "with_explicit_outcome": len(solved_flags),
            "solved": solved_count,
            "pass_at_1": pass_at_1,
            "pass_at_1_infra_adjusted": pass_at_1_infra_adjusted,
        },
        "usage": {
            "input_tokens": {
                "total": total_in,
                "avg_per_instance": (total_in / len(input_tokens)) if input_tokens else 0.0,
                "coverage_rate": (len(input_tokens) / n_records) if n_records else 0.0,
            },
            "output_tokens": {
                "total": total_out,
                "avg_per_instance": (total_out / len(output_tokens)) if output_tokens else 0.0,
                "coverage_rate": (len(output_tokens) / n_records) if n_records else 0.0,
            },
            "cost_usd": {
                "total": total_cost,
                "avg_per_instance": (total_cost / len(costs)) if costs else 0.0,
                "coverage_rate": (len(costs) / n_records) if n_records else 0.0,
            },
        },
    }


def _run_command(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
        env=_command_env(cwd),
    )


def run_suite(
    *,
    suite: SuiteSpec,
    args: argparse.Namespace,
    run_root: Path,
) -> dict[str, Any]:
    """Execute one suite and materialize standardized metrics."""
    suite_dir = run_root / suite.key
    suite_dir.mkdir(parents=True, exist_ok=True)

    output_jsonl = suite_dir / "raw_results.jsonl"
    if args.runner == "swe-rex":
        command_template = args.swe_rex_command_template
    elif args.runner == "swebench":
        command_template = args.swebench_command_template
    else:
        command_template = args.harbor_command_template
    prebuild_itx_cli = _parse_bool(args.harbor_prebuild_itx_cli)
    if prebuild_itx_cli is None:
        prebuild_itx_cli = True
    swe_rex_auth_token = resolve_swe_rex_auth_token(str(args.swe_rex_auth_token))
    oracle_retry_budget = max(0, int(args.oracle_retry_budget))
    oracle_retry_candidates = clamp_oracle_retry_candidates(args.oracle_retry_candidates)
    retry_strategies = list(ORACLE_RETRY_STRATEGIES[:oracle_retry_candidates])

    def render_suite_command(output_path: Path) -> list[str]:
        command = render_command(
            command_template,
            suite=suite.key,
            split=suite.split,
            model=args.model,
            output_jsonl=output_path.as_posix(),
            workers=args.workers,
            swe_rex_auth_token=swe_rex_auth_token,
            task_limit=max(0, int(args.harbor_task_limit)),
            harbor_setup_timeout_sec=max(1, int(args.harbor_setup_timeout_sec)),
            harbor_run_timeout_sec=max(1, int(args.harbor_run_timeout_sec)),
            harbor_sync_timeout_sec=max(1, int(args.harbor_sync_timeout_sec)),
            harbor_build_timeout_sec=max(1, int(args.harbor_build_timeout_sec)),
            harbor_openrouter_timeout_sec=max(1, int(args.harbor_openrouter_timeout_sec)),
            harbor_prebuild_itx_cli=str(prebuild_itx_cli).lower(),
            harbor_preflight_enabled=str(args.harbor_preflight_enabled).strip().lower(),
            harbor_provider=str(args.harbor_provider).strip(),
            harbor_verified_dataset=str(args.harbor_verified_dataset).strip(),
            harbor_pro_public_dataset=str(args.harbor_pro_public_dataset).strip(),
            harbor_rebench_dataset=str(args.harbor_rebench_dataset).strip(),
            harbor_datasets_list_command=str(args.harbor_datasets_list_command).strip(),
            harbor_bench_search_profile=str(args.harbor_bench_search_profile).strip() or "off",
        )
        if args.runner == "harbor":
            for item in getattr(args, "harbor_task_name", []):
                value = str(item).strip()
                if value:
                    command.extend(["--task-name", value])
            for item in getattr(args, "harbor_exclude_task_name", []):
                value = str(item).strip()
                if value:
                    command.extend(["--exclude-task-name", value])
        if args.runner == "swe-rex" and swe_rex_auth_token and "--auth-token" not in command:
            command.extend(["--auth-token", swe_rex_auth_token])
        return command

    command = render_suite_command(output_jsonl)
    redacted_command = redact_command_for_log(command)
    (suite_dir / "command.txt").write_text(
        " ".join(shlex.quote(token) for token in redacted_command) + "\n"
    )

    return_code: int | None = None
    status = "planned"
    if not args.skip_exec:
        status = "running"
        try:
            result = _run_command(command, Path.cwd())
            return_code = int(result.returncode)
            (suite_dir / "stdout.txt").write_text(result.stdout)
            (suite_dir / "stderr.txt").write_text(result.stderr)
            status = "completed" if return_code == 0 else "failed_command"
        except FileNotFoundError as err:
            return_code = 127
            status = "runner_missing"
            (suite_dir / "stdout.txt").write_text("")
            (suite_dir / "stderr.txt").write_text(str(err) + "\n")

    records = load_records(output_jsonl)
    if not records and status == "completed":
        status = "completed_no_records"
    if not records and args.skip_exec:
        status = "skipped_exec_no_records"

    if not records and not args.allow_missing_output and not args.skip_exec:
        raise RuntimeError(
            f"missing output records for suite={suite.key}; expected {output_jsonl.as_posix()}"
        )

    metrics_output_file = output_jsonl
    if oracle_retry_budget > 0:
        metadata: dict[str, Any] = {
            "enabled": True,
            "runner": args.runner,
            "budget": oracle_retry_budget,
            "candidates": retry_strategies,
            "attempts": [],
            "decisions": [],
            "status": "skipped",
        }
        if args.runner != "harbor":
            metadata["status"] = "skipped_non_harbor_runner"
        elif args.skip_exec:
            metadata["status"] = "skipped_exec_mode"
        elif not records:
            metadata["status"] = "skipped_no_records"
        else:
            merged_records = [dict(row) for row in records]
            metadata["status"] = "completed"
            for retry_round in range(1, oracle_retry_budget + 1):
                eligible_instances = sorted(
                    {
                        instance_id
                        for instance_id in (
                            record_instance_id(item)
                            for item in merged_records
                            if is_oracle_retry_eligible(item)
                        )
                        if instance_id
                    }
                )
                if not eligible_instances:
                    break
                candidate_runs: list[tuple[str, list[dict[str, Any]]]] = []
                for strategy in retry_strategies:
                    retry_output = suite_dir / f"raw_results.retry{retry_round}.{strategy}.jsonl"
                    retry_command = render_suite_command(retry_output)
                    retry_command.extend(
                        [
                            "--job-name",
                            f"{args.run_id}-{suite.key}-retry{retry_round}-{strategy}",
                            "--prompt-strategy",
                            strategy,
                        ]
                    )
                    for instance_id in eligible_instances:
                        retry_command.extend(["--task-name", instance_id])
                    retry_command_path = (
                        suite_dir / f"command.retry{retry_round}.{strategy}.txt"
                    )
                    retry_command_path.write_text(
                        " ".join(
                            shlex.quote(token)
                            for token in redact_command_for_log(retry_command)
                        )
                        + "\n"
                    )
                    attempt: dict[str, Any] = {
                        "round": retry_round,
                        "strategy": strategy,
                        "eligible_instances": eligible_instances,
                        "output_jsonl": retry_output.as_posix(),
                    }
                    try:
                        retry_result = _run_command(retry_command, Path.cwd())
                        attempt["return_code"] = int(retry_result.returncode)
                        (suite_dir / f"stdout.retry{retry_round}.{strategy}.txt").write_text(
                            retry_result.stdout
                        )
                        (suite_dir / f"stderr.retry{retry_round}.{strategy}.txt").write_text(
                            retry_result.stderr
                        )
                    except FileNotFoundError as err:
                        attempt["return_code"] = 127
                        (suite_dir / f"stdout.retry{retry_round}.{strategy}.txt").write_text("")
                        (suite_dir / f"stderr.retry{retry_round}.{strategy}.txt").write_text(
                            str(err) + "\n"
                        )
                    candidate_rows = load_records(retry_output)
                    attempt["records"] = len(candidate_rows)
                    metadata["attempts"].append(attempt)
                    candidate_runs.append((strategy, candidate_rows))

                merged_records, decisions = merge_retry_candidates(
                    baseline_records=merged_records,
                    candidate_records_by_strategy=candidate_runs,
                    retry_round=retry_round,
                )
                metadata["decisions"].extend(decisions)

            merged_jsonl = suite_dir / "raw_results.merged.jsonl"
            write_records_jsonl(merged_jsonl, merged_records)
            records = merged_records
            metrics_output_file = merged_jsonl
            metadata["final_records"] = len(records)
            metadata["merged_output_jsonl"] = merged_jsonl.as_posix()

        (suite_dir / "oracle_retry_metadata.json").write_text(
            json.dumps(metadata, indent=2, ensure_ascii=True) + "\n"
        )

    metrics = compute_standardized_metrics(
        suite=suite,
        run_id=args.run_id,
        runner=args.runner,
        model=args.model,
        records=records,
        command=command,
        status=status,
        return_code=return_code,
        output_file=metrics_output_file,
    )
    (suite_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=True))
    return metrics


def append_history(history_path: Path, metrics_rows: list[dict[str, Any]]) -> None:
    """Append one line per suite into run history."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("a", encoding="utf-8") as handle:
        for row in metrics_rows:
            payload = {
                "run_id": row.get("run_id"),
                "suite": row.get("suite"),
                "suite_label": row.get("suite_label"),
                "runner": row.get("runner"),
                "model": row.get("model"),
                "status": row.get("status"),
                "pass_at_1": row.get("instances", {}).get("pass_at_1", 0.0),
                "total_instances": row.get("instances", {}).get("total", 0),
                "solved_instances": row.get("instances", {}).get("solved", 0),
                "total_input_tokens": row.get("usage", {}).get("input_tokens", {}).get("total", 0),
                "total_output_tokens": row.get("usage", {}).get("output_tokens", {}).get("total", 0),
                "total_cost_usd": row.get("usage", {}).get("cost_usd", {}).get("total", 0.0),
                "created_at": row.get("created_at"),
            }
            handle.write(json.dumps(payload, ensure_ascii=True) + "\n")


def write_summary(run_root: Path, metrics_rows: list[dict[str, Any]]) -> None:
    """Write markdown and json run summary."""
    summary_json = {
        "run_id": metrics_rows[0]["run_id"] if metrics_rows else "",
        "suites": metrics_rows,
    }
    (run_root / "summary.json").write_text(json.dumps(summary_json, indent=2, ensure_ascii=True))

    lines: list[str] = []
    lines.append(f"# SWE Benchmark Baseline ({summary_json['run_id']})")
    lines.append("")
    for row in metrics_rows:
        instances = row.get("instances", {})
        usage = row.get("usage", {})
        lines.append(f"## {row.get('suite_label', row.get('suite'))}")
        lines.append(f"- status: `{row.get('status')}`")
        lines.append(f"- runner/model: `{row.get('runner')}` / `{row.get('model')}`")
        lines.append(
            f"- pass@1: {instances.get('pass_at_1', 0.0):.3f} "
            f"({instances.get('solved', 0)}/{instances.get('total', 0)})"
        )
        lines.append(
            f"- usage: in={usage.get('input_tokens', {}).get('total', 0)} "
            f"out={usage.get('output_tokens', {}).get('total', 0)} "
            f"cost_usd={usage.get('cost_usd', {}).get('total', 0.0):.6f}"
        )
        lines.append("")
    (run_root / "summary.md").write_text("\n".join(lines).strip() + "\n")


def write_protocol_lock(
    *,
    run_root: Path,
    args: argparse.Namespace,
    suites: list[SuiteSpec],
) -> None:
    """Persist the exact benchmark protocol for reproducible comparisons."""
    payload: dict[str, Any] = {
        "run_id": str(args.run_id),
        "runner": str(args.runner),
        "model": str(args.model),
        "suite_selector": str(args.suite),
        "suite_keys": [item.key for item in suites],
        "workers": int(args.workers),
        "parallel_suites": int(args.parallel_suites),
        "skip_exec": bool(args.skip_exec),
        "allow_missing_output": bool(args.allow_missing_output),
        "allow_suite_failure_status": sorted(
            {
                str(value).strip()
                for value in getattr(args, "allow_suite_failure_status", [])
                if str(value).strip()
            }
        ),
        "oracle_retry_budget": int(args.oracle_retry_budget),
        "oracle_retry_candidates": int(args.oracle_retry_candidates),
        "auto_cleanup_before_limited_run": str(args.auto_cleanup_before_limited_run),
        "cleanup_trigger_task_limit": int(args.cleanup_trigger_task_limit),
        "cleanup_keep_results_runs": int(args.cleanup_keep_results_runs),
        "cleanup_keep_job_dirs": int(args.cleanup_keep_job_dirs),
        "cleanup_jobs_root": str(args.cleanup_jobs_root),
        "cleanup_temp_workspace": str(args.cleanup_temp_workspace),
        "cleanup_temp_runtime_home_prefix": str(args.cleanup_temp_runtime_home_prefix),
        "results_root": str(Path(args.results_root).resolve()),
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    if str(args.runner) == "harbor":
        payload.update(
            {
                "harbor_provider": str(args.harbor_provider),
                "harbor_task_limit": int(args.harbor_task_limit),
                "harbor_setup_timeout_sec": int(args.harbor_setup_timeout_sec),
                "harbor_run_timeout_sec": int(args.harbor_run_timeout_sec),
                "harbor_sync_timeout_sec": int(args.harbor_sync_timeout_sec),
                "harbor_build_timeout_sec": int(args.harbor_build_timeout_sec),
                "harbor_openrouter_timeout_sec": int(args.harbor_openrouter_timeout_sec),
                "harbor_prebuild_itx_cli": str(args.harbor_prebuild_itx_cli),
                "harbor_preflight_enabled": str(args.harbor_preflight_enabled),
                "harbor_bench_search_profile": str(args.harbor_bench_search_profile),
                "harbor_verified_dataset": str(args.harbor_verified_dataset),
                "harbor_pro_public_dataset": str(args.harbor_pro_public_dataset),
                "harbor_rebench_dataset": str(args.harbor_rebench_dataset),
                "harbor_datasets_list_command": str(args.harbor_datasets_list_command),
                "harbor_task_name": [
                    str(value).strip()
                    for value in getattr(args, "harbor_task_name", [])
                    if str(value).strip()
                ],
                "harbor_exclude_task_name": [
                    str(value).strip()
                    for value in getattr(args, "harbor_exclude_task_name", [])
                    if str(value).strip()
                ],
            }
        )
    (run_root / "protocol_lock.json").write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n")


def collect_disallowed_suite_failures(
    metrics_rows: list[dict[str, Any]],
    allowed_statuses: list[str] | tuple[str, ...],
) -> list[dict[str, str]]:
    """Return suite failures that should trigger non-zero harness exit."""
    allowed = {value.strip() for value in allowed_statuses if value.strip()}
    violations: list[dict[str, str]] = []
    for row in metrics_rows:
        status = str(row.get("status", "")).strip()
        if status in FAILURE_STATUSES and status not in allowed:
            violations.append(
                {
                    "suite": str(row.get("suite", "")).strip(),
                    "suite_label": str(row.get("suite_label", "")).strip(),
                    "status": status,
                }
            )
    return violations


def main() -> int:
    """CLI entrypoint."""
    args = parse_args()
    suites = selected_suites(args.suite)
    results_root = Path(args.results_root).resolve()
    cleanup_summary = cleanup_limited_harbor_artifacts(args, str(args.run_id))
    run_root = results_root / args.run_id
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "pre_run_cleanup.json").write_text(
        json.dumps(cleanup_summary, indent=2, ensure_ascii=True) + "\n"
    )
    write_protocol_lock(run_root=run_root, args=args, suites=suites)

    if len(suites) == 1:
        metrics_rows = [run_suite(suite=suites[0], args=args, run_root=run_root)]
    else:
        max_workers = max(1, min(args.parallel_suites, len(suites)))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(run_suite, suite=suite, args=args, run_root=run_root)
                for suite in suites
            ]
            metrics_rows = [future.result() for future in futures]

    metrics_rows.sort(key=lambda row: str(row.get("suite", "")))
    append_history(results_root / "history.jsonl", metrics_rows)
    write_summary(run_root, metrics_rows)
    failures = collect_disallowed_suite_failures(metrics_rows, args.allow_suite_failure_status)
    print(
        json.dumps(
            {
                "run_id": args.run_id,
                "run_root": run_root.as_posix(),
                "failure_statuses_checked": sorted(FAILURE_STATUSES),
                "allowed_failure_statuses": sorted(
                    {
                        value.strip()
                        for value in args.allow_suite_failure_status
                        if value.strip()
                    }
                ),
                "disallowed_failures": failures,
            },
            indent=2,
        )
    )
    return 2 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
