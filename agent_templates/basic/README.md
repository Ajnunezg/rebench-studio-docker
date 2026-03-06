# {AGENT_NAME}

A basic Rebench Studio agent scaffolded from the `basic` template.

## Quick Start

1. Edit `agent.py` to implement your task-solving logic.
2. Add dependencies to `requirements.txt`.
3. Launch Rebench Studio:

   ```bash
   ./start-studio.sh
   ```

4. Click **+ New Run**, select **Custom Agent**, and launch.

## Local Development with ADK

Before building Docker, validate and test locally:

```bash
# Validate config
python scripts/rebench-cli.py agent validate --config agent_templates/basic/rebench-agent.json

# Test locally
python scripts/rebench-cli.py agent test --config agent_templates/basic/rebench-agent.json --timeout 60

# Replay a completed run
python scripts/rebench-cli.py agent replay --run-dir results/my-run --format table
```

## Files

| File | Purpose |
|---|---|
| `agent.py` | Agent entry point. Contains `solve()` function and task list. |
| `rebench-agent.json` | Configuration file read by Rebench Studio. Defines entry point, install command, and argument template. |
| `requirements.txt` | Python dependencies installed before the first run. |
| `README.md` | This file. |

## Configuration

The `rebench-agent.json` tells Rebench Studio how to run your agent:

```json
{
  "name": "{AGENT_NAME}",
  "entry_point": "python3 agent.py",
  "install_command": "pip install -r requirements.txt",
  "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl} --run-id {run_id} --results-root {results_root}"
}
```

### Placeholders

| Placeholder | Description |
|---|---|
| `{model}` | Model ID selected at launch time. |
| `{workers}` | Concurrency count. |
| `{output_jsonl}` | Absolute path where you must write JSONL results. |
| `{run_id}` | Unique run identifier. |
| `{results_root}` | Top-level results directory. |

## Output Format

Write one JSON object per line to the `{output_jsonl}` path:

```jsonl
{"task": "task-001", "resolved": true, "model": "claude-sonnet-4-6"}
{"task": "task-002", "resolved": false, "root_cause_category": "patch_quality"}
```

Required fields: `task` (or `instance_id`) and `resolved` (or `solved`/`success`).

## Documentation

- [Getting Started](../../docs/getting-started.md)
- [Agent API Reference](../../docs/agent-api-reference.md)
- [Architecture](../../docs/architecture.md)
- [Troubleshooting](../../docs/troubleshooting.md)
