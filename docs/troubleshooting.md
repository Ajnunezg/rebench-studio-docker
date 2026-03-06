# Troubleshooting

Solutions for common issues when running Rebench Studio.

---

## Agent Won't Start

### Symptoms

- Run immediately shows `failed` status.
- Error in logs: "Config validation failed".
- Agent process never appears in container.

### Causes and Solutions

**Missing `rebench-agent.json`**

The file must exist at `my-agent-code/rebench-agent.json` on the host, which
mounts to `/app/target/rebench-agent.json` in the container.

```bash
# Verify the file exists
ls my-agent-code/rebench-agent.json

# Or scaffold a new one
python3 src/backend/scaffold.py --template basic --name my-agent --output ./my-agent-code/
```

**Empty or invalid `entry_point`**

The `entry_point` field is required and must not be empty:

```json
{
  "entry_point": "python3 agent.py"
}
```

**Forbidden shell tokens in `entry_point` or `install_command`**

These characters are blocked for security: `;`, `&`, `|`, `` ` ``, `*`, `?`,
`[`, `]`, `{`, `}`, `$(`, `>>`, `<<`, `>`, `<`, null bytes, newlines.

Bad:
```json
{
  "entry_point": "python3 agent.py && echo done"
}
```

Good:
```json
{
  "entry_point": "python3 agent.py"
}
```

If you need complex shell logic, wrap it in a launcher script and point
`entry_point` at the script.

**Unsupported placeholders in `args_template`**

Only these placeholders are valid: `{model}`, `{workers}`, `{output_jsonl}`,
`{run_id}`, `{results_root}`.

Bad:
```json
{
  "args_template": "--model {model} --verbose {verbose}"
}
```

Good:
```json
{
  "args_template": "--model {model} --verbose"
}
```

**Config file too large**

The config file must be under 64 KB. If your config is large, move data into
separate files and reference them from your agent code.

**Install command failed**

Check the install output in the container logs:

```bash
docker compose logs rebench-studio | grep -i install
```

Common issues:
- Missing system dependencies (add them to the Dockerfile).
- Network errors during `pip install` (check container internet access).
- Wrong working directory (install runs from `/app/target`).

---

## No Results Appearing

### Symptoms

- Run shows `completed` but the dashboard has no task results.
- Pass rate shows 0/0.
- "raw_total_rows" is 0.

### Causes and Solutions

**Agent not writing to `{output_jsonl}` path**

Your agent must write to the exact path provided by the `{output_jsonl}`
placeholder. Do not hardcode a path.

```python
# Correct: use the path from args
parser.add_argument("--output-jsonl", required=True)
args = parser.parse_args()
with open(args.output_jsonl, "w") as f:
    f.write(json.dumps(result) + "\n")
```

```python
# Wrong: hardcoded path
with open("results.jsonl", "w") as f:
    f.write(json.dumps(result) + "\n")
```

**Malformed JSON lines**

Each line in the output file must be valid JSON. Lines that fail to parse are
silently skipped. Validate your output:

```bash
# Check each line is valid JSON
python3 -c "
import json, sys
for i, line in enumerate(open(sys.argv[1]), 1):
    try:
        json.loads(line)
    except json.JSONDecodeError as e:
        print(f'Line {i}: {e}')
" results/<run-id>/agent_output.jsonl
```

**Missing `task`/`instance_id` or `resolved`/`solved` fields**

The dashboard requires at minimum a task identifier and a pass/fail indicator:

```jsonl
{"task": "task-001", "resolved": true}
```

**Results cache not refreshed**

The run list caches for 15 seconds. Click **Refresh** in the toolbar or wait
for the next automatic poll cycle.

**Parent directory not created**

If your agent receives a path like `/app/results/run-001/agent_output.jsonl`,
the directory `/app/results/run-001/` should already exist (the runner creates
it). But if your agent writes to a subdirectory, ensure you create it:

```python
from pathlib import Path
output = Path(args.output_jsonl)
output.parent.mkdir(parents=True, exist_ok=True)
```

---

## Container Unhealthy

### Symptoms

- `docker compose ps` shows the container as `unhealthy`.
- Browser cannot reach `http://localhost:8765`.
- Healthcheck fails repeatedly.

### Causes and Solutions

**Port 8765 already in use**

```bash
# Check what's using the port
lsof -i :8765

# Change the port in docker-compose.yml
# ports: "127.0.0.1:9000:8765"
```

**Results directory not writable**

The healthcheck writes a test file to the results directory. If the volume
mount has permission issues:

```bash
# Ensure the directory exists and is writable
mkdir -p results
chmod 777 results
```

**Docker daemon not running**

```bash
# Check Docker
docker info

# Start Docker Desktop or Colima
colima start
```

**Missing API keys (indirect)**

While missing API keys do not directly cause health failures, they will cause
agent runs to fail immediately, which may make the system appear broken.

**Out of disk space**

```bash
# Check disk space
df -h

# Clean old Docker resources
docker system prune -f
```

**tmux not available**

The healthcheck verifies tmux is installed. In the standard Docker image, tmux
is included. If you are running the server outside Docker:

```bash
# macOS
brew install tmux

# Ubuntu/Debian
apt install tmux
```

---

## Run Stuck

### Symptoms

- Run status stays at `running` indefinitely.
- No new results appear.
- Agent process is consuming resources but not progressing.

### Causes and Solutions

**Agent timeout not reached yet**

The default agent timeout is 7200 seconds (2 hours). If your agent is
legitimately slow, wait longer or adjust the timeout.

**Agent is waiting for user input**

If your agent prompts for input on stdin, it will hang inside the container.
Ensure your agent runs non-interactively.

**Deadlock or infinite loop in agent code**

Check the agent's output logs:

```bash
cat results/<run-id>/agent_stdout.log
cat results/<run-id>/agent_stderr.log
```

**Cancel the stuck run**

Use the API to cancel:

```bash
curl -X POST http://localhost:8765/api/run/<run-id>/cancel
```

Or delete the run and start over:

```bash
curl -X DELETE http://localhost:8765/api/run/<run-id>
```

**Council harvest timeout (dmux mode)**

If using council mode, the system waits up to 1800 seconds for the top pane
to produce `DMUX_COUNCIL_DONE`. If the pane is not responding:

1. Check the tmux session: `docker exec -it <container> tmux ls`
2. Attach to the session: `docker exec -it <container> tmux attach`
3. Look for errors in the pane output.

---

## Permission Denied

### Symptoms

- `PermissionError` in container logs.
- Agent cannot write files.
- Install command fails with permission errors.

### Causes and Solutions

**Container runs as non-root user**

The Dockerfile creates a `rebench` user (non-root) for security. Files on
mounted volumes must be writable by this user.

```bash
# Quick fix for development: make directories world-writable
chmod -R 777 results/ my-agent-code/
```

For production, match the UID/GID:

```bash
# Check the UID inside the container
docker exec rebench-studio-rebench-studio-1 id
# uid=999(rebench) gid=999(rebench)

# Set ownership on host
sudo chown -R 999:999 results/ my-agent-code/
```

**Read-only filesystem**

If you see "Read-only file system" errors, check that the volume mounts in
`docker-compose.yml` are correct and not using `:ro` (read-only) mode.

**pip install writes to system directories**

The `install_command` runs as the non-root `rebench` user. If your
`requirements.txt` tries to install system-wide:

```bash
# Use --user flag in your install command
"install_command": "pip install --user -r requirements.txt"
```

Or install dependencies in the Dockerfile instead:

```dockerfile
# Add to Dockerfile before the USER line
RUN pip install --no-cache-dir your-package==1.0
```

---

## Other Issues

### Logs are JSON and hard to read

The server emits structured JSON logs. Use `jq` for human-readable output:

```bash
docker compose logs rebench-studio | jq -r '.message // .'
```

### Browser shows stale data

The frontend polls every 5 seconds. Force refresh with Ctrl+Shift+R or click
the Refresh button in the toolbar. Keyboard shortcut: `r`.

### Export not working

Ensure the run has completed. Export is available via the toolbar dropdown or
keyboard shortcut `e`. Supported formats: JSON, CSV, Markdown.

### Container restarts repeatedly

Check `docker compose logs rebench-studio` for the crash reason. Common causes:
- Syntax error in `start.sh` (check shell syntax).
- Python import error (missing dependency).
- Port conflict inside the container.

The `restart: unless-stopped` policy in `docker-compose.yml` means the
container will keep restarting. To stop the loop:

```bash
docker compose down
```
