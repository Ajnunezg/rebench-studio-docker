# Week 2: Stability & UX Improvements

6 agents working in parallel. Each agent owns a non-overlapping set of files/features.

---

## Agent 1: Backend API Enhancements

**Focus:** Add missing REST endpoints, caching, and health check

**Files to modify:**
- `src/backend/rebench_ui_server.py`

**Tasks:**

1. **Add `/health` endpoint**
   - Returns JSON: `{"status": "ok", "uptime_seconds": N, "version": "1.0.0"}`
   - Include checks: results directory writable, tmux available
   - Return 503 if any check fails

2. **Add run enumeration caching** (lines 216-234)
   - Cache `_enumerate_runs()` result with 15-second TTL
   - Invalidate on POST to `/api/run/start`
   - Use simple timestamp + cached list pattern (no external deps)

3. **Add `DELETE /api/run/{id}` endpoint**
   - Validate run_id with existing safety checks
   - Move run directory to `.trash/` rather than permanent delete
   - Return 200 with `{"status": "deleted", "run_id": "..."}`
   - Return 404 if run doesn't exist

4. **Add `/api/run/{id}/export` endpoint**
   - Accept `?format=json` (default) or `?format=csv`
   - JSON: return full run detail payload
   - CSV: flatten metrics into rows with headers
   - Set `Content-Disposition: attachment` header

5. **Add pagination to `/api/runs`**
   - Accept `?limit=50&offset=0&sort=-updated` query params
   - Default limit 50, max 200
   - Return `{"runs": [...], "total": N, "limit": 50, "offset": 0}`

**Acceptance criteria:**
- `/health` returns 200 when healthy, 503 when degraded
- Repeated `/api/runs` calls within 15s don't re-scan filesystem
- Delete moves to trash, export downloads file
- Pagination returns correct slices

---

## Agent 2: Backend Logging & Observability

**Focus:** Replace silent logging with structured output

**Files to modify:**
- `src/backend/rebench_ui_server.py` (line 369 and throughout)
- `src/backend/run_agent.py`

**Tasks:**

1. **Enable structured logging** in `rebench_ui_server.py`
   - Replace `def log_message(self, *_): return` with proper logger
   - Use Python `logging` module with JSON formatter
   - Format: `{"ts": "ISO8601", "level": "INFO", "method": "GET", "path": "/api/runs", "status": 200, "duration_ms": 12}`
   - Log all requests at INFO level
   - Log errors at ERROR level with stack trace

2. **Add request timing**
   - Record `time.monotonic()` at start of `do_GET`/`do_POST`
   - Include `duration_ms` in log entry
   - Add `X-Request-Duration-Ms` response header

3. **Add startup banner logging**
   - Log server version, bind address, results root, target directory
   - Log detected agent config (name, entry point)
   - Log environment: Python version, platform, tmux availability

4. **Add agent execution logging** in `run_agent.py`
   - Log agent start with run_id, model, workers
   - Log agent completion with exit code, duration, result count
   - Log installation step if triggered
   - Write structured logs to `{run_root}/rebench_server.log`

5. **Silence only access logs for static assets**
   - Don't log GET requests for `/ui/*` static files (too noisy)
   - Do log all `/api/*` requests

**Acceptance criteria:**
- `docker logs <container>` shows JSON-formatted request logs
- Each log line is valid JSON parseable by `jq`
- Agent start/stop events logged with context
- Static asset requests not logged

---

## Agent 3: Frontend Keyboard Shortcuts & Search

**Focus:** Power user keyboard navigation and run filtering

**Files to modify:**
- `src/ui/app.js`
- `src/ui/index.html` (add search input and help modal markup)
- `src/ui/styles.css` (search input and help modal styles)

**Tasks:**

1. **Add keyboard shortcut handler**
   - Global `keydown` listener (ignore when input/textarea focused)
   - `j` / `k` or `ArrowDown` / `ArrowUp`: select next/prev run in list
   - `Enter`: load selected run detail
   - `/`: focus search input
   - `n`: open new run modal
   - `r`: refresh run list
   - `e`: export current run (if detail loaded)
   - `Escape`: close any open modal (already works)
   - `?`: show keyboard shortcuts help overlay

2. **Add search/filter input to sidebar**
   - Add text input above run list: `<input type="search" id="runSearch" placeholder="Filter runs...">`
   - Filter runs client-side by `run_id` substring match
   - Debounce input by 200ms
   - Show "No matching runs" empty state when filter yields 0

3. **Add keyboard shortcuts help modal**
   - Minimal overlay listing all shortcuts in two columns
   - Triggered by `?` key
   - Dismissed by `Escape` or clicking outside
   - Style consistent with existing glassmorphism theme

4. **Add visual focus indicator for run list**
   - Track `state.focusedRunIndex` separate from `state.selectedRunId`
   - Highlight focused row with subtle border/outline
   - Scroll focused row into view

**Acceptance criteria:**
- j/k navigates run list with visible focus ring
- Enter on focused row loads that run
- `/` focuses search, typing filters list in real-time
- `?` shows help overlay
- All shortcuts work except when typing in input fields

---

## Agent 4: Frontend Run Comparison & Export

**Focus:** Side-by-side run comparison and data export

**Files to modify:**
- `src/ui/app.js` (new functions only, no overlap with Agent 3/5)
- `src/ui/index.html` (add comparison panel markup)
- `src/ui/styles.css` (add comparison panel styles)

**Tasks:**

1. **Add run comparison mode**
   - Add "Compare" toggle button in toolbar
   - When active, clicking a second run opens side-by-side view
   - Split `#contentArea` into two columns (CSS grid)
   - Show both runs' metrics in parallel
   - Highlight differences: green for improvements, red for regressions
   - Compare: resolved count, pass rate, total tasks, model, workers
   - Exit compare mode: click toggle again or press `Escape`

2. **Add comparison diff summary**
   - At top of comparison view: "+N improved, -M regressed, K unchanged"
   - Color-coded badges for each category

3. **Add export button to run detail**
   - Button in detail header: "Export"
   - Dropdown: JSON, CSV, Markdown
   - JSON: download full run payload as `.json` file
   - CSV: flatten metrics to rows, download as `.csv`
   - Markdown: format as readable report, copy to clipboard
   - Use Blob API + `URL.createObjectURL` for downloads

4. **Add copy-to-clipboard for terminal output**
   - Small copy button in dmux stream header
   - Copies current terminal content to clipboard
   - Shows toast "Copied to clipboard"

**Acceptance criteria:**
- Two runs visible side-by-side with highlighted diffs
- Export downloads valid JSON/CSV files
- Markdown export copies formatted text to clipboard
- Compare mode togglable without page reload

---

## Agent 5: macOS App Stability & Configuration

**Focus:** Fix critical macOS bugs, add configurable server URL, state restoration

**Files to modify:**
- `src/RebenchStudioMac/Sources/ViewModels/AppViewModel.swift`
- `src/RebenchStudioMac/Sources/Network/RebenchAPIClient.swift`
- `src/RebenchStudioMac/Sources/RebenchStudioMacApp.swift`
- `src/RebenchStudioMac/Sources/Views/AmbientBackgroundView.swift`

**Tasks:**

1. **Fix polling memory leak** in `AppViewModel.swift`
   - Add `deinit { stopPolling() }` to cancel task on dealloc
   - Use `[weak self]` pattern in polling task closure
   - Add guard: `guard let self else { return }` inside task

2. **Make server URL configurable** in `RebenchAPIClient.swift`
   - Replace hardcoded `http://127.0.0.1:8765/api` with `@AppStorage("serverURL")`
   - Default to `http://127.0.0.1:8765`
   - Add URL validation (must start with http/https, valid host)
   - Add `func updateBaseURL(_ url: String)` method

3. **Add network retry with backoff** in `RebenchAPIClient.swift`
   - Configure URLSession: `timeoutIntervalForRequest = 30`, `waitsForConnectivity = true`
   - Add retry wrapper: 3 attempts with 1s, 2s, 4s delays
   - Only retry on network errors (not 4xx/5xx)

4. **Add reduce-motion support** in `AmbientBackgroundView.swift`
   - Add `@Environment(\.accessibilityReduceMotion) var reduceMotion`
   - Skip animation when `reduceMotion == true`
   - Show static gradient instead

5. **Add basic state restoration** in `RebenchStudioMacApp.swift`
   - Save selected run ID to `@AppStorage("lastSelectedRunId")`
   - Restore on launch
   - Save/restore window frame with `NSWindow.setFrameAutosaveName`

**Acceptance criteria:**
- No network activity after closing app window
- Server URL changeable (persists across launches)
- Network hiccups don't crash the app (retries automatically)
- Animation respects system reduce-motion setting
- Last selected run re-selected on app relaunch

---

## Agent 6: macOS App Preferences & Notifications

**Focus:** Add preferences window and run completion notifications

**Files to create:**
- `src/RebenchStudioMac/Sources/Views/PreferencesView.swift`

**Files to modify:**
- `src/RebenchStudioMac/Sources/RebenchStudioMacApp.swift`
- `src/RebenchStudioMac/Sources/ViewModels/AppViewModel.swift`

**Tasks:**

1. **Create PreferencesView**
   - Tab 1 - General:
     - Server URL text field (bound to `@AppStorage("serverURL")`)
     - Polling interval picker: 2s, 5s, 10s, 30s (bound to `@AppStorage("pollingInterval")`)
     - Auto-connect on launch toggle
   - Tab 2 - Notifications:
     - Enable notifications toggle
     - Notify on: run complete, run failed, run started (checkboxes)
   - Use `TabView` with `.tabViewStyle(.automatic)`
   - Standard macOS preferences window size

2. **Register preferences window** in `RebenchStudioMacApp.swift`
   - Add `Settings { PreferencesView() }` scene
   - Cmd+, opens preferences (automatic with Settings scene)

3. **Add run completion notifications** in `AppViewModel.swift`
   - Request notification permission on first launch
   - In polling loop, detect status changes (running -> completed, running -> failed)
   - Send `UNUserNotificationRequest` with run ID and result summary
   - Notification categories: "View Run" action button
   - Respect user's notification preference from `@AppStorage`

4. **Add keyboard shortcuts** to main app
   - Cmd+N: open new run sheet
   - Cmd+R: refresh runs
   - Cmd+,: preferences (automatic)
   - Add `.keyboardShortcut` modifiers to relevant buttons

5. **Use configurable polling interval**
   - Read `@AppStorage("pollingInterval")` (default 5.0)
   - Pass to `startPolling()` as `Task.sleep` duration
   - Update polling when preference changes

**Acceptance criteria:**
- Cmd+, opens preferences with two tabs
- Changing server URL takes effect on next poll
- Run completion triggers macOS notification banner
- Notification clicks open the app to that run
- Polling interval adjustable without restarting app
