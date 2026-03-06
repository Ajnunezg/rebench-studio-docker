import SwiftUI

struct MenuBarView: View {
    var viewModel: AppViewModel

    var body: some View {
        // Connection status
        HStack(spacing: 6) {
            Image(systemName: viewModel.isConnected ? "circle.fill" : "circle")
                .font(.caption2)
                .foregroundColor(viewModel.isConnected ? .green : .red)
                .accessibilityHidden(true)
            Text(viewModel.isConnected ? "Connected" : "Disconnected")
                .font(.subheadline)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Server status: \(viewModel.isConnected ? "Connected" : "Disconnected")")

        // Server URL (truncated)
        Text(truncatedServerURL)
            .font(.caption)
            .foregroundStyle(.secondary)

        Divider()

        // Active runs indicator
        if viewModel.activeRunCount > 0 {
            Label(
                "\(viewModel.activeRunCount) active run\(viewModel.activeRunCount == 1 ? "" : "s")",
                systemImage: "bolt.fill"
            )
            .font(.subheadline)
        }

        // Recent runs
        if !viewModel.recentRuns.isEmpty {
            Section("Recent Runs") {
                ForEach(viewModel.recentRuns) { run in
                    Button {
                        openMainWindowAndSelect(run: run)
                    } label: {
                        HStack {
                            statusIcon(for: run.status)
                            Text(run.runId)
                                .lineLimit(1)
                                .truncationMode(.middle)
                            Spacer()
                            if let rate = viewModel.passRateLabel(for: run) {
                                Text(rate)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Text(RunStatus(from: run.status).label)
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                        }
                    }
                }
            }
        } else {
            Text("No runs available")
                .font(.caption)
                .foregroundStyle(.secondary)
        }

        Divider()

        // Actions
        Button("New Run...") {
            openMainWindowAndNewRun()
        }
        .keyboardShortcut("n")

        Button("Refresh") {
            Task {
                await viewModel.fetchRuns()
            }
        }
        .keyboardShortcut("r")

        Button("Open Rebench Studio") {
            bringMainWindowToFront()
        }

        Divider()

        Button("Quit Rebench Studio") {
            NSApplication.shared.terminate(nil)
        }
        .keyboardShortcut("q")
    }

    // MARK: - Helpers

    private var truncatedServerURL: String {
        // Access baseURL asynchronously would be needed for actor,
        // but for menu bar display we read from UserDefaults directly
        let url = UserDefaults.standard.string(forKey: "serverURL") ?? "http://127.0.0.1:8765"
        if url.count > 40 {
            return String(url.prefix(37)) + "..."
        }
        return url
    }

    @ViewBuilder
    private func statusIcon(for status: String) -> some View {
        let runStatus = RunStatus(from: status)
        Image(systemName: runStatus.icon)
            .font(.caption2)
            .foregroundColor(runStatus.color)
            .accessibilityLabel(runStatus.label)
    }

    private func bringMainWindowToFront() {
        NSApplication.shared.activate()
        if let window = NSApplication.shared.windows.first(where: {
            $0.frameAutosaveName == "RebenchStudioMainWindow" || $0.title.contains("Rebench")
        }) {
            window.makeKeyAndOrderFront(nil)
        } else {
            // Fall back to activating any window
            NSApplication.shared.windows.first?.makeKeyAndOrderFront(nil)
        }
    }

    private func openMainWindowAndSelect(run: RunSummary) {
        bringMainWindowToFront()
        viewModel.selectedRunId = run.id
    }

    private func openMainWindowAndNewRun() {
        bringMainWindowToFront()
        viewModel.showLaunchSheet = true
    }
}
