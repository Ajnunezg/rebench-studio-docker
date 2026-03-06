# Week 3: Feature Development

6 agents working in parallel. Each agent owns a distinct feature domain.

---

## Agent 1: Getting Started Documentation & Agent Scaffolding

**Focus:** Documentation and `rebench scaffold` CLI tool

**Files to create:**
- `docs/getting-started.md`
- `docs/agent-api-reference.md`
- `docs/architecture.md`
- `docs/troubleshooting.md`
- `src/backend/scaffold.py`
- `agent_templates/basic/agent.py`
- `agent_templates/basic/rebench-agent.json`
- `agent_templates/basic/requirements.txt`
- `agent_templates/basic/README.md`
- `agent_templates/llm-based/agent.py`
- `agent_templates/llm-based/rebench-agent.json`
- `agent_templates/llm-based/requirements.txt`

**Tasks:**

1. **Write Getting Started guide** (`docs/getting-started.md`)
   - Prerequisites: Docker, API keys
   - Quick start: 5 steps to first run
   - How to write a custom agent (with code walkthrough)
   - How to interpret results
   - Common pitfalls and solutions
   - Link to API reference and architecture docs

2. **Write Agent API Reference** (`docs/agent-api-reference.md`)
   - `rebench-agent.json` schema with all fields documented
   - Placeholder reference: `{model}`, `{workers}`, `{output_jsonl}`, `{run_id}`, `{results_root}`
   - Output JSONL format: required fields, optional metadata
   - Exit code conventions
   - Environment variables available to agents
   - Timeout behavior and limits

3. **Write Architecture Overview** (`docs/architecture.md`)
   - ASCII system diagram (data flow)
   - Component descriptions with file paths
   - API endpoint reference table
   - Council loop explanation
   - Directory structure guide

4. **Write Troubleshooting FAQ** (`docs/troubleshooting.md`)
   - "Agent won't start" - check entry_point, install_command
   - "No results appearing" - check output_jsonl path format
   - "Container unhealthy" - check port, API keys, disk space
   - "Run stuck" - check timeout, tmux session
   - "Permission denied" - Docker user, volume mounts

5. **Implement `scaffold.py` CLI tool**
   - Usage: `python3 scaffold.py --template basic --name my-agent --output ./my-agent-code/`
   - Templates: `basic` (minimal JSONL writer), `llm-based` (Claude API agent)
   - Copies template files, replaces `{AGENT_NAME}` placeholders
   - Validates output directory doesn't already contain `rebench-agent.json`
   - Prints next-steps instructions after scaffolding

6. **Create agent templates**
   - `basic/`: Minimal agent that iterates tasks and writes JSONL
   - `llm-based/`: Agent using Claude API with tool use, structured output

**Acceptance criteria:**
- New user can go from zero to first run in under 10 minutes following the guide
- `python3 scaffold.py --template basic --name test-agent` creates working agent
- Scaffolded agent runs successfully in Rebench Studio
- All docs render correctly as GitHub-flavored Markdown

---

## Agent 2: Cost Tracking System

**Focus:** Track and surface API token usage and estimated costs

**Files to create:**
- `src/backend/cost_tracker.py`

**Files to modify:**
- `src/backend/rebench_ui_server.py` (add cost endpoint)
- `src/ui/app.js` (add cost metrics to detail view)
- `src/ui/index.html` (add cost section markup)
- `src/ui/styles.css` (add cost section styles)

**Tasks:**

1. **Create `cost_tracker.py` module**
   - Parse token usage from run summary JSON (`agent_metrics.usage`)
   - Pricing table for known models:
     - `claude-opus-4-6`: $15/MTok input, $75/MTok output
     - `claude-sonnet-4-6`: $3/MTok input, $15/MTok output
     - `gpt-4o`: $2.50/MTok input, $10/MTok output
     - `gpt-4o-mini`: $0.15/MTok input, $0.60/MTok output
   - Calculate: total cost, cost per task, cache savings
   - Handle missing data gracefully (return null, not error)

2. **Add `/api/run/{id}/cost` endpoint**
   - Returns: `{"total_cost": 12.45, "cost_per_task": 0.05, "input_tokens": N, "output_tokens": N, "cache_read_tokens": N, "cache_savings": 3.20, "model": "...", "currency": "USD"}`
   - Return 404 if no usage data available

3. **Add cost section to run detail view** in `app.js`
   - Fetch cost data when run is selected
   - Display in a compact card below existing metrics
   - Show: total cost, cost/task, token counts, cache savings
   - Format currency with `$` and 2 decimal places
   - Format token counts with `K`/`M` suffixes

4. **Add cost comparison in run comparison mode**
   - When two runs compared, show cost delta
   - Green if cheaper, red if more expensive
   - Show percentage change

5. **Style cost section** in `styles.css`
   - Match existing glassmorphism card style
   - Use green accent for savings, amber for costs
   - Compact layout (single row of metrics)

**Acceptance criteria:**
- Cost data displayed for runs that have usage metrics
- Graceful "No cost data" message for runs without usage
- Currency formatting correct ($12.45, not $12.4512)
- Token counts show "1.2M" not "1200000"
- Cost delta shown in comparison mode

---

## Agent 3: Leaderboard System

**Focus:** Persistent leaderboard comparing agent performance across runs

**Files to create:**
- `src/backend/leaderboard.py`

**Files to modify:**
- `src/backend/rebench_ui_server.py` (add leaderboard endpoints)
- `src/ui/app.js` (add leaderboard tab)
- `src/ui/index.html` (add leaderboard panel markup)
- `src/ui/styles.css` (add leaderboard styles)

**Tasks:**

1. **Create `leaderboard.py` module**
   - Scan all completed runs in results directory
   - Extract: agent name, model, pass rate, resolved count, total tasks, timestamp
   - Rank by pass rate (descending), then resolved count
   - Group by suite if multiple suites exist
   - Return sorted leaderboard entries
   - Cache with 60-second TTL

2. **Add leaderboard API endpoints**
   - `GET /api/leaderboard` - full leaderboard
   - Query params: `?suite=verified&limit=20&model=claude-opus-4-6`
   - Response: `{"entries": [{"rank": 1, "agent": "kira", "model": "...", "pass_rate": 0.62, "resolved": 155, "total": 250, "run_id": "...", "date": "2026-03-05"}], "total": N}`

3. **Add leaderboard UI tab**
   - New tab/view in sidebar or toolbar: "Leaderboard"
   - Table with columns: Rank, Agent, Model, Pass Rate, Resolved, Date
   - Sortable by clicking column headers
   - Click row to navigate to that run's detail view
   - Filter dropdown for suite selection

4. **Add trend indicators**
   - Compare each entry to its previous run
   - Show arrow up/down with delta
   - Highlight personal best with star/badge

5. **Style leaderboard**
   - Top 3 get gold/silver/bronze rank badges
   - Alternating row background for readability
   - Responsive table (horizontal scroll on narrow screens)
   - Match existing dark glassmorphism theme

**Acceptance criteria:**
- Leaderboard populates from existing run data automatically
- Sorting by any column works correctly
- Clicking a row navigates to that run
- Empty state shown when no runs exist
- Trend arrows show improvement/regression vs previous run

---

## Agent 4: Result Diffing & Regression Detection

**Focus:** Compare results between runs at the task level

**Files to create:**
- `src/backend/result_differ.py`

**Files to modify:**
- `src/backend/rebench_ui_server.py` (add diff endpoint)
- `src/ui/app.js` (add diff view in comparison mode)
- `src/ui/index.html` (add diff panel markup)
- `src/ui/styles.css` (add diff styles)

**Tasks:**

1. **Create `result_differ.py` module**
   - Load two runs' JSONL results
   - Match tasks by `task` field (task ID)
   - Categorize each task: `new_pass` (was fail, now pass), `new_fail` (was pass, now fail), `still_pass`, `still_fail`, `only_in_run1`, `only_in_run2`
   - Return summary: `{new_passes: N, new_fails: N, unchanged: N}`
   - Return task-level details: `[{task: "...", run1: "pass", run2: "fail", change: "regression"}]`

2. **Add diff API endpoint**
   - `GET /api/diff?run1={id}&run2={id}`
   - Returns summary and task-level diff
   - Return 404 if either run doesn't exist
   - Return 400 if same run ID for both

3. **Add regression detection**
   - Compare pass rate between two runs
   - Flag as regression if pass rate dropped by more than 2% (configurable)
   - Return `regression_detected: true/false` in diff response

4. **Add diff view in frontend comparison mode**
   - When two runs are compared, show task-level diff table
   - Color-coded rows: green = new pass, red = new fail, gray = unchanged
   - Summary bar at top: "+N passes, -M fails"
   - Filter buttons: "Show all", "Show changes only", "Show regressions only"
   - Sortable by task name or change type

5. **Style diff view**
   - Green/red backgrounds with low opacity for pass/fail rows
   - Bold text for changed tasks
   - Collapsible detail (click row to see task metadata)
   - Pill badges for change types

**Acceptance criteria:**
- Diff correctly identifies new passes and new failures
- Regression flag triggers when pass rate drops >2%
- Filter buttons work correctly (show all, changes only, regressions)
- Works with runs of different task sets (shows "only in run1/run2")
- Empty diff state when runs are identical

---

## Agent 5: macOS App Menu Bar & Notifications Polish

**Focus:** Menu bar extra for background monitoring

**Files to create:**
- `src/RebenchStudioMac/Sources/Views/MenuBarView.swift`

**Files to modify:**
- `src/RebenchStudioMac/Sources/RebenchStudioMacApp.swift`
- `src/RebenchStudioMac/Sources/ViewModels/AppViewModel.swift`
- `src/RebenchStudioMac/Sources/Views/SidebarView.swift`

**Tasks:**

1. **Create MenuBarView**
   - Show in system menu bar with SF Symbol icon (`cpu` or `gauge.open.with.lines.needle.33percent`)
   - Dropdown content:
     - Connection status (green dot = connected, red = disconnected)
     - Server URL (truncated)
     - Recent runs (last 5): name, status badge, pass rate
     - "New Run..." button -> opens main window with launch sheet
     - "Open Rebench Studio" -> brings main window to front
     - Separator + "Quit" option

2. **Register MenuBarExtra** in app scene
   ```swift
   MenuBarExtra("Rebench", systemImage: "cpu") {
       MenuBarView(viewModel: viewModel)
   }
   .menuBarExtraStyle(.menu)
   ```

3. **Add badge on sidebar for active runs**
   - Show pulsing dot next to runs with `status == "running"`
   - Use SwiftUI `overlay` with animated circle

4. **Add keyboard shortcuts to main views**
   - Cmd+N: new run (add to toolbar button)
   - Cmd+R: refresh (add to refresh button)
   - Cmd+1: focus sidebar, Cmd+2: focus detail

5. **Add VoiceOver labels** to SidebarView
   - Each run row: `accessibilityLabel("Run [id], status [status], pass rate [rate]")`
   - Navigation links: proper button traits
   - Status badges: descriptive labels

**Acceptance criteria:**
- Menu bar icon visible when app is running
- Dropdown shows connection status and recent runs
- Clicking run in menu bar opens main window to that run
- Cmd+N opens launch sheet from any context
- VoiceOver reads run information correctly

---

## Agent 6: Automated Scheduling System

**Focus:** Cron-like scheduling for recurring benchmark runs

**Files to create:**
- `src/backend/scheduler.py`
- `docs/scheduling.md`

**Files to modify:**
- `src/backend/rebench_ui_server.py` (add scheduler endpoints)
- `src/ui/app.js` (add schedule management UI)
- `src/ui/index.html` (add schedule modal markup)
- `src/ui/styles.css` (add schedule styles)

**Tasks:**

1. **Create `scheduler.py` module**
   - Simple file-based scheduler (no external deps)
   - Schedule format: JSON file at `results/.schedules.json`
   ```json
   [
     {
       "id": "uuid",
       "name": "nightly-kira",
       "agent": "kira",
       "model": "claude-opus-4-6",
       "workers": 8,
       "cron": "0 22 * * *",
       "enabled": true,
       "last_run": "2026-03-04T22:00:00Z",
       "next_run": "2026-03-05T22:00:00Z"
     }
   ]
   ```
   - Parse cron expressions (support: minute, hour, day, month, weekday)
   - Check every 60 seconds if any schedule is due
   - Trigger run start via internal function call (not HTTP)
   - Update `last_run` and `next_run` after trigger

2. **Add scheduler API endpoints**
   - `GET /api/schedules` - list all schedules
   - `POST /api/schedules` - create schedule
   - `PUT /api/schedules/{id}` - update schedule
   - `DELETE /api/schedules/{id}` - remove schedule
   - `POST /api/schedules/{id}/trigger` - manually trigger now

3. **Start scheduler thread** in server startup
   - Background daemon thread checking schedules every 60s
   - Graceful shutdown with server

4. **Add schedule management UI**
   - "Schedules" button in toolbar (calendar icon)
   - Modal listing existing schedules with enable/disable toggles
   - "New Schedule" form: name, cron expression, agent, model, workers
   - Cron helper: preset options (hourly, daily at 10pm, weekly Monday)
   - Show next run time for each schedule

5. **Document scheduling** (`docs/scheduling.md`)
   - Cron expression syntax
   - Examples for common patterns
   - How to monitor scheduled runs
   - Limitations and caveats

**Acceptance criteria:**
- Schedule persists across container restarts (file-based)
- Cron expression correctly calculates next run time
- Scheduled run appears in run list like manual runs
- Enable/disable toggle works without deleting schedule
- Manual "trigger now" works immediately
