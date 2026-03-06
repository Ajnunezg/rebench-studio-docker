import SwiftUI

struct ContentView: View {
    @Environment(AppViewModel.self) private var viewModel

    var body: some View {
        @Bindable var viewModel = viewModel

        ZStack {
            AmbientBackgroundView()

            VStack(spacing: 0) {
                // Error banner
                if let errorMessage = viewModel.errorMessage {
                    HStack(spacing: 8) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundStyle(.yellow)
                        Text(errorMessage)
                            .font(.callout)
                            .lineLimit(2)
                        Spacer()
                        Button {
                            viewModel.dismissError()
                        } label: {
                            Image(systemName: "xmark.circle.fill")
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Dismiss error")
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 10)
                    .background(.red.opacity(0.15))
                    .overlay(
                        Rectangle()
                            .frame(height: 1)
                            .foregroundColor(.red.opacity(0.3)),
                        alignment: .bottom
                    )
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("Error: \(errorMessage)")
                }

                // Active runs ribbon
                ActiveRunsRibbon(viewModel: viewModel)

                NavigationSplitView {
                    SidebarView(viewModel: viewModel)
                        .navigationSplitViewColumnWidth(min: 250, ideal: 280, max: 350)
                } detail: {
                    RunDetailView(viewModel: viewModel)
                }
                .navigationTitle("Rebench")
                .toolbar {
                    ToolbarItem(placement: .automatic) {
                        Button(action: {
                            viewModel.showLaunchSheet = true
                        }) {
                            Label("New Run", systemImage: "plus")
                        }
                        .accessibilityLabel("Create new run")
                        .accessibilityHint("Opens the wizard to configure and launch a new benchmarking run")
                    }
                    ToolbarItem(placement: .automatic) {
                        Button(action: {
                            Task {
                                await viewModel.fetchRuns()
                            }
                        }) {
                            Label("Refresh", systemImage: "arrow.clockwise")
                        }
                        .accessibilityLabel("Refresh runs")
                        .accessibilityHint("Fetches the latest run data from the server")
                    }
                }
            }
        }
        .animation(.easeInOut(duration: 0.3), value: viewModel.errorMessage != nil)
        .sheet(isPresented: $viewModel.showLaunchSheet) {
            WizardSheetView(viewModel: viewModel)
        }
        .task {
            viewModel.requestNotificationPermission()
            viewModel.startHealthCheck()
            await viewModel.fetchRuns()
            viewModel.restoreLastSelectedRun()
        }
        .onDisappear {
            viewModel.cleanup()
        }
    }
}
