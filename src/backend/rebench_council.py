"""Build rebench council artifacts for dmux top-pane deliberation."""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

INFRA_PACKET_BUDGET = 2


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _as_int(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            return int(float(text))
        except ValueError:
            return 0
    return 0


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "y", "on", "pass", "passed"}:
            return True
        if lowered in {"false", "0", "no", "n", "off", "fail", "failed"}:
            return False
    return False


def _row_solved(row: dict[str, Any]) -> bool | None:
    # Delegate to canonical shared utility.
    from solved_utils import row_solved
    return row_solved(row)


def _tool_pathology(tool_call_count: int, tool_result_count: int) -> bool:
    if tool_call_count <= 0:
        return False
    if tool_result_count <= 0:
        return True
    gap = abs(tool_call_count - tool_result_count)
    return gap >= max(3, int(tool_call_count * 0.5))


def _build_real_world_fields(
    *,
    patch_quality_failure: bool,
    infra_failure: bool,
    verifier_signal: bool,
    tool_pathology: bool,
    recurring_category: bool,
) -> tuple[str, str, str]:
    if patch_quality_failure:
        return (
            "patch_quality_regression",
            "Failure indicates code change quality gaps likely to affect user-visible task completion.",
            "optimization_target",
        )
    if verifier_signal:
        return (
            "verification_failure_pattern",
            "Verifier failures indicate reproducible behavior regressions on realistic repository tasks.",
            "optimization_target",
        )
    if tool_pathology:
        return (
            "tool_execution_instability",
            "Tool call/result mismatch indicates unreliable agent execution loops in real workflows.",
            "optimization_target",
        )
    if infra_failure and recurring_category:
        return (
            "recurrent_infra_stability_risk",
            "Repeated infra failures threaten production reliability and should be mitigated as stability risk.",
            "risk-mitigation",
        )
    if infra_failure:
        return (
            "isolated_infra_noise",
            "One-off infra failure has weak user-facing evidence and is deprioritized for optimization.",
            "risk-mitigation",
        )
    return (
        "behavioral_uncertainty",
        "Failure has limited direct evidence but still represents potentially actionable behavior drift.",
        "optimization_target",
    )


def score_failure_row(row: dict[str, Any], *, category_frequency: int) -> int:
    """Score failure rows for real-world relevance (anti-benchmax)."""
    patch_quality_failure = _as_bool(row.get("patch_quality_failure"))
    infra_failure = _as_bool(row.get("infra_failure"))
    verifier_failed_tests = _as_int(row.get("verifier_fail_to_pass_failures"))
    verifier_resolved_raw = row.get("verifier_resolved")
    verifier_resolved = verifier_resolved_raw if isinstance(verifier_resolved_raw, bool) else None
    verifier_signal = verifier_failed_tests > 0 or verifier_resolved is False
    call_count = _as_int(row.get("tool_call_count"))
    result_count = _as_int(row.get("tool_result_count"))
    tool_pathology = _tool_pathology(call_count, result_count)
    recurring_category = category_frequency > 1
    user_signal = patch_quality_failure or verifier_signal or tool_pathology

    score = 0
    if patch_quality_failure:
        score += 3
    if recurring_category:
        score += 2
    if verifier_signal:
        score += 1
    if tool_pathology:
        score += 1
    if infra_failure and not user_signal:
        score -= 2
    if infra_failure and category_frequency <= 1 and not user_signal:
        score -= 1
    return score


def _build_packet(
    *,
    row: dict[str, Any],
    index: int,
    category_frequency: int,
) -> dict[str, Any]:
    patch_quality_failure = _as_bool(row.get("patch_quality_failure"))
    infra_failure = _as_bool(row.get("infra_failure"))
    verifier_failed_tests = _as_int(row.get("verifier_fail_to_pass_failures"))
    verifier_pass_to_pass = _as_int(row.get("verifier_pass_to_pass_failures"))
    verifier_total_failed = _as_int(row.get("verifier_failed_tests")) or (
        verifier_failed_tests + verifier_pass_to_pass
    )
    verifier_resolved_raw = row.get("verifier_resolved")
    verifier_resolved = verifier_resolved_raw if isinstance(verifier_resolved_raw, bool) else None
    verifier_signal = verifier_failed_tests > 0 or verifier_resolved is False
    tool_call_count = _as_int(row.get("tool_call_count"))
    tool_result_count = _as_int(row.get("tool_result_count"))
    pathology = _tool_pathology(tool_call_count, tool_result_count)
    recurring_category = category_frequency > 1
    score = score_failure_row(row, category_frequency=category_frequency)
    signal, why_real_world, bench_risk_profile = _build_real_world_fields(
        patch_quality_failure=patch_quality_failure,
        infra_failure=infra_failure,
        verifier_signal=verifier_signal,
        tool_pathology=pathology,
        recurring_category=recurring_category,
    )
    task_name = _as_text(row.get("task_name")) or _as_text(row.get("instance_id"))
    category = _as_text(row.get("root_cause_category")) or "unknown"
    packet_id = f"packet-{index:04d}"
    return {
        "packet_id": packet_id,
        "instance_id": _as_text(row.get("instance_id")),
        "task_name": task_name,
        "root_cause_category": category,
        "root_cause_domain": _as_text(row.get("root_cause_domain")) or (
            "infra" if infra_failure else "patch_quality"
        ),
        "root_cause_reason": _as_text(row.get("root_cause_reason")),
        "infra_failure": infra_failure,
        "patch_quality_failure": patch_quality_failure,
        "verifier_resolved": verifier_resolved,
        "verifier_fail_to_pass_failures": verifier_failed_tests,
        "verifier_pass_to_pass_failures": verifier_pass_to_pass,
        "verifier_failed_tests": verifier_total_failed,
        "tool_call_count": tool_call_count,
        "tool_result_count": tool_result_count,
        "tool_pathology": pathology,
        "exception_type": _as_text(row.get("exception_type")),
        "exception_message": _as_text(row.get("exception_message"))[:400],
        "trial_log_excerpt": _as_text(row.get("trial_log_excerpt"))[:1200],
        "model_name": _as_text(row.get("model_name")) or _as_text(row.get("model")),
        "run_retry_attempts": _as_int(row.get("run_retry_attempts")),
        "real_world_priority": score,
        "real_world_signal": signal,
        "why_real_world": why_real_world,
        "bench_risk_profile": bench_risk_profile,
        "evidence_refs": [
            ref
            for ref in [
                _as_text(row.get("instance_id")),
                _as_text(row.get("trial_name")),
                _as_text(row.get("job_dir")),
            ]
            if ref
        ],
    }


def _build_focus_groups(
    *,
    packets: list[dict[str, Any]],
    bucket_min: int,
    top_limit: int,
) -> tuple[list[dict[str, Any]], int]:
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for packet in packets:
        by_category[packet["root_cause_category"]].append(packet)

    groups: list[dict[str, Any]] = []
    infra_groups: list[dict[str, Any]] = []
    for category, category_packets in by_category.items():
        sorted_packets = sorted(
            category_packets,
            key=lambda item: (-int(item["real_world_priority"]), item["packet_id"]),
        )
        frequency = len(sorted_packets)
        risk_profile = (
            "risk-mitigation"
            if all(packet.get("bench_risk_profile") == "risk-mitigation" for packet in sorted_packets)
            else "optimization_target"
        )
        task_counts = Counter(_as_text(packet.get("task_name")) for packet in sorted_packets if packet.get("task_name"))
        group = {
            "bucket_id": f"bucket-{category}",
            "root_cause_category": category,
            "failure_count": frequency,
            "bench_risk_profile": risk_profile,
            "group_priority": max(int(item["real_world_priority"]) for item in sorted_packets) + frequency,
            "real_world_signal": sorted_packets[0]["real_world_signal"],
            "why_real_world": sorted_packets[0]["why_real_world"],
            "task_name_frequency": [
                {"task_name": task_name, "count": count}
                for task_name, count in sorted(task_counts.items(), key=lambda item: (-item[1], item[0]))[:10]
            ],
            "packet_ids": [packet["packet_id"] for packet in sorted_packets],
            "packets": sorted_packets,
        }
        include_primary = frequency >= max(1, bucket_min) or risk_profile == "optimization_target"
        if include_primary:
            groups.append(group)
        elif risk_profile == "risk-mitigation":
            infra_groups.append(group)

    groups.sort(
        key=lambda item: (-int(item["group_priority"]), item["root_cause_category"]),
    )
    infra_groups.sort(
        key=lambda item: (-int(item["group_priority"]), item["root_cause_category"]),
    )

    frequent_infra_groups = [
        group for group in groups if group["bench_risk_profile"] == "risk-mitigation" and group["failure_count"] >= bucket_min
    ]
    if not frequent_infra_groups and infra_groups:
        groups.append(infra_groups[0])

    selected_groups: list[dict[str, Any]] = []
    selected_packet_total = 0
    infra_included = 0
    packet_budget = max(1, top_limit)
    for group in groups:
        if selected_packet_total >= packet_budget:
            break
        remaining = packet_budget - selected_packet_total
        selected_packets = group["packets"][:remaining]
        if not selected_packets:
            continue
        selected_group = dict(group)
        selected_group["packets"] = selected_packets
        selected_group["packet_ids"] = [packet["packet_id"] for packet in selected_packets]
        selected_group["included_packet_count"] = len(selected_packets)
        selected_packet_total += len(selected_packets)
        if selected_group["bench_risk_profile"] == "risk-mitigation":
            infra_included += 1
        selected_groups.append(selected_group)

    if infra_included == 0:
        retained = 0
        for group in infra_groups:
            if retained >= INFRA_PACKET_BUDGET:
                break
            if selected_packet_total >= packet_budget:
                break
            remaining = packet_budget - selected_packet_total
            selected_packets = group["packets"][: min(remaining, INFRA_PACKET_BUDGET - retained)]
            if not selected_packets:
                continue
            selected_group = dict(group)
            selected_group["packets"] = selected_packets
            selected_group["packet_ids"] = [packet["packet_id"] for packet in selected_packets]
            selected_group["included_packet_count"] = len(selected_packets)
            selected_groups.append(selected_group)
            selected_packet_total += len(selected_packets)
            retained += len(selected_packets)
            if selected_packet_total >= packet_budget:
                break

    selected_groups.sort(
        key=lambda item: (-int(item["group_priority"]), item["root_cause_category"]),
    )
    return selected_groups, selected_packet_total


def _council_output_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "DmuxCouncilPlan",
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "ranked_tweaks"],
        "properties": {
            "status": {"type": "string", "enum": ["complete", "incomplete"]},
            "summary": {"type": "string"},
            "ranked_tweaks": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "priority",
                        "title",
                        "impact_scope",
                        "impacted_module",
                        "evidence_refs",
                        "acceptance_check",
                        "benchmaxing_warning",
                        "expected_behavioral_metric_effect",
                        "if_benchmark_only",
                        "must_validate_core",
                    ],
                    "properties": {
                        "priority": {"type": "integer", "minimum": 1},
                        "title": {"type": "string", "minLength": 4},
                        "impact_scope": {"type": "string"},
                        "impacted_module": {"type": "string"},
                        "evidence_refs": {"type": "array", "items": {"type": "string"}},
                        "acceptance_check": {"type": "string"},
                        "benchmaxing_warning": {"type": "string"},
                        "expected_behavioral_metric_effect": {"type": "string"},
                        "if_benchmark_only": {"type": "boolean"},
                        "must_validate_core": {"type": "boolean"},
                    },
                },
            },
        },
    }


def _validate_council_plan(plan_data: Any) -> list[str]:
    """Validate a council plan structure.

    Returns a list of error strings. Empty list means valid.
    """
    errors: list[str] = []
    if not isinstance(plan_data, dict):
        errors.append("plan_data must be a dict")
        return errors

    ranked_tweaks = plan_data.get("ranked_tweaks")
    if ranked_tweaks is None:
        errors.append("missing required key 'ranked_tweaks'")
        return errors
    if not isinstance(ranked_tweaks, list):
        errors.append("'ranked_tweaks' must be a list")
        return errors

    for idx, tweak in enumerate(ranked_tweaks):
        prefix = f"ranked_tweaks[{idx}]"
        if not isinstance(tweak, dict):
            errors.append(f"{prefix}: must be a dict")
            continue
        if "title" not in tweak:
            errors.append(f"{prefix}: missing required key 'title'")
        if "impacted_module" not in tweak:
            errors.append(f"{prefix}: missing required key 'impacted_module'")

    return errors


def _render_prompt(
    *,
    run_id: str,
    model: str,
    taskset_path: Path,
    output_path: Path,
    schema_path: Path,
    focus: list[dict[str, Any]],
) -> str:
    lines = [
        "# Rebench Council Brief",
        "",
        "You are the `Codex (Top)` dmux orchestrator. Run a short board deliberation, then write a machine-readable plan.",
        "",
        f"RUN_ID={run_id}",
        f"MODEL={model}",
        f"COUNCIL_TASKSET_PATH={taskset_path.as_posix()}",
        f"COUNCIL_OUTPUT_PATH={output_path.as_posix()}",
        f"COUNCIL_SCHEMA_PATH={schema_path.as_posix()}",
        "",
        "## Required Council Roles",
        "- Patch-Quality Lead",
        "- Tooling Lead",
        "- Reliability Lead",
        "- Product-Impact Lead",
        "",
        "## Decision Rules",
        "- Optimize for real-world agent performance and user-facing reliability.",
        "- Do not propose benchmark-only hacks unless they clearly improve core behavior in `itx-core`, `itx-ffi`, or tool contracts.",
        "- Every recommendation must include evidence refs and an acceptance check.",
        "- **CRITICAL:** You must actively search the web to research patterns, tools, and best practices.",
        "- **CRITICAL:** Use first-class resources for inspiration and comparative analysis, such as: Krafton AI KIRA, Factory AI Docs, Cursor Docs, Devin, Cascade, Forge, Kilo, Claude Code, and OpenAI.",
        "",
        "## Focus Buckets",
    ]
    for group in focus:
        lines.append(
            (
                f"- {group['root_cause_category']} "
                f"(count={group['failure_count']}, priority={group['group_priority']}, "
                f"profile={group['bench_risk_profile']})"
            )
        )
        lines.append(f"  why_real_world: {group['why_real_world']}")
        lines.append(f"  packet_ids: {', '.join(group['packet_ids'])}")
    lines.extend(
        [
            "",
            "## Output Contract",
            f"- Write JSON to `{output_path.as_posix()}` matching schema at `{schema_path.as_posix()}`.",
            "- Print `DMUX_COUNCIL_DONE` when finished.",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=True) + "\n")


def build_implementation_prompt(plan_path: Path) -> str:
    """Build the prompt for the implementation agent based on the council plan."""
    if not plan_path.exists():
        return ""
    
    try:
        plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ""
    
    prompt = f"""# Rebench Improvement Harness: Implementation Phase

You are the implementation agent (Codex 5.3 xhigh). Your task is to implement the following council recommendations to improve the core agent.

## CRITICAL INSTRUCTIONS (ANTI-BENCHMAXING)
- Do not implement benchmark-specific hacks, hints, or hardcoded answers.
- You must only modify core agent logic, system prompts, or tool schemas in `itx-core` or `itx-ffi` to improve general performance.
- After making changes, you must verify that your changes apply universally and are not specific to the failing tests.

## RESOURCES & CAPABILITIES
- **CRITICAL:** You must actively search the web to research patterns, tools, and best practices while implementing these changes.
- **CRITICAL:** Use first-class resources for inspiration and comparative analysis, such as: Krafton AI KIRA, Factory AI Docs, Cursor Docs, Devin, Cascade, Forge, Kilo, Claude Code, and OpenAI.

## Council Recommendations

"""
    tweaks = plan_data.get("ranked_tweaks", [])
    for idx, tweak in enumerate(tweaks):
        prompt += f"### Tweak {idx + 1}: {tweak.get('title', 'Unknown')}\n"
        prompt += f"- **Priority**: {tweak.get('priority', 'unknown')}\n"
        prompt += f"- **Impact Scope**: {tweak.get('impact_scope', 'unknown')}\n"
        prompt += f"- **Impacted Module**: {tweak.get('impacted_module', 'unknown')}\n"
        prompt += f"- **Evidence**: {', '.join(tweak.get('evidence_refs', []))}\n"
        prompt += f"- **Description**: {tweak.get('tweak_description', '')}\n"
        prompt += f"- **Acceptance Check**: {tweak.get('acceptance_check', '')}\n\n"
        
    prompt += "Please implement these tweaks now. Explain your reasoning before modifying files.\n"
    return prompt

def build_council_artifacts(
    *,
    rows: list[dict[str, Any]],
    council_dir: Path,
    run_id: str,
    model: str,
    top_limit: int,
    bucket_min: int,
    output_plan_path: Path,
) -> dict[str, Any]:
    """Build council artifacts from raw rebench rows."""
    council_dir.mkdir(parents=True, exist_ok=True)
    failed_rows = []
    for row in rows:
        solved = _row_solved(row)
        if solved is True:
            continue
        failed_rows.append(row)

    category_counts = Counter(_as_text(row.get("root_cause_category")) or "unknown" for row in failed_rows)
    packets = [
        _build_packet(
            row=row,
            index=index + 1,
            category_frequency=category_counts[_as_text(row.get("root_cause_category")) or "unknown"],
        )
        for index, row in enumerate(failed_rows)
    ]
    packets.sort(key=lambda item: (-int(item["real_world_priority"]), item["packet_id"]))

    focus_groups, selected_packet_total = _build_focus_groups(
        packets=packets,
        bucket_min=max(1, bucket_min),
        top_limit=max(1, top_limit),
    )

    packets_path = council_dir / "council_packets.jsonl"
    focus_path = council_dir / "council_focus.json"
    schema_path = council_dir / "council_schema.json"
    prompt_path = council_dir / "council_prompt.md"
    implementation_prompt_path = council_dir / "council_implementation_prompt.md"

    write_jsonl(packets_path, packets)
    focus_payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "run_id": run_id,
        "model": model,
        "failed_rows_total": len(failed_rows),
        "packets_total": len(packets),
        "selected_packet_total": selected_packet_total,
        "top_limit": max(1, top_limit),
        "bucket_min": max(1, bucket_min),
        "focus_groups": [
            {
                key: value
                for key, value in group.items()
                if key != "packets"
            }
            for group in focus_groups
        ],
    }
    focus_path.write_text(json.dumps(focus_payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    schema_payload = _council_output_schema()
    schema_path.write_text(json.dumps(schema_payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    prompt_text = _render_prompt(
        run_id=run_id,
        model=model,
        taskset_path=focus_path,
        output_path=output_plan_path,
        schema_path=schema_path,
        focus=focus_groups,
    )
    prompt_path.write_text(prompt_text, encoding="utf-8")
    return {
        "packets_total": len(packets),
        "focus_groups_total": len(focus_groups),
        "selected_packet_total": selected_packet_total,
        "output_paths": {
            "council_packets": packets_path.as_posix(),
            "council_focus": focus_path.as_posix(),
            "council_prompt": prompt_path.as_posix(),
            "council_implementation_prompt": implementation_prompt_path.as_posix(),
            "council_schema": schema_path.as_posix(),
            "council_plan": output_plan_path.as_posix(),
        },
    }

