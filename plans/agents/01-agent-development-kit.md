# Plan 01 — Agent Development Kit (ADK)

**Priority:** 1 (Highest Impact)
**Investigator:** #10 — The Agent Architect
**Mission:** Remove the biggest friction in agent development by providing a local CLI toolkit that validates, tests, and replays agent runs without Docker.

---

## Problem Statement

Today, the only way to test an agent is:
1. Write agent code
2. Build Docker container (`docker compose up --build`) — 2-5 minutes
3. Open the UI, click "New Run"
4. Wait for execution — 5-120 minutes
5. Discover your `rebench-agent.json` was malformed, or your output JSONL had the wrong schema

This loop kills velocity. Agent authors need a sub-minute local feedback cycle.

## Deliverables

### 1. New CLI Entry Point: `scripts/rebench-cli.py`

A single CLI tool with three subcommands:

```
python scripts/rebench-cli.py agent validate [--config PATH]
python scripts/rebench-cli.py agent test --tasks TASKS.jsonl [--config PATH] [--timeout 300]
python scripts/rebench-cli.py agent replay --run-dir PATH [--format table|json]
```

### 2. Subcommand: `agent validate`

**Purpose:** Static validation of agent configuration — catches errors in seconds.

**Implementation Steps:**

1. Create `src/backend/adk_validate.py`
2. Load and parse `rebench-agent.json`:
   - Check required fields: `name`, `entry_point`, `args_template`
   - Validate `entry_point` file exists relative to config location
   - Validate `args_template` placeholders are from the known set: `{output_jsonl}`, `{task_file}`, `{results_root}`, `{run_id}`, `{model}`
   - Check `install_command` (if present) doesn't contain dangerous tokens (reuse `DANGEROUS_TOKENS` from `run_agent.py:47`)
   - Validate `requirements.txt` exists if referenced
3. Dry-run argument template expansion:
   - Substitute all placeholders with dummy values
   - Run `shlex.split()` on the result (catches quoting issues)
   - Report any `ValueError` / `KeyError` from failed substitution
4. Check for common mistakes:
   - `entry_point` is executable (`os.access(path, os.X_OK)`) or is a `.py` file
   - `args_template` includes `{output_jsonl}` (required for results)
   - Agent name doesn't contain path-traversal characters (fix from CI#5 finding 1)
5. Output: Green checkmarks for each validation, red X with specific error message on failure

**Files to create:**
- `src/backend/adk_validate.py` (~120 lines)

**Files to modify:**
- `scripts/rebench-cli.py` (new file, CLI entry point)

### 3. Subcommand: `agent test`

**Purpose:** Launch agent locally against a small task file and validate output.

**Implementation Steps:**

1. Create `src/backend/adk_test.py`
2. Load `rebench-agent.json` (run `validate` first, abort on failure)
3. Create a temporary run directory in `/tmp/rebench-adk-test-{timestamp}/`
4. If `install_command` is present AND no install marker exists:
   - Run install command with `shlex.split()` (not `.split()` — fix from CI#2 finding 3)
   - Set timeout to 120s
   - Write marker scoped to config hash (fix from CI#2 finding 20)
5. Build the agent command using the same logic as `run_agent.py:_build_agent_cmd()`:
   - Extract this into a shared function `src/backend/agent_command.py:build_agent_command()` (fix from CI#2 finding 8)
   - Substitute template placeholders with actual paths
6. Launch agent subprocess:
   - Use `subprocess.Popen()` (not `.run()`) for streaming output
   - Capture stdout/stderr to files AND stream to terminal
   - Enforce `--timeout` (default 300s)
   - Kill process group on timeout (fix from CI#2 finding 1)
7. After completion, validate output JSONL:
   - Parse each line as JSON
   - Check required fields: `instance_id` or `task` (accept both)
   - Check `resolved` or `solved` field exists and is boolean-coercible
   - Check for extra fields (warn, don't error)
   - Report line-by-line validation results
8. Print summary:
   ```
   Agent Test Results
   ==================
   Tasks provided:  10
   Tasks completed: 10
   Resolved:        3 (30%)
   Output valid:    YES
   Elapsed:         42.3s
   ```

**Files to create:**
- `src/backend/adk_test.py` (~180 lines)
- `src/backend/agent_command.py` (~60 lines) — shared command builder

**Files to modify:**
- `src/backend/run_agent.py` — refactor to use shared `agent_command.py`
- `src/backend/rebench_ui_server.py` — refactor `_trigger_scheduled_run` and `_route_post` to use shared `agent_command.py`

### 4. Subcommand: `agent replay`

**Purpose:** Re-render an existing run's results through the scoring/display pipeline locally.

**Implementation Steps:**

1. Create `src/backend/adk_replay.py`
2. Accept `--run-dir` pointing to a completed run directory
3. Load `agent_output.jsonl` from the run directory
4. Apply the same scoring logic used by `rebench_ui_server.py:_load_run_payload()`:
   - Count resolved/total
   - Compute pass rate
   - Group by category if available
5. Apply `result_differ.py:compute_diff()` against a previous run if `--compare-to` is provided
6. Apply `leaderboard.py` ranking logic
7. Apply `rebench_council.py:_build_focus_groups()` to show what the council would focus on
8. Output as:
   - `--format table`: ASCII table with pass rate, category breakdown, focus groups
   - `--format json`: Raw JSON matching the API response format
   - `--format markdown`: Formatted markdown report

**Files to create:**
- `src/backend/adk_replay.py` (~150 lines)

### 5. Sample Task File

Create a minimal sample task file for testing:

**Files to create:**
- `examples/sample-tasks.jsonl` — 5 trivial tasks (e.g., "add a function", "fix a typo") that any agent should be able to attempt

### 6. Documentation

**Files to create:**
- `agent_templates/llm-based/README.md` (fix from CI#10 finding 10)

**Files to modify:**
- `agent_templates/basic/README.md` — add ADK section
- `docs/` — add `agent-development-guide.md` covering the full ADK workflow

---

## Bug Fixes Included

These bugs from the investigation are fixed as part of this work:

| Bug | Fix Location |
|-----|-------------|
| CI#10-1: `AGENT_NAME` defined after `main()` | Move to top of both templates |
| CI#10-4: LLM template writes all results at end | Change to streaming with `f.flush()` |
| CI#10-5: `install_cmd.split()` unsafe | Use `shlex.split()` everywhere via shared `agent_command.py` |
| CI#10-10: LLM template has no README | Create README.md |
| CI#10-11: Basic template missing `--results-root` | Add to `rebench-agent.json` |
| CI#10-13: Mini-agent silent on missing `--output-jsonl` | Make `required=True` |
| CI#10-15: `MAX_RETRIES` unused | Remove dead constant |
| CI#2-8: Command building duplicated in 3 places | Extract to `agent_command.py` |
| CI#2-20: INSTALL_MARKER persists across runs | Scope marker to config hash |

---

## Testing Strategy

1. Unit test `adk_validate.py` with valid/invalid configs
2. Unit test `adk_test.py` with the sample tasks against the basic template
3. Integration test: scaffold a new agent, validate, test, verify output
4. Manual test: replay an existing run directory

## Estimated Scope

- New files: 5 (~570 lines)
- Modified files: 5
- Complexity: Medium — mostly wiring existing logic into new entry points
