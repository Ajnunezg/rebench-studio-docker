# Agent Development Guide

This guide covers the full Agent Development Kit (ADK) workflow for building, testing, and debugging custom agents for Rebench Studio.

## The Problem

Without the ADK, the agent development loop looks like:

1. Write agent code
2. Build Docker container (`docker compose up --build`) -- 2-5 minutes
3. Open the UI, click "New Run"
4. Wait for execution -- 5-120 minutes
5. Discover your `rebench-agent.json` was malformed or output had the wrong schema

The ADK provides a **sub-minute local feedback cycle**.

## Quick Start

```bash
# 1. Validate your agent config
python scripts/rebench-cli.py agent validate --config my-agent/rebench-agent.json

# 2. Test locally against your tasks
python scripts/rebench-cli.py agent test --config my-agent/rebench-agent.json --timeout 300

# 3. Replay and analyze a completed run
python scripts/rebench-cli.py agent replay --run-dir results/my-run-001 --format table
```

## CLI Reference

### `agent validate`

Static validation of `rebench-agent.json`. Catches errors in seconds.

```bash
python scripts/rebench-cli.py agent validate [--config PATH]
```

**What it checks:**
- Required fields: `name`, `entry_point`, `args_template`
- Entry point script exists and is a `.py` file or executable
- No dangerous shell tokens in `entry_point` or `install_command`
- All placeholders in `args_template` are from the supported set
- Template expansion doesn't fail (quoting issues, missing placeholders)
- Agent name doesn't contain path-traversal characters
- Referenced `requirements.txt` exists

**Exit codes:** 0 = valid, 1 = errors found.

### `agent test`

Launches your agent locally against its built-in tasks and validates the output.

```bash
python scripts/rebench-cli.py agent test [--config PATH] [--timeout 300]
```

**What it does:**
1. Validates config (runs `agent validate` first)
2. Runs `install_command` if present (with scoped caching)
3. Launches the agent subprocess, streaming output to terminal
4. Validates output JSONL line by line
5. Prints a summary with pass rate and timing

**Output:**
```
Agent Test Results
==================
Exit code:       0
Tasks completed: 5
Resolved:        3 (60%)
Output valid:    YES
Elapsed:         2.5s
Run directory:   /tmp/rebench-adk-test-1709654321
```

### `agent replay`

Re-renders an existing run through the scoring and analysis pipeline.

```bash
python scripts/rebench-cli.py agent replay --run-dir PATH [--format table|json|markdown] [--compare-to PATH]
```

**Formats:**
- `table` (default): ASCII table with pass rate, category breakdown, focus groups
- `json`: Raw JSON matching the API response format
- `markdown`: Formatted markdown report

**Comparison mode:** Use `--compare-to` to diff against a baseline run and detect regressions.

## Configuration: `rebench-agent.json`

```json
{
  "name": "My Agent",
  "entry_point": "python3 agent.py",
  "install_command": "pip install -r requirements.txt",
  "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl} --run-id {run_id} --results-root {results_root}"
}
```

### Fields

| Field | Required | Description |
|---|---|---|
| `name` | Yes | Human-readable agent name. No `/`, `\`, or `..`. |
| `entry_point` | Yes | Command to launch the agent. |
| `install_command` | No | Dependency install command (run once, cached). |
| `args_template` | No | Argument template with `{placeholder}` substitution. |

### Supported Placeholders

| Placeholder | Description |
|---|---|
| `{model}` | Model identifier from launch config. |
| `{workers}` | Concurrency count. |
| `{output_jsonl}` | Path where agent must write JSONL results. |
| `{run_id}` | Unique run identifier. |
| `{results_root}` | Top-level results directory. |

## Output Format

Your agent must write one JSON object per line to the `{output_jsonl}` path:

```jsonl
{"task": "task-001", "resolved": true, "model": "claude-sonnet-4-6"}
{"task": "task-002", "resolved": false, "root_cause_category": "patch_quality", "root_cause_reason": "Incomplete fix"}
```

### Required Fields

- `task` or `instance_id`: Task identifier string
- `resolved`, `solved`, or `success`: Boolean pass/fail indicator

### Optional Fields

- `model`: Model used for this task
- `root_cause_category`: Failure category for council analysis
- `root_cause_reason`: Human-readable failure reason
- `tool_call_count` / `tool_result_count`: Tool use metrics
- `elapsed_seconds`: Per-task timing
- `exception_type` / `exception_message`: Error details

## Templates

Two templates are available for scaffolding:

### Basic Template (`agent_templates/basic/`)

Minimal agent with hardcoded tasks and a `solve()` function. Good for simple benchmarks.

### LLM-Based Template (`agent_templates/llm-based/`)

Full agentic loop using Claude API with tool use, concurrent execution, and streaming output. Good for real-world coding agents.

## Workflow

```
[Edit agent.py] --> [validate] --> [test] --> [fix issues] --> [Docker build] --> [Full run]
                        |              |
                        v              v
                   Sub-second      < 5 min
                   feedback        local test
```

The ADK eliminates the Docker build from the inner development loop.
