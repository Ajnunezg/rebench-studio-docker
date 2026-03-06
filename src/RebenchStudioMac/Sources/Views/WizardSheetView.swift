import SwiftUI

enum WizardStep: Int, CaseIterable {
    case choose = 1, setup, launch
}

enum AgentTypeChoice: String {
    case `default` = "default"
    case custom = "custom"
}

enum ScanStatus: Equatable {
    case idle, scanning
    case success(String)
    case error(String)
}

struct ScannedFile: Identifiable, Equatable {
    let id = UUID()
    let name: String
    let isEntryPoint: Bool
    let isConfig: Bool
}

struct WizardSheetView: View {
    @Bindable var viewModel: AppViewModel
    @Environment(\.dismiss) var dismiss

    @State private var currentStep: WizardStep = .choose
    @State private var agentType: AgentTypeChoice = .default
    @State private var entryPoint = ""
    @State private var installCommand = ""
    @State private var argsTemplate = ""
    @State private var scanStatus: ScanStatus = .idle
    @State private var scannedFiles: [ScannedFile] = []
    @State private var runId = ""
    @State private var model = "o3-mini"
    @State private var workers = "8"

    var body: some View {
        VStack(spacing: 0) {
            // Step indicator
            HStack(spacing: 0) {
                ForEach(WizardStep.allCases, id: \.rawValue) { step in
                    if step != .choose {
                        Rectangle()
                            .fill(step.rawValue <= currentStep.rawValue ? Color.blue.opacity(0.5) : Color.white.opacity(0.15))
                            .frame(height: 2)
                            .frame(maxWidth: 40)
                            .accessibilityHidden(true)
                    }

                    stepCircle(for: step)
                }
            }
            .padding(.top, 24)
            .padding(.bottom, 16)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Step \(currentStep.rawValue) of \(WizardStep.allCases.count)")
            .accessibilityValue(stepName(for: currentStep))

            Divider()
                .opacity(0.3)

            // Step content
            Group {
                switch currentStep {
                case .choose:
                    WizardStep1View(
                        onPickDefault: {
                            agentType = .default
                            runId = generateRunId()
                            withAnimation(.easeInOut(duration: 0.3)) {
                                currentStep = .launch
                            }
                        },
                        onPickCustom: {
                            agentType = .custom
                            withAnimation(.easeInOut(duration: 0.3)) {
                                currentStep = .setup
                            }
                        }
                    )
                case .setup:
                    WizardStep2View(
                        viewModel: viewModel,
                        entryPoint: $entryPoint,
                        installCommand: $installCommand,
                        argsTemplate: $argsTemplate,
                        scanStatus: $scanStatus,
                        scannedFiles: $scannedFiles,
                        onBack: {
                            withAnimation(.easeInOut(duration: 0.3)) {
                                currentStep = .choose
                            }
                        },
                        onContinue: {
                            runId = generateRunId()
                            withAnimation(.easeInOut(duration: 0.3)) {
                                currentStep = .launch
                            }
                        }
                    )
                case .launch:
                    WizardStep3View(
                        viewModel: viewModel,
                        runId: $runId,
                        model: $model,
                        workers: $workers,
                        agentType: agentType,
                        entryPoint: entryPoint,
                        installCommand: installCommand,
                        argsTemplate: argsTemplate,
                        onBack: {
                            withAnimation(.easeInOut(duration: 0.3)) {
                                currentStep = agentType == .custom ? .setup : .choose
                            }
                        },
                        onLaunch: { launchRun() }
                    )
                }
            }
            .transition(.asymmetric(
                insertion: .move(edge: .trailing),
                removal: .move(edge: .leading)
            ))

            Spacer(minLength: 0)

            // Cancel
            HStack {
                Button("Cancel") { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Spacer()
            }
            .padding(20)
        }
        .frame(width: 540)
        .background(
            ZStack {
                Color.black.opacity(0.4)
                Rectangle().fill(.regularMaterial)
            }
        )
    }

    @ViewBuilder
    private func stepCircle(for step: WizardStep) -> some View {
        let isCompleted = step.rawValue < currentStep.rawValue
        let isActive = step == currentStep

        ZStack {
            if isCompleted {
                Circle()
                    .fill(Color.green.opacity(0.2))
                    .frame(width: 24, height: 24)
                Image(systemName: "checkmark")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(.green)
            } else if isActive {
                Circle()
                    .fill(
                        LinearGradient(
                            colors: [.blue, .blue.opacity(0.7)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .frame(width: 24, height: 24)
                    .shadow(color: .blue.opacity(0.4), radius: 6)
                Text("\(step.rawValue)")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(.white)
            } else {
                Circle()
                    .fill(Color.white.opacity(0.15))
                    .frame(width: 24, height: 24)
                Text("\(step.rawValue)")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(.secondary)
            }
        }
        .accessibilityHidden(true)
    }

    private func stepName(for step: WizardStep) -> String {
        switch step {
        case .choose: return "Choose agent type"
        case .setup: return "Configure agent"
        case .launch: return "Configure and launch"
        }
    }

    private func generateRunId() -> String {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        return "run-\(formatter.string(from: Date()))"
    }

    private func launchRun() {
        let workersInt = Int(workers) ?? 8
        if agentType == .custom {
            viewModel.agentConfig = AgentConfig(
                name: "Custom Agent",
                entryPoint: entryPoint,
                installCommand: installCommand.isEmpty ? nil : installCommand,
                model: model,
                argsTemplate: argsTemplate.isEmpty ? nil : argsTemplate
            )
        }
        Task {
            await viewModel.startRun(
                id: runId,
                model: model,
                workers: workersInt,
                agentType: agentType.rawValue
            )
        }
    }
}
