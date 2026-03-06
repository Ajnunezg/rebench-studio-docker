import SwiftUI

struct WizardStep3View: View {
    @Bindable var viewModel: AppViewModel
    @Binding var runId: String
    @Binding var model: String
    @Binding var workers: String
    let agentType: AgentTypeChoice
    let entryPoint: String
    let installCommand: String
    let argsTemplate: String
    let onBack: () -> Void
    let onLaunch: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                VStack(spacing: 8) {
                    Text("Configure & launch")
                        .font(.title3.weight(.bold))
                        .frame(maxWidth: .infinity)
                        .accessibilityAddTraits(.isHeader)

                    Text(agentType == .custom
                         ? "Review your agent setup and start the run."
                         : "Set run parameters for the Default Harness.")
                        .font(.body)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity)
                }
                .padding(.top, 24)

                VStack(alignment: .leading, spacing: 16) {
                    fieldRow(label: "Run ID") {
                        TextField("run-20260305-120000", text: $runId)
                            .textFieldStyle(.roundedBorder)
                            .accessibilityLabel("Run ID")
                    }

                    fieldRow(label: "Model") {
                        Picker("Model", selection: $model) {
                            Text("o3-mini").tag("o3-mini")
                            Text("Claude Opus 4.6").tag("claude-opus-4-6")
                            Text("Claude Sonnet 4.6").tag("claude-sonnet-4-6")
                        }
                        .labelsHidden()
                        .pickerStyle(.menu)
                        .accessibilityLabel("Model selection")
                    }

                    fieldRow(label: "Workers") {
                        TextField("8", text: $workers)
                            .textFieldStyle(.roundedBorder)
                            .frame(width: 80)
                            .accessibilityLabel("Number of workers")
                    }
                }

                // Review card for custom agent
                if agentType == .custom {
                    GlassPanel(title: "Agent Summary") {
                        VStack(alignment: .leading, spacing: 12) {
                            summaryRow(label: "Name", value: "Custom Agent")
                            summaryRow(label: "Entry Point", value: entryPoint, mono: true)
                            if !installCommand.isEmpty {
                                summaryRow(label: "Install", value: installCommand, mono: true)
                            }
                            if !argsTemplate.isEmpty {
                                summaryRow(label: "Args", value: argsTemplate, mono: true)
                            }
                        }
                        .padding(16)
                    }
                }

                // Nav buttons
                HStack {
                    Button("Back") { onBack() }
                        .accessibilityLabel("Go back to previous step")
                    Spacer()
                    Button {
                        onLaunch()
                    } label: {
                        Label("Start Run", systemImage: "play.fill")
                    }
                    .buttonStyle(.borderedProminent)
                    .keyboardShortcut(.defaultAction)
                    .disabled(runId.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityLabel("Start benchmarking run")
                    .accessibilityHint(runId.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Requires a Run ID to start" : "Launches the run with the current configuration")
                }
                .padding(.top, 8)
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 24)
        }
    }

    private func fieldRow<Content: View>(label: String, @ViewBuilder content: () -> Content) -> some View {
        HStack {
            Text(label)
                .font(.subheadline.weight(.medium))
                .frame(width: 70, alignment: .trailing)
                .foregroundStyle(.secondary)
            content()
        }
    }

    private func summaryRow(label: String, value: String, mono: Bool = false) -> some View {
        HStack(alignment: .top) {
            Text(label)
                .font(.footnote)
                .foregroundStyle(.tertiary)
                .frame(width: 80, alignment: .trailing)
            Text(value)
                .font(mono ? .system(.subheadline, design: .monospaced) : .subheadline)
                .foregroundStyle(.primary)
                .textSelection(.enabled)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(label): \(value)")
    }
}
