import SwiftUI

struct ActiveRunsRibbon: View {
    var viewModel: AppViewModel

    var body: some View {
        if !viewModel.activeRuns.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 12) {
                    ForEach(viewModel.activeRuns) { run in
                        ActiveRunCard(run: run, passRate: viewModel.passRateLabel(for: run))
                            .onTapGesture {
                                viewModel.selectedRunId = run.id
                            }
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            }
            .background(
                Rectangle()
                    .fill(.ultraThinMaterial)
                    .overlay(
                        Rectangle()
                            .fill(
                                LinearGradient(
                                    colors: [Color.blue.opacity(0.05), Color.clear],
                                    startPoint: .leading,
                                    endPoint: .trailing
                                )
                            )
                    )
            )
            .overlay(
                Rectangle()
                    .frame(height: 1)
                    .foregroundColor(Color.white.opacity(0.05)),
                alignment: .bottom
            )
            .transition(.move(edge: .top).combined(with: .opacity))
            .accessibilityLabel("\(viewModel.activeRuns.count) active runs")
        }
    }
}

struct ActiveRunCard: View {
    let run: RunSummary
    var passRate: String?

    private var runStatus: RunStatus {
        RunStatus(from: run.status)
    }

    private var elapsedText: String {
        // Parse updatedAt to compute elapsed time
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: run.updatedAt) {
            let elapsed = Date().timeIntervalSince(date)
            if elapsed < 60 {
                return "\(Int(elapsed))s"
            } else if elapsed < 3600 {
                return "\(Int(elapsed / 60))m"
            } else {
                return "\(Int(elapsed / 3600))h \(Int((elapsed.truncatingRemainder(dividingBy: 3600)) / 60))m"
            }
        }
        return "--"
    }

    private var progressValue: Double? {
        guard let total = run.rawTotalRows, total > 0 else { return nil }
        let failed = run.rawFailedRows ?? 0
        let completed = total - failed
        return Double(completed) / Double(total)
    }

    var body: some View {
        HStack(spacing: 10) {
            // Pulse indicator
            PulseIndicator(color: runStatus.color)

            VStack(alignment: .leading, spacing: 3) {
                Text(run.runId)
                    .font(.caption)
                    .fontWeight(.semibold)
                    .lineLimit(1)
                    .truncationMode(.tail)

                HStack(spacing: 6) {
                    Text(run.model)
                        .font(.caption2)
                        .foregroundStyle(.secondary)

                    if let total = run.rawTotalRows {
                        Text("\(total) tasks")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }

                    Text(elapsedText)
                        .font(.caption2)
                        .foregroundStyle(.tertiary)
                }

                if let progress = progressValue {
                    ProgressView(value: progress)
                        .tint(runStatus.color)
                        .scaleEffect(y: 0.5)
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 8)
                .fill(runStatus.color.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(runStatus.color.opacity(0.2), lineWidth: 1)
                )
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Active run: \(run.runId), model \(run.model), elapsed \(elapsedText)")
        .accessibilityAddTraits(.isButton)
    }
}

// MARK: - Pulse Indicator

struct PulseIndicator: View {
    let color: Color
    @State private var isPulsing = false

    var body: some View {
        ZStack {
            Circle()
                .fill(color.opacity(0.3))
                .frame(width: 14, height: 14)
                .scaleEffect(isPulsing ? 1.5 : 0.8)
                .opacity(isPulsing ? 0.0 : 0.5)

            Circle()
                .fill(color)
                .frame(width: 7, height: 7)
                .shadow(color: color.opacity(0.5), radius: 3)
        }
        .onAppear {
            withAnimation(
                .easeInOut(duration: 1.4)
                .repeatForever(autoreverses: false)
            ) {
                isPulsing = true
            }
        }
        .accessibilityHidden(true)
    }
}
