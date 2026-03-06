import SwiftUI

struct WizardStep2View: View {
    @Bindable var viewModel: AppViewModel
    @Binding var entryPoint: String
    @Binding var installCommand: String
    @Binding var argsTemplate: String
    @Binding var scanStatus: ScanStatus
    @Binding var scannedFiles: [ScannedFile]
    let onBack: () -> Void
    let onContinue: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                VStack(spacing: 8) {
                    Text("Configure your agent")
                        .font(.title3.weight(.bold))
                        .frame(maxWidth: .infinity)
                        .accessibilityAddTraits(.isHeader)

                    Text("Scan your agent directory to auto-detect configuration.")
                        .font(.body)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity)
                }
                .padding(.top, 24)

                // Scan button
                Button {
                    performScan()
                } label: {
                    HStack {
                        Image(systemName: "magnifyingglass")
                        Text("Scan my-agent-code/")
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                }
                .buttonStyle(.plain)
                .background(
                    RoundedRectangle(cornerRadius: 10)
                        .strokeBorder(style: StrokeStyle(lineWidth: 1, dash: [6, 3]))
                        .foregroundStyle(.secondary)
                )
                .disabled(scanStatus == .scanning)
                .accessibilityLabel("Scan agent directory")
                .accessibilityHint("Scans the my-agent-code directory for agent configuration files")

                // Scan status
                switch scanStatus {
                case .scanning:
                    HStack {
                        ProgressView()
                            .controlSize(.small)
                        Text("Scanning...")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                case .success(let msg):
                    Text(msg)
                        .font(.caption)
                        .foregroundStyle(.green)
                case .error(let msg):
                    Text(msg)
                        .font(.caption)
                        .foregroundStyle(.red)
                case .idle:
                    EmptyView()
                }

                // File tree
                if !scannedFiles.isEmpty {
                    GlassPanel {
                        VStack(alignment: .leading, spacing: 0) {
                            HStack(spacing: 6) {
                                Image(systemName: "folder.fill")
                                    .foregroundStyle(.secondary)
                                    .accessibilityHidden(true)
                                Text("my-agent-code/")
                                    .font(.subheadline.weight(.medium))
                                    .foregroundStyle(.secondary)
                            }
                            .padding(.horizontal, 16)
                            .padding(.vertical, 10)
                            .accessibilityElement(children: .combine)
                            .accessibilityLabel("Agent directory: my-agent-code")
                            .accessibilityAddTraits(.isHeader)

                            ForEach(scannedFiles) { file in
                                HStack(spacing: 6) {
                                    Image(systemName: "doc.text")
                                        .font(.caption)
                                        .foregroundStyle(fileColor(for: file))
                                        .accessibilityHidden(true)
                                    Text(file.name)
                                        .font(.system(.subheadline, design: .monospaced))
                                        .foregroundStyle(fileColor(for: file))
                                }
                                .padding(.horizontal, 24)
                                .padding(.vertical, 4)
                                .accessibilityLabel("\(file.name)\(file.isEntryPoint ? ", entry point" : "")\(file.isConfig ? ", configuration file" : "")")
                            }
                            .padding(.bottom, 8)
                        }
                    }
                }

                // Config fields (after successful scan)
                if case .success = scanStatus {
                    VStack(alignment: .leading, spacing: 16) {
                        fieldGroup(
                            label: "Entry Point",
                            hint: "Required. The command to run your agent.",
                            text: $entryPoint,
                            placeholder: "python3 -m my_agent"
                        )

                        fieldGroup(
                            label: "Install Command",
                            hint: "Optional. Run before the agent starts.",
                            text: $installCommand,
                            placeholder: "pip install -e ."
                        )

                        fieldGroup(
                            label: "Args Template",
                            hint: "Optional. Use {model} and {workers} as placeholders.",
                            text: $argsTemplate,
                            placeholder: "--model {model} --workers {workers}"
                        )
                    }
                }

                // Nav buttons
                HStack {
                    Button("Back") { onBack() }
                        .accessibilityLabel("Go back to agent type selection")
                    Spacer()
                    Button("Continue") { onContinue() }
                        .buttonStyle(.borderedProminent)
                        .disabled(entryPoint.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        .accessibilityLabel("Continue to launch configuration")
                        .accessibilityHint(entryPoint.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Requires an entry point to continue" : "")
                }
                .padding(.top, 8)
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 24)
        }
    }

    private func fieldGroup(label: String, hint: String, text: Binding<String>, placeholder: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.subheadline.weight(.medium))
            Text(hint)
                .font(.caption)
                .foregroundStyle(.tertiary)
            TextField(placeholder, text: text)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel(label)
                .accessibilityHint(hint)
        }
    }

    private func fileColor(for file: ScannedFile) -> Color {
        if file.isEntryPoint { return .green }
        if file.isConfig { return .blue }
        return .secondary
    }

    private func performScan() {
        scanStatus = .scanning
        Task {
            await viewModel.detectAgent()

            if let detection = viewModel.agentDetection {
                var files: [ScannedFile] = []

                if let fileNames = detection.detected?.files {
                    for name in fileNames {
                        let isEntry = detection.detected?.candidateEntryPoints?.contains(name) ?? false
                        let isConfig = name.hasSuffix(".json") || name.hasSuffix(".yaml") || name.hasSuffix(".yml") || name.hasSuffix(".toml")
                        files.append(ScannedFile(name: name, isEntryPoint: isEntry, isConfig: isConfig))
                    }
                }

                scannedFiles = files

                if let config = detection.config {
                    entryPoint = config.entryPoint
                    installCommand = config.installCommand ?? ""
                    argsTemplate = config.argsTemplate ?? ""
                    scanStatus = .success("Configuration detected automatically.")
                } else if let det = detection.detected {
                    if let ep = det.candidateEntryPoints?.first, entryPoint.isEmpty {
                        entryPoint = ep
                    }
                    if let ic = det.suggestedInstallCommand, installCommand.isEmpty {
                        installCommand = ic
                    }
                    scanStatus = .success("Found \(files.count) file(s). Review the fields below.")
                } else {
                    scanStatus = .error("No agent files detected in my-agent-code/.")
                }
            } else if let err = viewModel.errorMessage {
                scanStatus = .error(err)
            } else {
                scanStatus = .error("Detection failed.")
            }
        }
    }
}
