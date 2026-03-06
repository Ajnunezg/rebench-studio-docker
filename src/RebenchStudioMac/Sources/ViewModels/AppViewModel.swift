import Foundation
import SwiftUI
import Observation
import UserNotifications

@Observable
@MainActor
class AppViewModel {
    var runs: [RunSummary] = []
    var selectedRunId: String? {
        didSet {
            if let id = selectedRunId {
                // Persist last selected run
                UserDefaults.standard.set(id, forKey: "lastSelectedRunId")
                Task {
                    await fetchRunDetail(id: id)
                }
            } else {
                currentRunDetail = nil
                liveStream = nil
                stopPolling()
            }
        }
    }

    var currentRunDetail: RunDetail?
    var liveStream: LiveStreamResponse?
    var showLaunchSheet = false
    var isLoading = false
    var errorMessage: String?
    var agentDetection: AgentDetectionResponse?
    var agentConfig: AgentConfig?
    var isConnected = false

    private let apiClient = RebenchAPIClient.shared
    private var pollingTask: Task<Void, Never>?
    private var healthCheckTask: Task<Void, Never>?

    // Track previous run statuses for notification detection
    private var previousRunStatuses: [String: String] = [:]

    /// Clean up background tasks. Call from onDisappear.
    func cleanup() {
        pollingTask?.cancel()
        pollingTask = nil
        healthCheckTask?.cancel()
        healthCheckTask = nil
    }

    /// Computed property: the last 5 runs for menu bar display
    var recentRuns: [RunSummary] {
        Array(runs.prefix(5))
    }

    /// Computed property: number of currently running runs
    var activeRunCount: Int {
        runs.filter { RunStatus(from: $0.status).isActive }.count
    }

    /// Active runs for the ribbon
    var activeRuns: [RunSummary] {
        runs.filter { RunStatus(from: $0.status).isActive }
    }

    /// Pass rate string for a run (uses rawTotalRows / rawFailedRows if available on RunSummary)
    func passRateLabel(for run: RunSummary) -> String? {
        guard let total = run.rawTotalRows, total > 0 else { return nil }
        let failed = run.rawFailedRows ?? 0
        let passed = total - failed
        let rate = Double(passed) / Double(total) * 100.0
        return String(format: "%.0f%%", rate)
    }

    /// Start periodic health checks for connection status
    func startHealthCheck() {
        stopHealthCheck()
        healthCheckTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                do {
                    _ = try await self.apiClient.fetchRuns()
                    self.isConnected = true
                } catch {
                    self.isConnected = false
                }
                try? await Task.sleep(nanoseconds: 10_000_000_000) // 10 seconds
            }
        }
    }

    func stopHealthCheck() {
        healthCheckTask?.cancel()
        healthCheckTask = nil
    }

    func fetchRuns() async {
        isLoading = true
        do {
            let newRuns = try await apiClient.fetchRuns()

            // Detect status changes for notifications
            if UserDefaults.standard.bool(forKey: "notificationsEnabled") {
                for run in newRuns {
                    let oldStatus = previousRunStatuses[run.runId]
                    let newStatus = run.status
                    if let old = oldStatus, old != newStatus {
                        let oldRunStatus = RunStatus(from: old)
                        let newRunStatus = RunStatus(from: newStatus)

                        // Notify on started: transition to active state
                        if !oldRunStatus.isActive && newRunStatus.isActive {
                            sendRunNotification(runId: run.runId, status: newStatus)
                        }

                        // Notify on completed/failed: transition from active to terminal
                        if oldRunStatus.isActive && (newRunStatus == .completed || newRunStatus == .failed) {
                            sendRunNotification(runId: run.runId, status: newStatus)
                        }
                    }
                }
            }

            // Update status cache
            for run in newRuns {
                previousRunStatuses[run.runId] = run.status
            }

            runs = newRuns
            errorMessage = nil
            isConnected = true
        } catch {
            errorMessage = "Failed to fetch runs: \(error.localizedDescription)"
            isConnected = false
        }
        isLoading = false
    }

    func fetchRunDetail(id: String) async {
        isLoading = true
        do {
            currentRunDetail = try await apiClient.fetchRunDetail(id: id)
            errorMessage = nil
            startPolling(id: id)
        } catch {
            errorMessage = "Failed to load run details."
        }
        isLoading = false
    }

    func startRun(id: String, model: String, workers: Int, agentType: String = "default") async {
        do {
            if agentType == "custom", let config = agentConfig {
                _ = try await apiClient.configureAgent(config: config)
            }
            try await apiClient.startRun(runId: id, model: model, workers: workers, agentType: agentType)
            showLaunchSheet = false
            await fetchRuns()
            selectedRunId = id
        } catch {
            errorMessage = "Failed to start run: \(error.localizedDescription)"
        }
    }

    func detectAgent() async {
        do {
            agentDetection = try await apiClient.detectAgent()
            if let config = agentDetection?.config {
                agentConfig = config
            }
        } catch {
            errorMessage = "Agent detection failed: \(error.localizedDescription)"
        }
    }

    func configureAgent(config: AgentConfig) async {
        do {
            _ = try await apiClient.configureAgent(config: config)
            agentConfig = config
        } catch {
            errorMessage = "Agent configuration failed: \(error.localizedDescription)"
        }
    }

    func restoreLastSelectedRun() {
        if let lastId = UserDefaults.standard.string(forKey: "lastSelectedRunId") {
            if runs.contains(where: { $0.runId == lastId }) {
                selectedRunId = lastId
            }
        }
    }

    func dismissError() {
        errorMessage = nil
    }

    // MARK: - Notifications

    func requestNotificationPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { granted, _ in
            if granted {
                UserDefaults.standard.set(true, forKey: "notificationsEnabled")
            }
        }
    }

    private func sendRunNotification(runId: String, status: String) {
        let notifyComplete = UserDefaults.standard.bool(forKey: "notifyOnComplete")
        let notifyFailed = UserDefaults.standard.bool(forKey: "notifyOnFailed")
        let notifyStarted = UserDefaults.standard.bool(forKey: "notifyOnStarted")

        let runStatus = RunStatus(from: status)

        if runStatus == .completed && !notifyComplete { return }
        if runStatus == .failed && !notifyFailed { return }
        if runStatus.isActive && !notifyStarted { return }

        let content = UNMutableNotificationContent()
        switch runStatus {
        case .completed:
            content.title = "Run Completed"
            content.body = "Run \(runId) has completed."
        case .failed:
            content.title = "Run Failed"
            content.body = "Run \(runId) has failed."
        case .running, .inProgress:
            content.title = "Run Started"
            content.body = "Run \(runId) is now running."
        default:
            content.title = "Run Status Changed"
            content.body = "Run \(runId) status: \(runStatus.label)."
        }
        content.sound = .default
        content.categoryIdentifier = "RUN_STATUS"
        content.userInfo = ["runId": runId]

        let request = UNNotificationRequest(
            identifier: "run-\(runId)-\(status)",
            content: content,
            trigger: nil
        )
        UNUserNotificationCenter.current().add(request)
    }

    // MARK: - Polling

    private func startPolling(id: String) {
        stopPolling()
        let pollingInterval = UserDefaults.standard.double(forKey: "pollingInterval")
        let interval = pollingInterval > 0 ? pollingInterval : 5.0
        let nanoseconds = UInt64(interval * 1_000_000_000)

        pollingTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                do {
                    let stream = try await self.apiClient.fetchLiveStream(id: id)
                    self.liveStream = stream
                } catch {
                    print("Polling error: \(error)")
                }

                try? await Task.sleep(nanoseconds: nanoseconds)
            }
        }
    }

    func stopPolling() {
        pollingTask?.cancel()
        pollingTask = nil
    }
}
