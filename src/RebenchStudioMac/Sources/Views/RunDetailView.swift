import SwiftUI

struct RunDetailView: View {
    @Bindable var viewModel: AppViewModel

    var body: some View {
        ScrollView {
            VStack(spacing: 24) {
                if viewModel.isLoading && viewModel.currentRunDetail == nil {
                    ProgressView()
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .accessibilityLabel("Loading run details")
                } else if let detail = viewModel.currentRunDetail {
                    let runStatus = RunStatus(from: detail.status)

                    // Header Area
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(detail.runId)
                                .font(.title3)
                                .fontWeight(.semibold)
                                .accessibilityAddTraits(.isHeader)
                            if detail.agentType == "custom" {
                                Text("\(detail.model) \u{00B7} \(detail.agentName ?? "Custom Agent")")
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                            } else if detail.agentType == "kira" {
                                Text("\(detail.model) \u{00B7} KIRA Agent")
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                            } else {
                                Text(detail.model)
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                            }
                        }

                        Spacer()

                        HStack(spacing: 6) {
                            Circle()
                                .fill(runStatus.isActive ? runStatus.color : Color.gray)
                                .frame(width: 8, height: 8)
                                .shadow(color: runStatus.isActive ? runStatus.color.opacity(0.4) : .clear, radius: 4)
                                .accessibilityHidden(true)
                            Text(viewModel.liveStream?.dmuxStatus ?? detail.dmuxCouncil.dispatchStatus)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityLabel("Dispatch status: \(viewModel.liveStream?.dmuxStatus ?? detail.dmuxCouncil.dispatchStatus)")
                        .accessibilityValue(runStatus.label)
                    }
                    .padding(.bottom, 8)

                    // Metrics Hero Panel
                    GlassPanel {
                        if detail.agentType == "custom" {
                            HStack(spacing: 24) {
                                MetricItem(label: "Agent", value: detail.agentName ?? "Custom")
                                MetricItem(label: "Status", value: runStatus.label)
                                MetricItem(label: "Elapsed", value: "\(detail.agentMetrics?["elapsed_seconds"]?.description ?? "0")s")
                                MetricItem(label: "Exit Code", value: detail.agentMetrics?["exit_code"]?.description ?? "?")
                            }
                            .padding(20)
                        } else if detail.agentType == "kira" {
                            HStack(spacing: 24) {
                                MetricItem(label: "Agent", value: "KIRA")
                                MetricItem(label: "Steps", value: detail.kiraMetrics?["steps"]?.description ?? "0")
                                MetricItem(label: "Commands", value: detail.kiraMetrics?["total_commands"]?.description ?? "0")
                                MetricItem(label: "Elapsed", value: "\(detail.kiraMetrics?["elapsed_seconds"]?.description ?? "0")s")
                            }
                            .padding(20)
                        } else {
                            HStack(spacing: 24) {
                                MetricItem(label: "Packets", value: "\(detail.dmuxCouncil.packets)")
                                MetricItem(label: "Focus Groups", value: "\(detail.dmuxCouncil.focusGroups)")
                                MetricItem(label: "Selected", value: "\(detail.dmuxCouncil.selectedPackets)")
                            }
                            .padding(20)
                        }
                    }

                    // Main Two Column Grid
                    HStack(alignment: .top, spacing: 24) {
                        // Left Column
                        VStack(spacing: 24) {
                            TerminalView(stream: viewModel.liveStream)

                            GlassPanel(title: "Council Focus") {
                                VStack(alignment: .leading, spacing: 0) {
                                    ForEach(detail.focusGroups) { group in
                                        FocusGroupRow(group: group)
                                    }
                                    if detail.focusGroups.isEmpty {
                                        Text("No focus groups available.")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .padding()
                                            .accessibilityLabel("No focus groups available")
                                    }
                                }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .top)

                        // Right Column
                        VStack(spacing: 24) {
                            GlassPanel(title: "Candidate Packets") {
                                VStack(alignment: .leading, spacing: 0) {
                                    ForEach(detail.packetPreview) { packet in
                                        PacketRow(packet: packet)
                                    }
                                    if detail.packetPreview.isEmpty {
                                        Text("No candidate packets available.")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .padding()
                                            .accessibilityLabel("No candidate packets available")
                                    }
                                }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .top)
                    }
                } else {
                    if viewModel.runs.isEmpty {
                        OnboardingView(viewModel: viewModel)
                    } else {
                        ContentUnavailableView("No run selected", systemImage: "macwindow")
                    }
                }
            }
            .padding(24)
            .frame(maxWidth: 1200, alignment: .center)
        }
        .scrollContentBackground(.hidden)
        .background(Color.clear)
    }
}

struct MetricItem: View {
    let label: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.caption)
                .foregroundStyle(.tertiary)
                .textCase(.uppercase)
                .tracking(0.5)

            Text(value)
                .font(.body.weight(.medium))
                .foregroundStyle(.primary)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(label): \(value)")
    }
}

struct FocusGroupRow: View {
    let group: FocusGroup

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(group.group)
                .font(.subheadline)
                .fontWeight(.medium)
                .accessibilityAddTraits(.isHeader)

            if let tasks = group.assignedTasks, !tasks.isEmpty {
                ForEach(tasks, id: \.self) { task in
                    Text("• \(task)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(
            Rectangle()
                .frame(height: 1)
                .foregroundColor(Color.white.opacity(0.05)),
            alignment: .bottom
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Focus group: \(group.group)\(group.assignedTasks.map { tasks in tasks.isEmpty ? "" : ", tasks: \(tasks.joined(separator: ", "))" } ?? "")")
    }
}

struct PacketRow: View {
    let packet: PacketPreview

    var body: some View {
        HStack {
            Text(packet.name)
                .font(.subheadline)
                .fontWeight(.medium)

            Spacer()

            if let status = packet.status {
                Text(status)
                    .font(.caption2)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.white.opacity(0.1))
                    .clipShape(RoundedRectangle(cornerRadius: 4))
                    .overlay(
                        RoundedRectangle(cornerRadius: 4)
                            .stroke(Color.white.opacity(0.1), lineWidth: 1)
                    )
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(
            Rectangle()
                .frame(height: 1)
                .foregroundColor(Color.white.opacity(0.05)),
            alignment: .bottom
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Packet: \(packet.name)\(packet.status.map { ", status: \($0)" } ?? "")")
    }
}
