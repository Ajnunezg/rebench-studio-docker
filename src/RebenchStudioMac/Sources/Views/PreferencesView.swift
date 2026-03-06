import SwiftUI

struct PreferencesView: View {
    var body: some View {
        TabView {
            GeneralTab()
                .tabItem {
                    Label("General", systemImage: "gear")
                }

            APIKeysTab()
                .tabItem {
                    Label("API Keys", systemImage: "key")
                }

            NotificationsTab()
                .tabItem {
                    Label("Notifications", systemImage: "bell")
                }
        }
        .frame(width: 480, height: 420)
    }
}

// MARK: - General Tab

private struct GeneralTab: View {
    @AppStorage("serverURL") private var serverURL = "http://127.0.0.1:8765"
    @AppStorage("pollingInterval") private var pollingInterval = 5.0
    @AppStorage("autoConnectOnLaunch") private var autoConnect = true

    @State private var urlInput = ""
    @State private var urlValid = true

    private let pollingOptions: [(String, Double)] = [
        ("2 seconds", 2.0),
        ("5 seconds", 5.0),
        ("10 seconds", 10.0),
        ("30 seconds", 30.0),
    ]

    var body: some View {
        Form {
            Section("Server") {
                HStack {
                    TextField("Server URL", text: $urlInput)
                        .textFieldStyle(.roundedBorder)
                        .onAppear { urlInput = serverURL }
                        .onChange(of: urlInput) { _, newValue in
                            validateAndSave(newValue)
                        }
                        .accessibilityLabel("Server URL")
                        .accessibilityValue(urlInput)
                        .accessibilityHint(urlValid ? "Current server URL" : "Invalid URL. Must start with http or https")
                    if !urlValid {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundColor(.orange)
                            .help("URL must start with http:// or https://")
                            .accessibilityLabel("Invalid URL warning")
                            .accessibilityValue("URL must start with http or https")
                    }
                }

                Picker("Polling Interval", selection: $pollingInterval) {
                    ForEach(pollingOptions, id: \.1) { option in
                        Text(option.0).tag(option.1)
                    }
                }
                .accessibilityLabel("Polling interval")
            }

            Section("Startup") {
                Toggle("Auto-connect on launch", isOn: $autoConnect)
                    .accessibilityLabel("Auto-connect on launch")
                    .accessibilityValue(autoConnect ? "Enabled" : "Disabled")
            }
        }
        .formStyle(.grouped)
        .padding()
    }

    private func validateAndSave(_ url: String) {
        guard let parsed = URL(string: url),
              let scheme = parsed.scheme?.lowercased(),
              (scheme == "http" || scheme == "https"),
              parsed.host != nil else {
            urlValid = false
            return
        }
        urlValid = true
        serverURL = url.hasSuffix("/") ? String(url.dropLast()) : url
        Task {
            await RebenchAPIClient.shared.updateBaseURL(serverURL)
        }
    }
}

// MARK: - API Keys Tab

private struct APIKeysTab: View {
    @State private var keys: [APIKeyInfo] = []
    @State private var inputs: [String: String] = [:]
    @State private var isLoading = true
    @State private var isSaving = false
    @State private var statusMessage = ""
    @State private var statusIsError = false

    private let primaryKeys = [
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
    ]

    var body: some View {
        Form {
            Section {
                if isLoading {
                    ProgressView("Loading keys...")
                        .frame(maxWidth: .infinity, alignment: .center)
                } else {
                    ForEach(displayKeys, id: \.name) { key in
                        HStack(spacing: 10) {
                            Circle()
                                .fill(key.configured ? Color.green : Color.gray.opacity(0.3))
                                .frame(width: 8, height: 8)
                                .accessibilityLabel(key.configured ? "Configured" : "Not set")

                            Text(key.name)
                                .font(.system(.body, design: .monospaced))
                                .frame(width: 180, alignment: .leading)
                                .lineLimit(1)

                            SecureField(
                                key.configured ? key.maskedValue : "sk-...",
                                text: binding(for: key.name)
                            )
                            .textFieldStyle(.roundedBorder)
                            .accessibilityLabel("\(key.name) value")
                        }
                    }
                }
            } header: {
                Text("API Keys")
            } footer: {
                Text("Keys are stored in your .env file and passed to agent containers. Changes take effect for newly launched runs.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            if !statusMessage.isEmpty {
                Section {
                    Label(statusMessage, systemImage: statusIsError ? "exclamationmark.triangle" : "checkmark.circle")
                        .foregroundStyle(statusIsError ? .red : .green)
                        .font(.callout)
                }
            }

            Section {
                HStack {
                    Spacer()
                    Button("Save Keys") {
                        Task { await saveKeys() }
                    }
                    .disabled(isSaving || inputs.values.allSatisfy({ $0.isEmpty }))
                    .keyboardShortcut(.return, modifiers: .command)
                }
            }
        }
        .formStyle(.grouped)
        .padding()
        .task { await loadKeys() }
    }

    private var displayKeys: [APIKeyInfo] {
        if keys.isEmpty {
            return primaryKeys.map { APIKeyInfo(name: $0, configured: false, maskedValue: "") }
        }
        return keys
    }

    private func binding(for name: String) -> Binding<String> {
        Binding(
            get: { inputs[name, default: ""] },
            set: { inputs[name] = $0 }
        )
    }

    private func loadKeys() async {
        isLoading = true
        defer { isLoading = false }
        do {
            let response = try await RebenchAPIClient.shared.fetchAPIKeys()
            keys = response.keys
        } catch {
            statusMessage = "Could not load keys: \(error.localizedDescription)"
            statusIsError = true
        }
    }

    private func saveKeys() async {
        let toSave = inputs.filter { !$0.value.isEmpty }
        guard !toSave.isEmpty else { return }
        isSaving = true
        defer { isSaving = false }
        do {
            let response = try await RebenchAPIClient.shared.saveAPIKeys(toSave)
            keys = response.keys
            inputs = [:]
            statusMessage = "Keys saved successfully."
            statusIsError = false
        } catch {
            statusMessage = "Failed to save: \(error.localizedDescription)"
            statusIsError = true
        }
    }
}

// MARK: - Notifications Tab

private struct NotificationsTab: View {
    @AppStorage("notificationsEnabled") private var notificationsEnabled = false
    @AppStorage("notifyOnComplete") private var notifyOnComplete = true
    @AppStorage("notifyOnFailed") private var notifyOnFailed = true
    @AppStorage("notifyOnStarted") private var notifyOnStarted = false

    var body: some View {
        Form {
            Section("Notifications") {
                Toggle("Enable notifications", isOn: $notificationsEnabled)
                    .accessibilityLabel("Enable notifications")
                    .accessibilityValue(notificationsEnabled ? "Enabled" : "Disabled")

                if notificationsEnabled {
                    Toggle("Run completed", isOn: $notifyOnComplete)
                        .accessibilityLabel("Notify when run completes")
                        .accessibilityValue(notifyOnComplete ? "Enabled" : "Disabled")
                    Toggle("Run failed", isOn: $notifyOnFailed)
                        .accessibilityLabel("Notify when run fails")
                        .accessibilityValue(notifyOnFailed ? "Enabled" : "Disabled")
                    Toggle("Run started", isOn: $notifyOnStarted)
                        .accessibilityLabel("Notify when run starts")
                        .accessibilityValue(notifyOnStarted ? "Enabled" : "Disabled")
                }
            }
        }
        .formStyle(.grouped)
        .padding()
    }
}

#Preview {
    PreferencesView()
}
