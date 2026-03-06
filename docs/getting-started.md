# Getting Started with Rebench Studio

Rebench Studio is a Docker-based dashboard for running, monitoring, and comparing
AI agent benchmarks. This guide takes you from zero to your first completed run.

---

## Prerequisites

1. **Docker** (with Docker Compose)
   - macOS: [Docker Desktop](https://docs.docker.com/desktop/install/mac-install/) or [Colima](https://github.com/abiosoft/colima)
   - Linux: `apt install docker.io docker-compose-plugin`
   - Verify: `docker info` should succeed without errors.

2. **API Keys** (at least one)
   - `ANTHROPIC_API_KEY` for Claude models
   - `OPENAI_API_KEY` for GPT models
   - Keys are passed to the container via the `.env` file.

3. **Disk Space**
   - The Docker image is ~500 MB. Each benchmark run may write 10-100 MB of results.

---

## Quick Start (5 Steps)

### Step 1: Clone the repository

```bash
git clone <repo-url> rebench-studio-docker
cd rebench-studio-docker
```

### Step 2: Configure API keys

Create a `.env` file in the project root (or edit the one generated on first launch):

```bash
cat > .env <<'EOF'
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-...
USE_DMUX=false
EOF
```

### Step 3: Place your agent code

Copy your agent code into `my-agent-code/`, or scaffold a new agent:

```bash
python3 src/backend/scaffold.py --template basic --name my-agent --output ./my-agent-code/
```

This creates a working `rebench-agent.json` and a minimal agent script. See
[Agent API Reference](agent-api-reference.md) for the full config schema.

### Step 4: Launch the studio

```bash
./start-studio.sh
```

This builds the Docker image, starts the container, waits for the health
endpoint, and opens `http://localhost:8765` in your browser.

Alternatively, run manually:

```bash
docker compose up -d --build
# Wait for healthy, then open http://localhost:8765
```

### Step 5: Start a benchmark run

1. Click **+ New Run** in the top toolbar.
2. Choose your agent type (Default, Custom, or KIRA).
3. Fill in the run ID, model, and worker count.
4. Click **Launch**.
5. Watch the run progress in the detail panel on the right.

---

## Writing a Custom Agent

A custom agent is any executable that Rebench Studio can launch inside the
container. You define its interface in a `rebench-agent.json` file placed at the
root of `my-agent-code/`.

### Minimal example

**my-agent-code/rebench-agent.json**

```json
{
  "name": "My First Agent",
  "entry_point": "python3 agent.py",
  "install_command": "pip install -r requirements.txt",
  "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl} --run-id {run_id}"
}
```

**my-agent-code/agent.py**

```python
#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output-jsonl", required=True)
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()

    output = Path(args.output_jsonl)
    output.parent.mkdir(parents=True, exist_ok=True)

    # Run your tasks here. Write one JSON line per task result.
    results = [
        {"task": "task-001", "resolved": True, "model": args.model},
        {"task": "task-002", "resolved": False, "model": args.model,
         "root_cause_category": "patch_quality"},
    ]

    with open(output, "w") as f:
        for row in results:
            f.write(json.dumps(row) + "\n")

    print(f"Wrote {len(results)} results to {output}")

if __name__ == "__main__":
    main()
```

### How it works

1. Rebench Studio reads `rebench-agent.json` from `/app/target` (mounted from
   `my-agent-code/` on your host).
2. It runs the `install_command` once (if provided), then launches
   `entry_point` with arguments from `args_template`.
3. Placeholders like `{model}` and `{output_jsonl}` are replaced with actual
   values at launch time.
4. Your agent writes JSONL output to the path given by `{output_jsonl}`.
5. The dashboard reads the JSONL file and displays results.

---

## Interpreting Results

After a run completes, the detail panel shows:

| Section | What it tells you |
|---|---|
| **Summary Grid** | Pass/fail counts, model used, agent type, run status |
| **Focus Buckets** | Root-cause categories of failures, grouped and ranked by real-world priority |
| **Packet Preview** | Individual failure records with evidence and scoring |
| **Council Plan** | Ranked improvement recommendations (if council mode was enabled) |
| **Live Stream** | Real-time tmux capture of the agent execution (if dmux is enabled) |

Key metrics:
- **raw_total_rows**: Total tasks evaluated.
- **raw_failed_rows**: Tasks that did not pass.
- **Pass rate**: `(total - failed) / total`.
- **real_world_priority**: Higher values indicate failures more likely to affect
  real users (not just benchmark noise).

---

## Common Pitfalls

### Agent fails immediately with "Config validation failed"

Your `rebench-agent.json` is missing or invalid. Common issues:
- `entry_point` is empty or contains forbidden shell tokens (`;`, `|`, `` ` ``).
- `args_template` uses an unsupported placeholder. Valid placeholders:
  `{model}`, `{workers}`, `{output_jsonl}`, `{run_id}`, `{results_root}`.
- File exceeds 64 KB.

### No results appearing in the dashboard

- Verify your agent writes to the path provided by `{output_jsonl}`, not a
  hardcoded path.
- Each line must be valid JSON. Malformed lines are silently skipped.
- The results cache refreshes every 15 seconds. Click **Refresh** or wait.

### Container shows "unhealthy"

The healthcheck hits `/api/runs`. If it fails:
- Check the container logs: `docker compose logs rebench-studio`
- Verify port 8765 is not already in use on the host.
- Ensure the `results/` directory is writable.

### Permission denied errors

The container runs as a non-root user (`rebench`). If your agent writes files
to mounted volumes, ensure the host directories (`results/`, `my-agent-code/`)
are writable by UID 999 or use `chmod 777` for testing.

### Run appears stuck

- Default timeout is 7200 seconds (2 hours). Check if your agent is still running.
- If using dmux council mode, the council has a separate timeout (default 1800s).
- Check agent logs at `results/<run-id>/agent_stdout.log` and
  `results/<run-id>/agent_stderr.log`.

---

## Next Steps

- [Agent API Reference](agent-api-reference.md) -- Full schema and placeholder docs
- [Architecture Overview](architecture.md) -- System design and data flow
- [Troubleshooting](troubleshooting.md) -- Detailed problem/solution guide
