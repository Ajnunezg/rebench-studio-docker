"""Canonical schemas for Rebench agent I/O validation."""

from __future__ import annotations

REQUIRED_RESULT_FIELDS = {"instance_id", "resolved"}
OPTIONAL_RESULT_FIELDS = {"task", "model", "cost", "duration_seconds", "error", "patch"}

# "task" is accepted as an alias for "instance_id"
INSTANCE_ID_ALIASES = {"instance_id", "task"}

VALID_RESOLVED_VALUES = {
    "true", "false", "yes", "no", "1", "0",
    "ok", "success", "fail", "failure",
    "solved", "unsolved",
}

CONFIG_SCHEMA = {
    "required": ["name", "entry_point"],
    "optional": ["install_command", "args_template", "env", "description", "version"],
    "entry_point_must_exist": True,
    "args_template_must_contain": ["{output_jsonl}", "{tasks_file}"],
}

SUPPORTED_PLACEHOLDERS = frozenset(
    {"model", "workers", "output_jsonl", "run_id", "results_root"}
)

DANGEROUS_TOKENS = (
    r"[;&|`*?\[\]{}]"
    r"|\$\("
    r"|>>"
    r"|<<"
    r"|>\s"
    r"|<\s"
    r"|[\x00\n\r]"
)
