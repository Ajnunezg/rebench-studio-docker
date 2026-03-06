# Agent Plan 08 — macOS Live Sparkline Dashboard

**Priority:** 8 / 10
**Investigator:** CI #8 — The Swift Sentinel
**Estimated Complexity:** High
**Files to Create:** `src/RebenchStudioMac/Sources/Views/ActiveRunsRibbon.swift`, `src/RebenchStudioMac/Sources/Models/RunStatus.swift`
**Files to Modify:** `src/RebenchStudioMac/Sources/Network/RebenchAPIClient.swift`, `src/RebenchStudioMac/Sources/ViewModels/AppViewModel.swift`, `src/RebenchStudioMac/Sources/Views/ContentView.swift`, `src/RebenchStudioMac/Sources/Views/SidebarView.swift`, `src/RebenchStudioMac/Sources/Views/RunDetailView.swift`, `src/RebenchStudioMac/Sources/Views/MenuBarView.swift`, `src/RebenchStudioMac/Sources/Models/APIModels.swift`, `src/RebenchStudioMac/Sources/Views/PreferencesView.swift`

---

## Mission

Add a collapsible "Active Runs" ribbon showing real-time sparklines for in-progress runs, fix thread safety issues and dead code, and bridge the feature gap between web and native. Make the macOS app a true command center for watching multiple agents race.

---

## Context & Motivation

### Bugs Found by CI #8
1. **RebenchAPIClient not thread-safe** — mutable `_baseURL` read from multiple threads
2. **Run ID not URL-encoded** in `fetchRunDetail`
3. **`nonisolated(unsafe)` data race** — deinit races with main-actor methods
4. **"Notify on started" wired in UI but never implemented**
5. **MenuBarView icon identical** for connected/disconnected states
6. **`errorMessage` set but never displayed** — no error UI
7. **`LaunchSheetView` is dead code**
8. **`AnyCodableValue` drops arrays/objects**

### Feature Gaps
- No delete/trash capability
- No export (JSON/CSV)
- No run comparison mode
- Status-to-color mapping duplicated across 4 views

---

## Implementation Plan

### Step 1: Fix Thread Safety — Convert `RebenchAPIClient` to Actor

**In `src/RebenchStudioMac/Sources/Network/RebenchAPIClient.swift`:**

```swift
// BEFORE: class RebenchAPIClient { ... mutable _baseURL ... }
// AFTER:
actor RebenchAPIClient {
    static let shared = RebenchAPIClient()

    private var _baseURL: URL

    var baseURL: URL { _baseURL }

    func updateBaseURL(_ newURL: URL) {
        _baseURL = newURL
    }

    // All fetch methods become naturally isolated
    func fetchRuns() async throws -> [Run] { ... }
    func fetchRunDetail(id: String) async throws -> RunDetail { ... }
    // etc.
}
```

Update all call sites to use `await RebenchAPIClient.shared.fetchRuns()`.

### Step 2: Fix URL Encoding

**In `RebenchAPIClient.swift`, fix `fetchRunDetail()`:**

```swift
// BEFORE:
// let url = baseURL.appendingPathComponent("/api/run?id=\(id)")

// AFTER:
func fetchRunDetail(id: String) async throws -> RunDetail {
    var components = URLComponents(url: baseURL.appendingPathComponent("api/run"), resolvingAgainstBaseURL: false)!
    components.queryItems = [URLQueryItem(name: "id", value: id)]
    guard let url = components.url else {
        throw URLError(.badURL)
    }
    let (data, _) = try await URLSession.shared.data(from: url)
    return try JSONDecoder().decode(RunDetail.self, from: data)
}
```

### Step 3: Create Canonical `RunStatus` Enum

**New file: `src/RebenchStudioMac/Sources/Models/RunStatus.swift`:**

```swift
import SwiftUI

enum RunStatus: String, CaseIterable {
    case running = "running"
    case inProgress = "in_progress"
    case completed = "completed"
    case failed = "failed"
    case cancelled = "cancelled"
    case unknown = "unknown"

    init(from string: String) {
        self = RunStatus(rawValue: string.lowercased()) ?? .unknown
    }

    var color: Color {
        switch self {
        case .running, .inProgress: return .blue
        case .completed: return .green
        case .failed: return .red
        case .cancelled: return .orange
        case .unknown: return .gray
        }
    }

    var icon: String {
        switch self {
        case .running, .inProgress: return "play.circle.fill"
        case .completed: return "checkmark.circle.fill"
        case .failed: return "xmark.circle.fill"
        case .cancelled: return "stop.circle.fill"
        case .unknown: return "questionmark.circle"
        }
    }

    var label: String {
        switch self {
        case .running: return "Running"
        case .inProgress: return "In Progress"
        case .completed: return "Completed"
        case .failed: return "Failed"
        case .cancelled: return "Cancelled"
        case .unknown: return "Unknown"
        }
    }

    var isActive: Bool {
        self == .running || self == .inProgress
    }
}
```

Replace all 4 duplicated status-mapping locations with this enum:
- `SidebarView.swift` — `StatusBadge`
- `RunDetailView.swift` — status color logic
- `MenuBarView.swift` — status color logic
- `AppViewModel.swift` — notification status check

### Step 4: Fix `nonisolated(unsafe)` Race Condition

**In `src/RebenchStudioMac/Sources/ViewModels/AppViewModel.swift`:**

```swift
// BEFORE:
// nonisolated(unsafe) private var pollingTask: Task<Void, Never>?
// nonisolated(unsafe) private var healthCheckTask: Task<Void, Never>?

// AFTER: Use a cleanup method instead of relying on deinit
@Observable @MainActor
class AppViewModel {
    private var pollingTask: Task<Void, Never>?
    private var healthCheckTask: Task<Void, Never>?

    func cleanup() {
        pollingTask?.cancel()
        pollingTask = nil
        healthCheckTask?.cancel()
        healthCheckTask = nil
    }

    // Remove deinit entirely — call cleanup() from the view's onDisappear
}
```

In `ContentView.swift`:
```swift
.onDisappear {
    viewModel.cleanup()
}
```

### Step 5: Implement "Notify on Started"

**In `AppViewModel.swift`, fix `sendRunNotification()`:**

```swift
func sendRunNotification(run: Run) {
    let status = RunStatus(from: run.status)

    // Check preferences
    let defaults = UserDefaults.standard
    switch status {
    case .running, .inProgress:
        guard defaults.bool(forKey: "notifyOnStarted") else { return }
    case .completed:
        guard defaults.bool(forKey: "notifyOnCompleted") else { return }
    case .failed:
        guard defaults.bool(forKey: "notifyOnFailed") else { return }
    default:
        return
    }

    let content = UNMutableNotificationContent()
    content.title = "Rebench Studio"
    content.body = "\(run.name ?? run.id) — \(status.label)"
    content.sound = .default

    let request = UNNotificationRequest(
        identifier: "run-\(run.id)-\(status.rawValue)",
        content: content,
        trigger: nil
    )
    UNUserNotificationCenter.current().add(request)
}
```

### Step 6: Fix MenuBarView Icon

**In `src/RebenchStudioMac/Sources/Views/MenuBarView.swift`:**

```swift
// BEFORE:
// Image(systemName: viewModel.isConnected ? "circle.fill" : "circle.fill")

// AFTER:
Image(systemName: viewModel.isConnected ? "circle.fill" : "circle")
    .foregroundStyle(viewModel.isConnected ? .green : .red)
```

### Step 7: Add Error Display

**In `ContentView.swift`, add error banner:**

```swift
var body: some View {
    NavigationSplitView {
        SidebarView(viewModel: viewModel)
    } detail: {
        VStack(spacing: 0) {
            // Error banner
            if let error = viewModel.errorMessage {
                HStack {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .foregroundStyle(.orange)
                    Text(error)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Spacer()
                    Button("Dismiss") {
                        viewModel.errorMessage = nil
                    }
                    .buttonStyle(.plain)
                    .font(.caption)
                }
                .padding(8)
                .background(.orange.opacity(0.1))
            }

            // Active Runs Ribbon (new)
            ActiveRunsRibbon(viewModel: viewModel)

            // Existing detail content
            RunDetailView(viewModel: viewModel)
        }
    }
}
```

### Step 8: Create Active Runs Sparkline Ribbon

**New file: `src/RebenchStudioMac/Sources/Views/ActiveRunsRibbon.swift`:**

```swift
import SwiftUI

struct ActiveRunsRibbon: View {
    let viewModel: AppViewModel

    private var activeRuns: [Run] {
        viewModel.runs.filter { RunStatus(from: $0.status).isActive }
    }

    var body: some View {
        if !activeRuns.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 12) {
                    ForEach(activeRuns, id: \.id) { run in
                        ActiveRunCard(run: run, viewModel: viewModel)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
            }
            .background(.ultraThinMaterial)
        }
    }
}

struct ActiveRunCard: View {
    let run: Run
    let viewModel: AppViewModel

    var body: some View {
        Button {
            viewModel.selectedRunId = run.id
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    // Pulse indicator
                    Circle()
                        .fill(.green)
                        .frame(width: 6, height: 6)
                        .modifier(PulseModifier())

                    Text(run.name ?? run.id)
                        .font(.caption.weight(.medium))
                        .lineLimit(1)
                }

                // Mini sparkline showing task completion progress
                if let heartbeat = run.heartbeat {
                    HStack(spacing: 4) {
                        Text("\(heartbeat.tasksCompleted ?? 0) tasks")
                            .font(.caption2)
                            .foregroundStyle(.secondary)

                        Text(formatDuration(heartbeat.elapsedS))
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }

                    // Warning badge if issues detected
                    if let warnings = heartbeat.warnings, !warnings.isEmpty {
                        Text(warnings.first ?? "")
                            .font(.caption2)
                            .foregroundStyle(.orange)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(.orange.opacity(0.15), in: RoundedRectangle(cornerRadius: 4))
                    }
                }

                // Mini progress bar
                if let total = run.totalTasks, total > 0, let completed = run.heartbeat?.tasksCompleted {
                    ProgressView(value: Double(completed), total: Double(total))
                        .tint(.green)
                }
            }
            .padding(10)
            .frame(width: 180)
            .background(.background.opacity(0.6), in: RoundedRectangle(cornerRadius: 8))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .strokeBorder(.quaternary)
            )
        }
        .buttonStyle(.plain)
    }
}

struct PulseModifier: ViewModifier {
    @State private var isAnimating = false

    func body(content: Content) -> some View {
        content
            .opacity(isAnimating ? 1 : 0.3)
            .animation(
                .easeInOut(duration: 1.5).repeatForever(autoreverses: true),
                value: isAnimating
            )
            .onAppear { isAnimating = true }
    }
}
```

### Step 9: Delete Dead Code

**Delete:** `src/RebenchStudioMac/Sources/Views/LaunchSheetView.swift`

This file is never referenced and duplicates WizardSheetView functionality (CI #8 finding 7).

### Step 10: Fix `AnyCodableValue` to Handle Arrays/Objects

**In `src/RebenchStudioMac/Sources/Models/APIModels.swift`:**

```swift
enum AnyCodableValue: Codable {
    case string(String)
    case int(Int)
    case double(Double)
    case bool(Bool)
    case array([AnyCodableValue])        // NEW
    case dictionary([String: AnyCodableValue])  // NEW
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let v = try? container.decode(String.self) { self = .string(v) }
        else if let v = try? container.decode(Int.self) { self = .int(v) }
        else if let v = try? container.decode(Double.self) { self = .double(v) }
        else if let v = try? container.decode(Bool.self) { self = .bool(v) }
        else if let v = try? container.decode([AnyCodableValue].self) { self = .array(v) }
        else if let v = try? container.decode([String: AnyCodableValue].self) { self = .dictionary(v) }
        else if container.decodeNil() { self = .null }
        else { self = .null }
    }

    // encode(to:) — mirror the above
}
```

### Step 11: Fix Deprecated API

**In `MenuBarView.swift`, replace deprecated `activate(ignoringOtherApps:)`:**

```swift
// BEFORE:
// NSApplication.shared.activate(ignoringOtherApps: true)

// AFTER:
NSApplication.shared.activate()
```

### Step 12: Add Heartbeat to API Models

**In `src/RebenchStudioMac/Sources/Models/APIModels.swift`:**

```swift
struct Heartbeat: Codable {
    let alive: Bool
    let elapsedS: Double
    let phase: String
    let pid: Int
    let warnings: [String]?
    let tasksCompleted: Int?
    let timestamp: String

    enum CodingKeys: String, CodingKey {
        case alive, phase, pid, warnings, timestamp
        case elapsedS = "elapsed_s"
        case tasksCompleted = "tasks_completed"
    }
}

// Add to Run model:
struct Run: Codable, Identifiable {
    // ... existing fields ...
    var heartbeat: Heartbeat?
    var totalTasks: Int?
}
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #8, #1 | RebenchAPIClient not thread-safe | Convert to `actor` |
| CI #8, #2 | Run ID not URL-encoded | Use `URLComponents` |
| CI #8, #4 | `nonisolated(unsafe)` race | `cleanup()` method |
| CI #8, #5 | "Notify on started" never implemented | Implement in `sendRunNotification` |
| CI #8, #7 | LaunchSheetView dead code | Delete file |
| CI #8, #10 | Status mapping duplicated 4x | `RunStatus` enum |
| CI #8, #13 | Deprecated `activate(ignoringOtherApps:)` | Use `NSApp.activate()` |
| CI #8, #14 | Menu bar icon same for both states | Different SF Symbols |
| CI #8, #15 | `errorMessage` never displayed | Error banner in ContentView |
| CI #8, #21 | AnyCodableValue drops arrays/objects | Handle in decoder |

---

## Success Criteria

- [ ] Active runs show a ribbon with sparklines at the top of the detail pane
- [ ] Pulse animation on active run cards (respects reduced motion)
- [ ] Warning badges show early-detected issues
- [ ] RebenchAPIClient compiles as an `actor` with no data races
- [ ] MenuBarView shows different icons for connected/disconnected
- [ ] Error messages display in a dismissible banner
- [ ] "Notify on started" preference works end-to-end
- [ ] Zero compiler warnings about deprecated APIs
