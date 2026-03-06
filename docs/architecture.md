# Architecture Overview

This document describes the system design, component layout, data flow, and
API surface of Rebench Studio.

---

## System Diagram

```
 Host Machine
 +-----------------------------------------------------------------+
 |                                                                 |
 |  my-agent-code/          results/            .env               |
 |  (your agent)            (run data)          (API keys)         |
 |       |                      |                   |              |
 +-------|----------------------|-------------------|------ --------+
         |                      |                   |
         v (mount)              v (mount)           v (env vars)
 +-------|----------------------|-------------------|---------------+
 | Docker Container (rebench-studio)                               |
 |                                                                 |
 |  /app/target  <---->  /app/results  <---->  env: ANTHROPIC_...  |
 |       |                     ^                                   |
 |       |                     |                                   |
 |  +----v---------+    +------+--------+    +------------------+  |
 |  | Agent Runner |    |  UI Server    |    | tmux / dmux      |  |
 |  | run_agent.py |--->| (port 8765)   |<---| (council panes)  |  |
 |  +--------------+    |               |    +------------------+  |
 |                      | GET /api/runs |                          |
 |                      | GET /api/run  |                          |
 |                      | POST /start   |                          |
 |                      | GET /health   |                          |
 |                      | ...           |                          |
 |                      +-------+-------+                          |
 |                              |                                  |
 |                              v                                  |
 |                      +-------+-------+                          |
 |                      | Static Assets |                          |
 |                      | /app/ui/      |                          |
 |                      | index.html    |                          |
 |                      | app.js        |                          |
 |                      | styles.css    |                          |
 |                      +---------------+                          |
 +------------------------------+----------------------------------+
                                |
                                v (HTTP :8765)
                        +-------+-------+
                        |   Browser     |
                        | localhost:8765 |
                        +---------------+
```

---

## Component Descriptions

### UI Server (`src/backend/rebench_ui_server.py`)

The central HTTP server. Built on Python's `ThreadingHTTPServer` and
`BaseHTTPRequestHandler` (no framework dependencies). Responsibilities:

- Serve the single-page web UI (static HTML/JS/CSS).
- Expose REST API endpoints for run management.
- Detect and validate agent configurations.
- Launch agent processes via `ProcessTracker`.
- Cache run enumeration with a 15-second TTL.
- Emit structured JSON logs to stderr.

### Agent Runner (`src/backend/run_agent.py`)

Launched by the UI server when starting a "custom" agent run. It:

1. Loads and validates `/app/target/rebench-agent.json`.
2. Runs the `install_command` (once, with a marker file).
3. Builds the launch command from `entry_point` + `args_template`.
4. Executes the agent as a subprocess with a 7200-second timeout.
5. Writes `rebench_v2_autonomous_summary.json` to the run directory.

### Autonomous Orchestrator (`src/backend/run_rebench_v2_autonomous.py`)

Launched for "default" (non-custom) runs. Orchestrates a full rebench cycle:

1. Runs preflight checks (Docker, Harbor CLI, API keys, datasets).
2. Invokes `swe_harness` for the benchmark suite.
3. Builds the improvement backlog from raw results.
4. Generates council artifacts and optionally dispatches to dmux.
5. Writes the comprehensive summary JSON.

### Council System (`src/backend/rebench_council.py`)

Analyzes failed benchmark results and produces council artifacts:

- **Packets**: Individual failure records scored by real-world priority.
- **Focus Groups**: Failures grouped by root-cause category.
- **Council Prompt**: Markdown brief for the dmux top-pane deliberation.
- **Output Schema**: JSON Schema the council plan must conform to.

### Dmux Dispatch (`src/backend/dmux_top_dispatch.py`)

Interfaces with tmux to dispatch prompts and harvest results:

- Discovers target panes by session name and pane title.
- Loads the council prompt into a tmux buffer and pastes it.
- Polls for the completion marker (`DMUX_COUNCIL_DONE`) or output file.

### Dmux Layout (`src/backend/dmux_max_layout.sh`)

Bash script that creates the tmux session with a 5-pane "max" layout:
- Top pane: Codex (Top) -- receives council prompts.
- Bottom row: Claude Code, Forge, Codex, Droid.

### Web UI (`src/ui/`)

Single-page application built with vanilla JavaScript, CSS, and HTML:

- **index.html**: Page structure, modals, wizard steps.
- **app.js**: All application logic -- polling, rendering, keyboard shortcuts,
  comparison mode, export.
- **styles.css**: Dark glassmorphism theme, responsive layout, animations.

---

## API Endpoint Reference

All endpoints return JSON unless noted. The server binds to port 8765.

### GET endpoints

| Path | Description | Query Parameters |
|---|---|---|
| `GET /` | Serves the web UI (`index.html`). | -- |
| `GET /assets/{path}` | Serves static assets (JS, CSS, SVG, PNG). | -- |
| `GET /health` | Health check. Returns server status, uptime, and subsystem checks. | -- |
| `GET /api/runs` | List all runs with pagination. | `limit` (max 200, default 50), `offset` (default 0), `sort` (`-updated` or `updated`) |
| `GET /api/run` | Get detailed data for a single run. | `id` (required) -- the run ID |
| `GET /api/run/{id}/export` | Export run data as JSON or CSV. | `format` (`json` or `csv`, default `json`) |
| `GET /api/live/{id}` | Live tmux capture for a running agent. | -- |
| `GET /api/agent/detect` | Detect agent configuration in `/app/target`. | -- |

### POST endpoints

| Path | Description | Body |
|---|---|---|
| `POST /api/run/start` | Start a new benchmark run. | `{"run_id": "...", "model": "...", "workers": 8, "agent_type": "custom\|default\|kira"}` |
| `POST /api/agent/configure` | Write a new `rebench-agent.json` to `/app/target`. | Full agent config object |
| `POST /api/run/{id}/cancel` | Cancel a running agent process. | -- |

### DELETE endpoints

| Path | Description |
|---|---|
| `DELETE /api/run/{id}` | Move a run to `.trash/` (soft delete). |

### Response format

All API responses include a `status` field:
- `"ok"` -- request succeeded.
- `"not_found"` -- resource does not exist (HTTP 404).
- `"invalid_run_id"` -- run ID fails regex validation (HTTP 400).
- `"validation_error"` -- agent config validation failed (HTTP 400).
- `"internal_error"` -- unhandled server exception (HTTP 500).

### Health endpoint detail

```json
{
  "status": "ok",
  "uptime_seconds": 1234.5,
  "version": "1.0.0",
  "checks": {
    "results_writable": true,
    "tmux_available": true
  }
}
```

Returns HTTP 200 when healthy, HTTP 503 when degraded.

---

## Council Loop

The council loop is the automated analysis-to-recommendation pipeline that runs
after each benchmark cycle. It proceeds in stages:

```
Raw JSONL Results
       |
       v
  [rebench_council.py]
  Score & rank failures
  Build focus groups
  Generate council prompt
       |
       v
  [dmux_top_dispatch.py]
  Find target tmux pane
  Paste council prompt
       |
       v
  [Top Pane Agent]
  Deliberates on failures
  Writes council_plan.json
       |
       v
  [Harvest]
  Poll for DMUX_COUNCIL_DONE marker
  Read council plan
       |
       v
  [Implementation Dispatch]
  Generate implementation prompt
  Paste to implementation pane
```

**Council modes:**
- `auto` -- Full pipeline: analyze, dispatch, harvest, implement.
- `manual` -- Generate artifacts only; user dispatches manually.
- `analysis` -- Generate artifacts only; no dispatch or harvest.

---

## Directory Structure

```
rebench-studio-docker/
+-- Dockerfile                      # Container image definition
+-- docker-compose.yml              # Service configuration
+-- start.sh                        # Container entrypoint script
+-- start-studio.sh                 # Host-side launch script
+-- .env                            # API keys and feature flags
+-- .dockerignore                   # Build exclusions
+-- my-agent-code/                  # Your agent code (mounted at /app/target)
|   +-- rebench-agent.json          # Agent configuration
|   +-- agent.py                    # Agent entry point
|   +-- requirements.txt            # Agent dependencies
+-- results/                        # Run output (mounted at /app/results)
|   +-- <run-id>/                   # One directory per run
|       +-- rebench_v2_autonomous_summary.json
|       +-- agent_output.jsonl
|       +-- agent_stdout.log
|       +-- agent_stderr.log
|       +-- rebench/
|           +-- council/
|               +-- council_prompt.md
|               +-- council_packets.jsonl
|               +-- council_focus.json
|               +-- council_plan.json
|               +-- council_schema.json
+-- src/
|   +-- backend/
|   |   +-- rebench_ui_server.py    # HTTP server
|   |   +-- run_agent.py            # Custom agent runner
|   |   +-- run_rebench_v2_autonomous.py  # Benchmark orchestrator
|   |   +-- rebench_council.py      # Council artifact builder
|   |   +-- dmux_top_dispatch.py    # Tmux pane dispatch
|   |   +-- dmux_max_layout.sh      # Tmux session layout
|   |   +-- scaffold.py             # Agent scaffolding CLI
|   +-- ui/
|       +-- index.html              # Web UI page
|       +-- app.js                  # Application logic
|       +-- styles.css              # Styles
+-- agent_templates/                # Scaffold templates
|   +-- basic/                      # Minimal agent template
|   +-- llm-based/                  # Claude API agent template
+-- docs/                           # Documentation
|   +-- getting-started.md
|   +-- agent-api-reference.md
|   +-- architecture.md
|   +-- troubleshooting.md
+-- examples/
    +-- mini-agent/                 # Working example agent
```

---

## Data Flow Summary

1. **User** clicks "New Run" in the browser UI.
2. **Browser** sends `POST /api/run/start` to the UI server.
3. **UI Server** creates the run directory and spawns the agent runner.
4. **Agent Runner** loads the agent config, runs install if needed, then
   launches the agent subprocess.
5. **Agent** executes tasks and writes JSONL to `{output_jsonl}`.
6. **Agent Runner** writes `rebench_v2_autonomous_summary.json` on completion.
7. **Browser** polls `GET /api/runs` and `GET /api/run?id=X` to display
   updates.
8. If council mode is enabled, the orchestrator generates council artifacts
   and dispatches to a tmux pane for deliberation.
