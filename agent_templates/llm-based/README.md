# {AGENT_NAME}

An LLM-based Rebench Studio agent scaffolded from the `llm-based` template.
Uses the Anthropic Claude API with tool use and structured output.

## Quick Start

1. Set your API key in `.env`:

   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```

2. Edit `agent.py` to customize tasks, tools, and evaluation logic.
3. Add dependencies to `requirements.txt`.
4. Launch Rebench Studio:

   ```bash
   ./start-studio.sh
   ```

5. Click **+ New Run**, select **Custom Agent**, and launch.

## Local Development with ADK

Before building Docker, validate and test locally:

```bash
# Validate config
python scripts/rebench-cli.py agent validate --config agent_templates/llm-based/rebench-agent.json

# Test locally
python scripts/rebench-cli.py agent test --config agent_templates/llm-based/rebench-agent.json --timeout 120

# Replay a completed run
python scripts/rebench-cli.py agent replay --run-dir results/my-run --format table
```

## Files

| File | Purpose |
|---|---|
| `agent.py` | Agent entry point. Uses Claude API with tool use in an agentic loop. |
| `rebench-agent.json` | Configuration file read by Rebench Studio. Defines entry point, install command, and argument template. |
| `requirements.txt` | Python dependencies (includes `anthropic` SDK). |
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

## Customization

### Adding Tools

Define tools in the `TOOLS` list and implement handlers in `handle_tool_call()`.

### Evaluation Logic

Replace `_evaluate_response()` with domain-specific evaluation (e.g., running tests, checking output against expected results, or using a verifier model).

### Concurrency

Set `--workers` to control parallel task execution via the thread pool.

## Documentation

- [Getting Started](../../docs/getting-started.md)
- [Agent API Reference](../../docs/agent-api-reference.md)
- [Architecture](../../docs/architecture.md)
- [Troubleshooting](../../docs/troubleshooting.md)
