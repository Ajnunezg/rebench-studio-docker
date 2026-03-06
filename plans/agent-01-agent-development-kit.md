# Agent Plan 01 — Agent Development Kit (ADK)

**Priority:** 1 / 10
**Investigator:** CI #10 — The Agent Architect
**Estimated Complexity:** High
**Files to Create:** `src/backend/adk.py`, `src/backend/adk_schemas.py`, `tests/test_adk.py`
**Files to Modify:** `src/backend/rebench_ui_server.py`, `agent_templates/basic/agent.py`, `agent_templates/llm-based/agent.py`, `scaffold.py`

---

## Mission

Eliminate the biggest friction in the agent development lifecycle: today, testing an agent requires building a full Docker container, launching via the UI, waiting for execution, and manually inspecting output. The ADK collapses this to a sub-minute local loop with three CLI subcommands.

---

## Context & Motivation

### Problems Found by CI #10
1. No local test harness for agent authors — Docker required for any validation
2. Inconsistent result-writing strategies across templates (streaming vs batch)
3. Basic template `rebench-agent.json` missing `--results-root`
4. `_evaluate_response` heuristic produces false positives
5. LLM template writes results only at end — all lost on crash
6. No README in LLM-based template

### User Pain
- A single iteration cycle (edit agent -> test -> see results) takes 5-15 minutes
- Config errors (bad JSON, missing fields, wrong paths) only surface at runtime inside Docker
- No way to validate output format without running the full pipeline
- New users have no local onboarding path

---

## Architecture

```
rebench agent validate   -->  adk.py:validate_config()
rebench agent test       -->  adk.py:run_local_test()
rebench agent replay     -->  adk.py:replay_run()
```

The ADK is a single Python module (`adk.py`) with a CLI entry point, importable functions, and a schema definition module (`adk_schemas.py`). It reuses existing code from `run_agent.py` and `scaffold.py` without duplicating logic.

---

## Implementation Plan

### Step 1: Define Output Schema (`src/backend/adk_schemas.py`)

Create a canonical schema for agent output JSONL lines:

```python
"""Canonical schemas for Rebench agent I/O validation."""

REQUIRED_RESULT_FIELDS = {"instance_id", "resolved"}
OPTIONAL_RESULT_FIELDS = {"task", "model", "cost", "duration_seconds", "error", "patch"}
VALID_RESOLVED_VALUES = {"true", "false", "yes", "no", "1", "0", "ok", "success", "fail", "failure", "solved", "unsolved"}

CONFIG_SCHEMA = {
    "required": ["name", "entry_point"],
    "optional": ["install_command", "args_template", "env", "description", "version"],
    "entry_point_must_exist": True,
    "args_template_must_contain": ["{output_jsonl}", "{tasks_file}"],
}
```

### Step 2: Implement `rebench agent validate` (`src/backend/adk.py`)

Statically validates `rebench-agent.json` without running anything:

```python
def validate_config(config_path: Path, agent_dir: Path) -> list[ValidationIssue]:
    """
    Checks performed:
    1. JSON syntax validity
    2. Required fields present: name, entry_point
    3. entry_point file exists relative to agent_dir
    4. args_template contains {output_jsonl} and {tasks_file} placeholders
    5. install_command (if present) does not contain DANGEROUS_TOKENS
    6. env values are strings (not nested objects)
    7. Placeholder {AGENT_NAME} has been replaced (not still literal)
    8. If requirements.txt exists, verify it's parseable
    """
```

Output format:
```
$ rebench agent validate ./my-agent/
Validating ./my-agent/rebench-agent.json ...

  [PASS] JSON syntax valid
  [PASS] Required fields: name, entry_point
  [PASS] Entry point exists: agent.py
  [WARN] args_template missing {results_root} placeholder
  [FAIL] Placeholder {AGENT_NAME} not replaced in agent.py:125
  [PASS] No dangerous tokens in install_command
  [PASS] requirements.txt parseable (12 packages)

Result: 1 error, 1 warning. Fix errors before deploying.
```

### Step 3: Implement `rebench agent test` (`src/backend/adk.py`)

Launches the agent locally using the same command-construction logic as `run_agent.py`:

```python
def run_local_test(
    config_path: Path,
    tasks_file: Path,
    output_dir: Path | None = None,
    timeout: int = 300,
    max_tasks: int | None = None,
) -> TestReport:
    """
    Steps:
    1. Call validate_config() first — abort on errors
    2. Create temp output dir if not specified
    3. Build command from config using _build_agent_command() (extracted from run_agent.py)
    4. If max_tasks set, create a truncated copy of tasks_file
    5. Launch subprocess with Popen (not blocking run())
    6. Stream stdout/stderr to console with prefixed lines
    7. On completion, validate every line of output JSONL:
       - Valid JSON?
       - Has instance_id?
       - Has resolved field?
       - resolved value in VALID_RESOLVED_VALUES?
    8. Print summary: N tasks processed, N valid results, N errors
    9. Return TestReport dataclass
    """
```

Output format:
```
$ rebench agent test ./my-agent/ --tasks sample.jsonl --max-tasks 3
Using config: ./my-agent/rebench-agent.json
Agent: my-cool-agent v1.0
Entry point: agent.py
Tasks: sample.jsonl (3 of 150 tasks)

[agent] Starting task django__django-12345...
[agent] Task completed: resolved=true (4.2s)
[agent] Starting task flask__flask-6789...
[agent] Task completed: resolved=false (2.1s)
[agent] Starting task numpy__numpy-1111...
[agent] Task completed: resolved=true (8.7s)

Output Validation:
  Line 1: VALID  {instance_id: "django__django-12345", resolved: true}
  Line 2: VALID  {instance_id: "flask__flask-6789", resolved: false}
  Line 3: VALID  {instance_id: "numpy__numpy-1111", resolved: true}

Summary: 3/3 tasks completed, 3/3 results valid, 2/3 resolved
Total time: 15.0s | Avg: 5.0s/task
```

### Step 4: Implement `rebench agent replay` (`src/backend/adk.py`)

Re-processes existing run output through the scoring pipeline:

```python
def replay_run(
    run_id: str | None = None,
    output_jsonl: Path | None = None,
    results_root: Path = Path("results"),
) -> ReplayReport:
    """
    Steps:
    1. If run_id given, find the run directory and locate agent_output.jsonl
    2. If output_jsonl given directly, use that
    3. Parse all JSONL lines, validate schema
    4. Compute metrics: total, resolved, failed, resolve_rate
    5. Run through leaderboard scoring logic (import from leaderboard.py)
    6. Run through result_differ logic if a previous run exists
    7. Display results in the same format the dashboard would show:
       - Summary metrics
       - Focus groups (if applicable)
       - Regressions vs. previous run
       - Cost breakdown (if cost data present)
    8. Return ReplayReport dataclass
    """
```

### Step 5: Extract Shared Command Builder

Refactor the duplicated command-construction logic into a shared function. This fixes the code smell found by CI #1 (finding 14) and CI #2 (finding 8):

**In `src/backend/run_agent.py`, extract:**
```python
def build_agent_command(
    config: dict,
    tasks_file: str,
    output_jsonl: str,
    results_root: str | None = None,
    extra_args: dict | None = None,
) -> list[str]:
    """Build the subprocess command from rebench-agent.json config.

    Used by: run_agent.py, rebench_ui_server.py, adk.py
    Replaces: 3 duplicated command-construction blocks
    """
```

**Update callers:**
- `run_agent.py:main()` — use `build_agent_command()` instead of inline split
- `rebench_ui_server.py:_route_post` (line ~1186) — use shared function
- `rebench_ui_server.py:_trigger_scheduled_run` (line ~191) — use shared function

### Step 6: Create Sample Tasks File

Add `agent_templates/sample_tasks.jsonl` with 5 representative tasks for local testing:

```jsonl
{"instance_id": "test__hello-world-001", "task": "Write a function that returns 'hello world'", "repo": "test/hello-world", "base_commit": "abc123"}
{"instance_id": "test__fizzbuzz-002", "task": "Implement fizzbuzz for numbers 1-100", "repo": "test/fizzbuzz", "base_commit": "def456"}
{"instance_id": "test__sort-003", "task": "Implement quicksort", "repo": "test/sort", "base_commit": "ghi789"}
{"instance_id": "test__parse-004", "task": "Parse a CSV file into a list of dicts", "repo": "test/parse", "base_commit": "jkl012"}
{"instance_id": "test__api-005", "task": "Create a REST endpoint that returns user data", "repo": "test/api", "base_commit": "mno345"}
```

### Step 7: Add CLI Entry Point

Add argument parsing to `adk.py`:

```python
def main():
    parser = argparse.ArgumentParser(prog="rebench", description="Rebench Agent Development Kit")
    sub = parser.add_subparsers(dest="command")

    # rebench agent validate
    val_p = sub.add_parser("validate", help="Validate agent config and code")
    val_p.add_argument("agent_dir", type=Path, help="Path to agent directory")

    # rebench agent test
    test_p = sub.add_parser("test", help="Run agent locally on sample tasks")
    test_p.add_argument("agent_dir", type=Path)
    test_p.add_argument("--tasks", type=Path, required=True)
    test_p.add_argument("--max-tasks", type=int, default=None)
    test_p.add_argument("--timeout", type=int, default=300)
    test_p.add_argument("--output-dir", type=Path, default=None)

    # rebench agent replay
    replay_p = sub.add_parser("replay", help="Re-process existing run output")
    replay_p.add_argument("--run-id", type=str, default=None)
    replay_p.add_argument("--output-jsonl", type=Path, default=None)
    replay_p.add_argument("--results-root", type=Path, default=Path("results"))
```

### Step 8: Fix Template Bugs Found by CI #10

While building the ADK, fix these template issues:

1. **`agent_templates/basic/agent.py`** — Move `AGENT_NAME` definition to top of file (before `main()`)
2. **`agent_templates/basic/rebench-agent.json`** — Add `{results_root}` to `args_template`
3. **`agent_templates/llm-based/agent.py`** — Switch from batch write to streaming with `f.flush()` after each result (match basic template pattern)
4. **`agent_templates/llm-based/agent.py`** — Remove unused `MAX_RETRIES = 3` or implement retry logic
5. **`agent_templates/llm-based/`** — Create `README.md` matching basic template's format
6. **`scaffold.py:100`** — Add `.sh`, `.env`, `.html`, `.j2` to text-file suffix allow-list
7. **`scaffold.py:66`** — Add path-traversal character rejection to `validate_name()`

### Step 9: Update `start-studio.sh` to Install ADK

Add a pip-installable entry point so `rebench` CLI works locally:

```bash
# In start-studio.sh or as a separate install script
pip install -e ./src/backend/  # If we add a pyproject.toml
# Or simply:
alias rebench="python3 $(dirname $0)/src/backend/adk.py"
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #10, #12 | No local test harness | `rebench agent test` |
| CI #10, #1 | `AGENT_NAME` defined after `main()` | Move to top |
| CI #10, #11 | Basic template missing `--results-root` | Add to args_template |
| CI #10, #4 | LLM template batch-writes (crash = lost data) | Switch to streaming |
| CI #10, #15 | `MAX_RETRIES` unused | Remove or implement |
| CI #10, #10 | LLM template has no README | Create README.md |
| CI #5, #1 | Agent name allows path-traversal | Add validation |
| CI #5, #19 | Scaffold suffix allow-list incomplete | Add missing extensions |
| CI #2, #8 | Command building duplicated in 3 places | Extract shared function |
| CI #1, #14 | Same duplication in server | Use shared function |

---

## Testing Strategy

1. **Unit tests for `validate_config()`** — test each validation rule with passing and failing configs
2. **Unit tests for output JSONL validation** — test schema enforcement on various line formats
3. **Integration test for `run_local_test()`** — use basic template + sample_tasks.jsonl
4. **Integration test for `replay_run()`** — use a fixture run directory
5. **Manual smoke test** — scaffold a new agent, validate, test, iterate

---

## Success Criteria

- [ ] `rebench agent validate ./my-agent/` completes in <1 second
- [ ] `rebench agent test ./my-agent/ --tasks sample.jsonl --max-tasks 3` completes in <60 seconds
- [ ] `rebench agent replay --run-id <id>` produces output matching dashboard display
- [ ] All 3 agent templates pass `rebench agent validate` without errors
- [ ] Command-construction logic exists in exactly 1 place
- [ ] Zero Docker builds required for basic agent iteration
