# Week 1: Critical Fixes

6 agents working in parallel. Each agent owns a non-overlapping set of files.

---

## Agent 1: Backend Process Safety

**Focus:** Fix subprocess lifecycle and process tracking

**Files to modify:**
- `src/backend/rebench_ui_server.py` (lines 545-570)

**Tasks:**

1. **Fix orphaned subprocess leak** (lines 555-560)
   - Create a `ProcessTracker` class that stores PIDs, start times, and run IDs
   - Replace bare `subprocess.Popen()` with tracked launch
   - Redirect stdout/stderr to `{run_root}/agent_stdout.log` and `agent_stderr.log` instead of `DEVNULL`
   - Add a `/api/run/{id}/cancel` endpoint that sends SIGTERM to tracked process

2. **Add SIGTERM signal handler** (lines 603-608)
   - Register `signal.SIGTERM` and `signal.SIGINT` handlers
   - On shutdown: iterate tracked processes, send SIGTERM, wait 5s, then SIGKILL
   - Call `server.shutdown()` cleanly
   - Log shutdown events

3. **Fix Content-Length parsing crash** (line 464)
   - Wrap `int(self.headers.get("Content-Length", 0))` in try/except
   - Return 400 on malformed header

**Acceptance criteria:**
- No orphaned agent processes after container stop
- `docker stop` completes within 10s (no SIGKILL needed)
- Agent stdout/stderr captured to files
- Cancel endpoint returns 200 and kills process

---

## Agent 2: Path Traversal & Input Validation

**Focus:** Fix security vulnerabilities in path handling and input validation

**Files to modify:**
- `src/backend/rebench_ui_server.py` (lines 83-87, 274-288, 428-429)

**Tasks:**

1. **Fix path traversal symlink bypass** (lines 83-87)
   - Replace string prefix check with `Path.is_relative_to()` (Python 3.9+)
   ```python
   def _safe_run_root(results_root: Path, run_id: str) -> Path:
       run_root = (results_root / run_id).resolve()
       if not run_root.is_relative_to(results_root.resolve()):
           raise ValueError("invalid run id")
       return run_root
   ```

2. **Strengthen run_id validation** (lines 428-429)
   - Add regex whitelist: `^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$`
   - Reject before any filesystem interaction
   - Return 400 with clear error message

3. **Improve dangerous token detection** (lines 274-288)
   - Add glob patterns to blocklist: `*`, `?`, `[`, `]`, `{`, `}`
   - Add `\n`, `\r`, `\0` null byte checks
   - Consider whitelist approach for `entry_point` and `install_command` fields
   - Log blocked attempts with sanitized details

4. **Fix race condition in run creation** (lines 513-514)
   - Use atomic directory creation with `os.makedirs(run_root, exist_ok=False)` inside try/except
   - Catch `FileExistsError` instead of check-then-create

**Acceptance criteria:**
- Symlink traversal returns 403
- Run IDs with `../`, null bytes, semicolons rejected with 400
- Concurrent identical run creation returns 409 (not data corruption)
- All validation has test cases documented in comments

---

## Agent 3: Backend Council & Harness Bug Fixes

**Focus:** Fix broken code in council and improve error handling

**Files to modify:**
- `src/backend/rebench_council.py` (lines 439-451)
- `src/backend/run_rebench_v2_autonomous.py` (line 682)
- `src/backend/dmux_top_dispatch.py` (lines 185, 207-215)

**Tasks:**

1. **Fix duplicate function definition** in `rebench_council.py` (lines 440-443)
   - Remove the duplicate `build_implementation_prompt` definition
   - Verify the remaining definition has correct signature and behavior
   - Test that council packet generation works end-to-end

2. **Add timeout handling** in `run_rebench_v2_autonomous.py` (line 682)
   - Wrap `run_command()` calls with explicit `subprocess.TimeoutExpired` handling
   - Add `OSError` handling for spawn failures
   - Log failed commands with context (command, working dir, timeout value)

3. **Fix infinite loop risk** in `dmux_top_dispatch.py` (line 185)
   - Validate `timeout_seconds > 0` at function entry, raise `ValueError` if not
   - Add explicit max iteration count as safety net (e.g., `timeout_seconds * 2`)
   - Add logging for each polling iteration (at DEBUG level)

4. **Fix poll loop hang** in `dmux_top_dispatch.py` (lines 207-215)
   - Add a hard ceiling of 600 iterations to prevent infinite polling
   - Log warning when approaching ceiling

**Acceptance criteria:**
- `rebench_council.py` imports cleanly with no shadowed functions
- Subprocess timeout produces clear error message, not silent failure
- `timeout_seconds=0` raises ValueError
- No infinite loops possible in dispatch polling

---

## Agent 4: Dockerfile & Container Hardening

**Focus:** Security, health checks, and container best practices

**Files to modify:**
- `Dockerfile`
- `docker-compose.yml`

**Tasks:**

1. **Add non-root user** to Dockerfile
   ```dockerfile
   RUN groupadd -r rebench && useradd -r -g rebench -d /app rebench
   RUN chown -R rebench:rebench /app
   USER rebench
   ```
   - Ensure all file operations work as non-root
   - Verify tmux works as non-root user

2. **Add HEALTHCHECK** to Dockerfile
   ```dockerfile
   HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
       CMD curl -fsS http://localhost:8765/api/runs >/dev/null || exit 1
   ```

3. **Optimize Docker layers** for caching
   - Move `pip install` before `COPY src/` so dependency layer is cached
   - Add `.dockerignore` with: `.git`, `results/`, `*.pyc`, `__pycache__`, `.env`, `.docker-tmp/`, `src/RebenchStudioMac/`

4. **Harden docker-compose.yml**
   - Bind port to localhost only: `"127.0.0.1:8765:8765"`
   - Add resource limits: `cpus: "2"`, `memory: 4G`
   - Add log rotation: `max-size: "10m"`, `max-file: "3"`
   - Add `stop_grace_period: 30s`

5. **Fix install marker persistence** in `start.sh`
   - Change `/tmp/rebench_agent_install.ok` to `/app/results/.agent_install.ok`
   - Persists across container restarts via mounted volume

**Acceptance criteria:**
- `docker exec <container> whoami` returns `rebench`, not `root`
- `docker inspect` shows healthy status after startup
- Rebuild after code-only change uses cached dependency layer
- Port not accessible from non-localhost

---

## Agent 5: Frontend Bug Fixes

**Focus:** Fix event listener leaks, race conditions, and timer management

**Files to modify:**
- `src/ui/app.js`

**Tasks:**

1. **Fix event listener leak on artifact copy** (lines 193-196)
   - Use event delegation on `artifactTrail` container instead of per-button listeners
   - Single listener using `e.target.closest(".artifact-chip")` pattern

2. **Fix race condition in run selection** (lines 345-371)
   - Add `state.runFetchAbort` AbortController
   - Abort previous request before starting new one
   - Ignore `AbortError` in catch block

3. **Fix live timer cleanup** (lines 347-362)
   - Clear existing timer BEFORE fetch, not just on error
   - Guard new timer with `if (state.selectedRunId === runId)` after fetch resolves
   - Ensure only one timer exists at any time

4. **Add live polling diff check** (lines 321-342)
   - Store previous `dmuxStream.textContent` value
   - Only update DOM if content actually changed
   - Same for `streamStatusText`

5. **Extract magic numbers to CONFIG object** at top of file
   ```javascript
   const CONFIG = {
     LIVE_POLL_INTERVAL_MS: 5000,
     TWEAKS_DISPLAY_LIMIT: 18,
     PACKETS_DISPLAY_LIMIT: 12,
     TOAST_DURATION_MS: 5000,
   };
   ```

**Acceptance criteria:**
- Clicking 10 runs rapidly shows only the last-clicked run's data
- Only one setInterval timer active at any time
- No duplicate event listeners on artifact chips
- DOM updates only when content changes (verify in DevTools Performance tab)

---

## Agent 6: Frontend Accessibility Foundations

**Focus:** ARIA labels, keyboard navigation, focus management

**Files to modify:**
- `src/ui/index.html`
- `src/ui/styles.css` (only accessibility-related changes)

**Tasks:**

1. **Add ARIA attributes to index.html**
   - `role="dialog"` + `aria-labelledby="launchTitle"` on `#launchModal`
   - `aria-label` on all icon-only buttons (`#refreshRuns`, `#openLaunchBtn`, etc.)
   - `aria-live="polite"` + `aria-atomic="true"` on `#globalStatusText`
   - `role="list"` on `#runList`, `role="listitem"` on run row template
   - `tabindex="0"` on `#dmuxStream` (make terminal focusable)

2. **Fix form label associations**
   - Add `for="runIdInput"` to Run ID label
   - Add `for="modelSelect"` to Model label
   - Add `for="workersInput"` to Workers label
   - Add `for="entryPointInput"` to Entry Point label

3. **Improve color contrast**
   - Increase `.text-tertiary` opacity from `0.38` to `0.52` in styles.css
   - Verify WCAG AA (4.5:1 ratio) compliance on dark backgrounds

4. **Add skip-to-content link**
   - Add visually hidden link at top of body: "Skip to main content"
   - Points to `#contentArea` or equivalent main region
   - Visible on focus (CSS `.sr-only:focus` pattern)

5. **Add landmark roles**
   - `role="navigation"` on sidebar
   - `role="main"` on content area
   - `role="banner"` on header/toolbar

**Acceptance criteria:**
- Modal announced as dialog by screen readers
- All interactive elements have accessible names
- Tab order follows logical reading order
- Color contrast passes WCAG AA (test with axe DevTools)
- Skip link appears on first Tab press
