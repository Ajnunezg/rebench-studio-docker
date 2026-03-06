# Week 4: Accessibility, Polish & Advanced Features

6 agents working in parallel. Each agent owns a distinct domain.

---

## Agent 1: Frontend Full Accessibility Pass

**Focus:** Complete WCAG AA compliance across the web UI

**Files to modify:**
- `src/ui/index.html`
- `src/ui/app.js`
- `src/ui/styles.css`

**Tasks:**

1. **Focus management in modals** (app.js)
   - On modal open: move focus to first focusable element (heading or input)
   - Implement focus trap: Tab cycles within modal, not behind it
   - On modal close: return focus to the element that triggered it
   - Applies to: launch modal, shortcuts help, schedule modal, compare mode

2. **Full keyboard navigation for run list** (app.js)
   - Arrow Up/Down moves focus indicator through list
   - Home/End jump to first/last run
   - Enter selects focused run
   - Maintain scroll position (focused item always visible via `scrollIntoView`)
   - Visual focus ring distinct from selection highlight

3. **Screen reader announcements** (app.js, index.html)
   - Add `aria-live="polite"` region for status updates
   - Announce: "Run loaded", "Export complete", "N runs found"
   - Announce comparison results: "Comparing run A with run B"
   - Use `role="alert"` for error toasts
   - Use `role="status"` for info toasts

4. **Form validation feedback** (app.js, index.html)
   - Add `aria-invalid="true"` on invalid fields
   - Add `aria-describedby` pointing to error message `<span>`
   - Error messages: "Run ID is required", "Workers must be 1-64"
   - Announce errors to screen readers via live region

5. **Semantic HTML audit** (index.html)
   - Replace generic `<div>` wrappers with `<section>`, `<nav>`, `<main>`, `<header>`
   - Add `<h1>` for app title, `<h2>` for panel headings (currently visual-only)
   - Ensure heading hierarchy is logical (no skipped levels)
   - Add `lang="en"` to `<html>` tag

6. **High contrast mode support** (styles.css)
   - Add `@media (prefers-contrast: more)` overrides
   - Increase border visibility on glassmorphism panels
   - Ensure all text meets 7:1 ratio in high contrast
   - Remove transparency effects that reduce readability

7. **Reduced motion support** (styles.css)
   - Add `@media (prefers-reduced-motion: reduce)` block
   - Disable all CSS transitions and animations
   - Replace animated status dots with static indicators
   - Keep functionality intact, only remove motion

**Acceptance criteria:**
- axe DevTools reports zero critical/serious violations
- Full task completion possible using only keyboard (no mouse)
- VoiceOver on macOS can navigate and operate all features
- High contrast mode readable on all panels
- Reduced motion disables all animations

---

## Agent 2: Frontend Notification System & Settings Panel

**Focus:** Desktop notifications, toast improvements, and user settings

**Files to modify:**
- `src/ui/app.js`
- `src/ui/index.html` (add settings modal markup)
- `src/ui/styles.css` (add settings styles)

**Tasks:**

1. **Desktop notification system** (app.js)
   - Request `Notification.permission` on first interaction (not page load)
   - Notify on: run completed, run failed, new run detected
   - Notification content: "Run [id] completed - 62% pass rate (155/250)"
   - Click notification: focus browser tab, select that run
   - Respect user preference (can disable in settings)
   - Only notify for status transitions (not repeated polling)

2. **Improve toast system** (app.js)
   - Add toast queue (max 3 visible, stack from bottom)
   - Add toast types: success (green), error (red), warning (amber), info (blue)
   - Auto-dismiss after configurable duration (default 5s, errors 8s)
   - Add close button on each toast
   - Add `role="alert"` for error toasts, `role="status"` for info

3. **Create settings panel** (app.js, index.html)
   - Gear icon in toolbar opens settings modal
   - Settings stored in `localStorage`:
     - Polling interval: 2s / 5s / 10s / 30s (dropdown)
     - Desktop notifications: on/off toggle
     - Theme: dark only for now (placeholder for future)
     - Terminal lines: 100 / 250 / 500 / 1000
     - Auto-refresh run list: on/off
     - Default model: dropdown matching launch modal
     - Default workers: number input
   - "Save" and "Reset to defaults" buttons
   - Settings apply immediately on save (no page reload)

4. **Apply settings to app behavior** (app.js)
   - Polling interval: update `setInterval` duration
   - Auto-refresh: toggle automatic run list refresh
   - Default model/workers: pre-fill launch modal
   - Terminal lines: adjust dmux excerpt request

5. **Add unread indicator for new runs** (app.js, styles.css)
   - Track last-seen run timestamp in localStorage
   - Show blue dot on runs newer than last-seen
   - Clear dots when run is viewed
   - Show count badge on sidebar header: "Runs (3 new)"

**Acceptance criteria:**
- Desktop notification appears when run completes (if permission granted)
- Settings persist across page reloads
- Changing polling interval takes effect immediately
- Toast queue displays max 3, auto-dismisses correctly
- New run indicator clears on click

---

## Agent 3: Backend CI/CD Integration & GitHub Actions

**Focus:** GitHub Actions workflow and CI hooks

**Files to create:**
- `.github/workflows/docker-build-test.yml`
- `.github/workflows/rebench-benchmark.yml`
- `scripts/ci-health-check.sh`
- `scripts/run-benchmark-ci.sh`
- `docs/ci-cd-integration.md`

**Tasks:**

1. **Create Docker build/test workflow** (`.github/workflows/docker-build-test.yml`)
   ```yaml
   name: Build & Test
   on: [push, pull_request]
   jobs:
     build:
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@v4
         - name: Build Docker image
           run: docker build -t rebench:test .
         - name: Start container
           run: docker compose up -d
         - name: Wait for healthy
           run: ./scripts/ci-health-check.sh
         - name: Test API endpoints
           run: |
             curl -fsS http://localhost:8765/health
             curl -fsS http://localhost:8765/api/runs
         - name: Cleanup
           if: always()
           run: docker compose down
   ```

2. **Create benchmark workflow** (`.github/workflows/rebench-benchmark.yml`)
   - Triggered manually (`workflow_dispatch`) or on schedule
   - Accepts inputs: model, suite, workers
   - Runs benchmark inside container
   - Uploads results as artifact
   - Posts summary comment on PR (if PR-triggered)

3. **Create health check script** (`scripts/ci-health-check.sh`)
   - Poll `/health` endpoint every 2s for up to 60s
   - Exit 0 on success, exit 1 on timeout
   - Print progress dots while waiting

4. **Create benchmark CI script** (`scripts/run-benchmark-ci.sh`)
   - Accept args: `--model`, `--suite`, `--workers`, `--timeout`
   - Start run via API, poll for completion
   - Extract pass rate from results
   - Exit with non-zero if pass rate below threshold (from `--min-pass-rate`)
   - Print formatted summary table

5. **Document CI/CD integration** (`docs/ci-cd-integration.md`)
   - How to set up GitHub Actions
   - Required secrets (API keys)
   - Customizing benchmark triggers
   - Interpreting CI results
   - Setting regression thresholds

**Acceptance criteria:**
- Push to repo triggers Docker build + basic API test
- Health check script reliably detects container readiness
- Benchmark CI script exits non-zero on regression
- Documentation covers setup from scratch

---

## Agent 4: Backend WebSocket Live Streaming

**Focus:** Replace polling with WebSocket for real-time updates

**Files to modify:**
- `src/backend/rebench_ui_server.py`
- `src/ui/app.js`

**Tasks:**

1. **Add WebSocket server** to `rebench_ui_server.py`
   - Use Python `websockets` library (add to Dockerfile pip install)
   - Run WebSocket server on separate port (8766) in background thread
   - Endpoint: `ws://localhost:8766/ws/live/{run_id}`
   - On connect: send current state immediately
   - Push updates every 2 seconds (server-driven, not client-polled)
   - Handle client disconnect gracefully
   - Support multiple concurrent clients per run

2. **Add event broadcasting system**
   - Event types: `run_started`, `run_completed`, `run_failed`, `live_update`, `runs_changed`
   - `runs_changed`: broadcast when run list changes (new run, deleted run)
   - `live_update`: broadcast dmux capture + metrics for subscribed run
   - Use simple pub/sub with set of connected clients

3. **Update frontend to use WebSocket** (app.js)
   - Connect WebSocket when run is selected
   - Disconnect previous WebSocket when switching runs
   - On `live_update` message: update dmux stream + metrics (replacing polling)
   - On `runs_changed`: refresh run list
   - Fallback to HTTP polling if WebSocket fails to connect
   - Auto-reconnect with exponential backoff (1s, 2s, 4s, max 30s)

4. **Add connection status indicator**
   - Show WebSocket connection state in status bar
   - States: "Live" (green, connected), "Reconnecting..." (amber), "Polling" (gray, fallback)
   - Update `#globalStatusText` with connection method

5. **Expose WebSocket port** in Docker
   - Add port 8766 to Dockerfile EXPOSE
   - Add to docker-compose ports: `"127.0.0.1:8766:8766"`

**Acceptance criteria:**
- Live updates arrive within 2 seconds (no manual refresh)
- Multiple browser tabs receive independent updates
- WebSocket disconnect triggers automatic reconnect
- Falls back to polling if WebSocket unavailable
- Status indicator shows connection method accurately

---

## Agent 5: macOS App Dynamic Type, VoiceOver & Full Accessibility

**Focus:** Complete accessibility compliance for macOS app

**Files to modify:**
- `src/RebenchStudioMac/Sources/Views/ContentView.swift`
- `src/RebenchStudioMac/Sources/Views/SidebarView.swift`
- `src/RebenchStudioMac/Sources/Views/RunDetailView.swift`
- `src/RebenchStudioMac/Sources/Views/LaunchSheetView.swift`
- `src/RebenchStudioMac/Sources/Views/GlassPanel.swift`
- `src/RebenchStudioMac/Sources/Views/OnboardingView.swift`
- `src/RebenchStudioMac/Sources/Views/WizardSheetView.swift`
- `src/RebenchStudioMac/Sources/Views/WizardStep1View.swift`
- `src/RebenchStudioMac/Sources/Views/WizardStep2View.swift`
- `src/RebenchStudioMac/Sources/Views/WizardStep3View.swift`

**Tasks:**

1. **Replace hardcoded font sizes with semantic fonts**
   - Change all `.font(.system(size: N))` to semantic equivalents:
     - Size 10-11 -> `.caption` or `.caption2`
     - Size 12-13 -> `.footnote` or `.subheadline`
     - Size 14-16 -> `.body`
     - Size 18-20 -> `.title3`
     - Size 22-28 -> `.title2` or `.title`
     - Size 30+ -> `.largeTitle`
   - Keep `.monospaced` where used for terminal/code output

2. **Add VoiceOver labels to all views**
   - SidebarView: `accessibilityLabel` on each run row with: run ID, status, pass rate
   - RunDetailView: label each metric card, focus group, packet
   - LaunchSheetView: label all form fields, buttons, step indicators
   - WizardSteps: descriptive labels for file picker, config fields
   - GlassPanel: `accessibilityElement(children: .contain)` to group content

3. **Add accessibility traits**
   - Buttons: `.accessibilityAddTraits(.isButton)`
   - Headers: `.accessibilityAddTraits(.isHeader)` on section titles
   - Status indicators: `.accessibilityValue()` for current state
   - Progress: `.accessibilityValue("\(passRate)% pass rate")`

4. **Ensure keyboard navigation**
   - All interactive elements focusable via Tab
   - Focus ring visible on all focusable elements
   - Logical tab order (sidebar -> detail -> actions)
   - Escape closes sheets/modals

5. **Add accessibility descriptions for visual-only elements**
   - Provider badges: "Anthropic model" or "OpenAI model"
   - Status dots: "Running" / "Completed" / "Failed"
   - Color-coded metrics: include value in label, not just color
   - AmbientBackgroundView: mark as `accessibilityHidden(true)` (decorative)

**Acceptance criteria:**
- VoiceOver can navigate entire app and read all content
- Dynamic Type: increasing system font size scales all text proportionally
- All decorative elements hidden from accessibility tree
- Keyboard-only navigation possible for all workflows
- No accessibility audit warnings in Xcode

---

## Agent 6: Reproducibility & Multi-Model Support

**Focus:** Version pinning, seed management, and multi-provider model support

**Files to create:**
- `src/backend/reproducibility.py`
- `docs/reproducibility.md`

**Files to modify:**
- `src/backend/run_agent.py`
- `src/backend/run_rebench_v2_autonomous.py`
- `src/backend/rebench_ui_server.py` (add reproducibility endpoints)
- `my-agent-code/kira/terminus_kira/terminus_kira.py` (multi-model support)

**Tasks:**

1. **Create `reproducibility.py` module**
   - Capture environment snapshot at run start:
     - Python version, platform, architecture
     - Installed packages with versions (`pip freeze` output)
     - Agent commit SHA (if git repo detected)
     - Rebench Studio version
     - Docker image hash
     - Environment variables (names only, not values)
     - Timestamp, timezone
   - Save as `{run_root}/environment_snapshot.json`
   - Add comparison function: diff two snapshots, flag differences

2. **Add snapshot to run start flow** in `run_agent.py`
   - Call `capture_snapshot()` before agent execution
   - Save snapshot file in run directory
   - Include in run summary metadata

3. **Add `/api/run/{id}/snapshot` endpoint**
   - Returns environment snapshot JSON
   - Include in export payloads

4. **Add seed management** to `run_rebench_v2_autonomous.py`
   - Accept `--seed` CLI argument
   - If provided, use for task ordering randomization
   - Save seed in run metadata
   - Log seed at startup for reproducibility

5. **Improve multi-model support** in KIRA agent
   - Extract model-specific logic from `terminus_kira.py`
   - Support model prefixes: `anthropic/`, `openai/`, `google/`
   - Map to correct API client and parameters
   - Handle different response formats (Anthropic cache tokens vs OpenAI)
   - Add model capability detection (vision support, max tokens)
   - Keep backward compatible with existing `--model` flag

6. **Document reproducibility** (`docs/reproducibility.md`)
   - How to reproduce a run exactly
   - Understanding the environment snapshot
   - Seed management guide
   - Version pinning best practices
   - Comparing environments between runs

**Acceptance criteria:**
- Every run saves an environment snapshot automatically
- `--seed 42` produces same task ordering on repeated runs
- KIRA agent works with `openai/gpt-4o` model flag
- Snapshot diff highlights package version changes
- Documentation covers full reproducibility workflow
