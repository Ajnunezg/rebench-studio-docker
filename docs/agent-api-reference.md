# Agent API Reference

This document describes everything an agent author needs to know: the
configuration schema, placeholder system, output format, exit codes,
environment variables, and timeout behavior.

---

## rebench-agent.json Schema

Place this file at the root of your agent directory (mounted at `/app/target`
inside the container, which maps to `my-agent-code/` on the host).

```json
{
  "name": "My Agent",
  "entry_point": "python3 agent.py",
  "install_command": "pip install -r requirements.txt",
  "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl} --run-id {run_id}"
}
```

### Fields

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | No | Human-readable agent name. Displayed in the dashboard. Defaults to `"Custom Agent"` if omitted. |
| `entry_point` | string | **Yes** | The command to launch the agent. Executed from the agent's working directory (`/app/target`). Must not contain shell meta-characters (`;`, `\|`, `` ` ``, `$(`). |
| `install_command` | string | No | A one-time setup command run before the first launch (e.g., `pip install -r requirements.txt` or `pip install -e .`). Runs from `/app/target`. Skipped if already completed (marker file at `/tmp/rebench_agent_install.ok`). |
| `args_template` | string | No | Arguments appended to `entry_point`. Supports placeholder substitution (see below). If empty, the agent is launched with no arguments beyond the entry point itself. |

### Validation Rules

- `entry_point` must not be empty.
- Neither `entry_point` nor `install_command` may contain forbidden tokens:
  `;`, `&`, `|`, `` ` ``, `*`, `?`, `[`, `]`, `{`, `}`, `$(`, `>>`, `<<`,
  `>`, `<`, null bytes, or newlines.
- `args_template` may only reference supported placeholders (see below).
  Unsupported placeholders cause a validation error.
- The config file must be under 64 KB.
- The file must be valid JSON.

---

## Placeholder Reference

Placeholders in `args_template` are replaced at launch time using Python's
`str.format_map()`. They use `{name}` syntax.

| Placeholder | Type | Description |
|---|---|---|
| `{model}` | string | The model identifier selected at run launch (e.g., `claude-sonnet-4-6`, `o3-mini`). May be empty if not specified. |
| `{workers}` | string | The worker/concurrency count as a string (e.g., `"8"`). |
| `{output_jsonl}` | string | Absolute path where the agent should write its JSONL results. This is the primary output channel. Example: `/app/results/my-run-001/agent_output.jsonl`. |
| `{run_id}` | string | The unique run identifier (e.g., `my-run-001`). Matches `[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}`. |
| `{results_root}` | string | Absolute path to the top-level results directory (e.g., `/app/results`). |

### Example expansion

Given:
```json
{
  "entry_point": "python3 agent.py",
  "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl}"
}
```

The actual command becomes:
```
python3 agent.py --model claude-sonnet-4-6 --workers 8 --output-jsonl /app/results/run-001/agent_output.jsonl
```

---

## Output JSONL Format

Your agent writes one JSON object per line to the file at `{output_jsonl}`.
Each line represents one task result.

### Required fields

| Field | Type | Description |
|---|---|---|
| `task` or `instance_id` | string | Unique task identifier. Used for cross-run diffing and leaderboard tracking. |
| `resolved` or `solved` or `success` | boolean | Whether the task was solved. Accepted truthy values: `true`, `1`, `"yes"`, `"pass"`, `"passed"`, `"success"`, `"solved"`. Accepted falsy values: `false`, `0`, `"no"`, `"fail"`, `"failed"`, `"error"`, `"unsolved"`. |

### Optional metadata fields

These fields enhance dashboard analysis but are not required:

| Field | Type | Description |
|---|---|---|
| `model` or `model_name` | string | The model used for this task. |
| `root_cause_category` | string | Category of failure (e.g., `"patch_quality"`, `"tool_misuse"`, `"timeout"`). Used for council focus grouping. |
| `root_cause_domain` | string | Domain: `"infra"` or `"patch_quality"`. |
| `root_cause_reason` | string | Free-text explanation of the failure. |
| `infra_failure` | boolean | Whether this was an infrastructure failure (not the agent's fault). |
| `patch_quality_failure` | boolean | Whether the agent produced a low-quality patch. |
| `verifier_resolved` | boolean | Whether the verifier confirmed the patch resolves the issue. |
| `verifier_fail_to_pass_failures` | integer | Count of tests that should have passed but failed. |
| `verifier_pass_to_pass_failures` | integer | Count of passing tests that regressed. |
| `verifier_failed_tests` | integer | Total failed tests. |
| `tool_call_count` | integer | Number of tool calls the agent made. |
| `tool_result_count` | integer | Number of tool results received. |
| `exception_type` | string | Exception class name if the task errored. |
| `exception_message` | string | Exception message (truncated to 400 chars in council packets). |
| `trial_log_excerpt` | string | Relevant log excerpt (truncated to 1200 chars in council packets). |
| `task_name` | string | Human-readable task name (falls back to `instance_id`). |
| `run_retry_attempts` | integer | How many retries were attempted. |

### Example output

```jsonl
{"task": "django__django-14787", "resolved": true, "model": "claude-sonnet-4-6", "tool_call_count": 12, "tool_result_count": 12}
{"task": "flask__flask-4992", "resolved": false, "model": "claude-sonnet-4-6", "root_cause_category": "patch_quality", "patch_quality_failure": true, "exception_type": "AssertionError", "exception_message": "Expected 200 but got 500"}
{"task": "requests__requests-6028", "resolved": false, "model": "claude-sonnet-4-6", "infra_failure": true, "root_cause_category": "timeout", "root_cause_reason": "Container timed out after 300s"}
```

---

## Exit Code Conventions

| Exit Code | Meaning | Dashboard Status |
|---|---|---|
| `0` | All tasks completed successfully (may include failures in results). | `completed` |
| `1` | Agent exited with an error. | `failed` |
| `-1` | Agent was killed due to timeout (7200s default). | `failed` |
| `-2` | Agent could not be launched (OSError -- binary not found, permission denied, etc.). | `failed` |

The dashboard shows `completed` for exit code 0 and `failed` for anything else.
A `completed` run can still have individual task failures -- the exit code
reflects the agent process health, not task outcomes.

---

## Environment Variables Available to Agents

These environment variables are set inside the container and available to your
agent process:

| Variable | Description | Example |
|---|---|---|
| `ANTHROPIC_API_KEY` | Anthropic API key (if configured in `.env`). | `sk-ant-...` |
| `OPENAI_API_KEY` | OpenAI API key (if configured in `.env`). | `sk-...` |
| `AGENT_MODEL` | Model override from docker-compose environment. | `claude-sonnet-4-6` |
| `TARGET_CODEBASE` | Path to the agent code directory inside the container. | `/app/target` |
| `PYTHONUNBUFFERED` | Always set to `1` for immediate output flushing. | `1` |
| `PYTHONPATH` | Includes `/app` for module imports. | `/app` |
| `ITX_RESULTS_ROOT` | Results root directory. | `/app/results` |

Your agent can also read any additional environment variables you pass through
`docker-compose.yml` under the `environment` section.

---

## Timeout Behavior and Limits

### Agent execution timeout

- **Default: 7200 seconds (2 hours).**
- If the agent process does not exit within this window, it receives `SIGTERM`.
  If it still has not exited after 5 seconds, it receives `SIGKILL`.
- The exit code is set to `-1` on timeout.

### Install command timeout

- **Default: 300 seconds (5 minutes).**
- The `install_command` runs once before the first agent launch.
- If it times out, the run is marked `failed` immediately.

### Config file size limit

- **Maximum: 64 KB.**
- `rebench-agent.json` files larger than 64 KB are rejected.

### Run ID constraints

- Must match the regex `[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}`.
- Maximum 128 characters.
- Must start with an alphanumeric character.

### Council timeout (dmux mode)

- **Default: 1800 seconds (30 minutes).**
- Only applies when using council/dmux mode.
- Controls how long the system waits for the council pane to produce its plan.

### Resource limits (Docker)

As configured in `docker-compose.yml`:
- **CPU: 2 cores**
- **Memory: 4 GB**
- These can be adjusted in your local `docker-compose.yml`.
