import SwiftUI

struct SidebarView: View {
    @Bindable var viewModel: AppViewModel

    var body: some View {
        List(selection: $viewModel.selectedRunId) {
            ForEach(viewModel.runs) { run in
                NavigationLink(value: run.id) {
                    SidebarRowView(run: run, passRate: viewModel.passRateLabel(for: run))
                }
                .accessibilityLabel(accessibilityDescription(for: run))
                .accessibilityAddTraits(.isButton)
            }
        }
        .listStyle(.sidebar)
        .scrollContentBackground(.hidden)
        .background(
            Rectangle()
                .fill(.ultraThinMaterial)
                .ignoresSafeArea()
        )
        .accessibilityLabel("Runs sidebar")
    }

    private func accessibilityDescription(for run: RunSummary) -> String {
        let status = RunStatus(from: run.status)
        var parts = ["Run \(run.runId)", "status \(status.label)", "model \(run.model)"]
        if let rate = viewModel.passRateLabel(for: run) {
            parts.append("pass rate \(rate)")
        }
        if let agent = run.agentName {
            parts.append("agent \(agent)")
        }
        return parts.joined(separator: ", ")
    }
}

struct SidebarRowView: View {
    let run: RunSummary
    var passRate: String?

    private var runStatus: RunStatus {
        RunStatus(from: run.status)
    }

    var body: some View {
        HStack {
            ProviderBadge(provider: run.provider)
                .overlay(alignment: .topTrailing) {
                    if runStatus.isActive {
                        PulsingDot()
                            .offset(x: 4, y: -4)
                    }
                }

            VStack(alignment: .leading, spacing: 2) {
                Text(run.runId)
                    .font(.subheadline)
                    .fontWeight(.medium)
                    .lineLimit(1)
                    .truncationMode(.tail)

                HStack(spacing: 4) {
                    Text(run.model)
                        .font(.caption2)
                        .foregroundStyle(.secondary)

                    if let rate = passRate {
                        Text(rate)
                            .font(.caption2)
                            .fontWeight(.medium)
                            .foregroundStyle(.green)
                            .accessibilityLabel("Pass rate \(rate)")
                    }
                }
            }

            Spacer()

            StatusBadge(status: run.status)
                .accessibilityLabel("Status: \(runStatus.label)")
        }
        .padding(.vertical, 4)
    }
}

// MARK: - Pulsing Dot for Active Runs

struct PulsingDot: View {
    @State private var isPulsing = false

    var body: some View {
        ZStack {
            Circle()
                .fill(Color.green.opacity(0.3))
                .frame(width: 12, height: 12)
                .scaleEffect(isPulsing ? 1.4 : 0.8)
                .opacity(isPulsing ? 0.0 : 0.6)

            Circle()
                .fill(Color.green)
                .frame(width: 6, height: 6)
                .shadow(color: .green.opacity(0.6), radius: 3)
        }
        .onAppear {
            withAnimation(
                .easeInOut(duration: 1.2)
                .repeatForever(autoreverses: false)
            ) {
                isPulsing = true
            }
        }
        .accessibilityHidden(true)
    }
}

// MARK: - Status Badge

struct StatusBadge: View {
    let status: String

    private var runStatus: RunStatus {
        RunStatus(from: status)
    }

    var body: some View {
        HStack(spacing: 3) {
            Image(systemName: runStatus.icon)
                .font(.caption2)
            Text(runStatus.label)
                .font(.caption2)
        }
        .foregroundStyle(runStatus.color.opacity(0.9))
        .padding(.horizontal, 6)
        .padding(.vertical, 2)
        .background(runStatus.color.opacity(0.1))
        .clipShape(Capsule())
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Status: \(runStatus.label)")
        .accessibilityValue(runStatus.label)
    }
}

struct ProviderBadge: View {
    let provider: String

    private var providerDescription: String {
        switch provider {
        case "openai": return "OpenAI model"
        case "anthropic": return "Anthropic model"
        default: return "\(provider) model"
        }
    }

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 6)
                .fill(Color.white.opacity(0.1))
                .frame(width: 28, height: 28)
                .overlay(
                    RoundedRectangle(cornerRadius: 6)
                        .stroke(Color.white.opacity(0.05), lineWidth: 1)
                )

            // Simplified provider icons
            if provider == "openai" {
                Image(systemName: "circle.grid.cross")
                    .font(.subheadline)
                    .foregroundStyle(.white)
            } else if provider == "anthropic" {
                Image(systemName: "triangle")
                    .font(.subheadline)
                    .foregroundStyle(.white)
            } else {
                Image(systemName: "cpu")
                    .font(.subheadline)
                    .foregroundStyle(.white)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(providerDescription)
    }
}
