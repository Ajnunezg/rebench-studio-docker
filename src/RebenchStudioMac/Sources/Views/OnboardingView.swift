import SwiftUI

struct OnboardingView: View {
    @Bindable var viewModel: AppViewModel

    var body: some View {
        VStack(spacing: 24) {
            Spacer()

            Image("RebenchLogo")
                .resizable()
                .aspectRatio(contentMode: .fit)
                .frame(width: 80, height: 80)
                .clipShape(RoundedRectangle(cornerRadius: 16))
                .shadow(color: .black.opacity(0.4), radius: 12, y: 4)
                .accessibilityHidden(true)

            Text("Welcome to Rebench Studio")
                .font(.title.weight(.bold))
                .accessibilityAddTraits(.isHeader)

            Text("Get started in two steps...")
                .font(.body)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)

            GlassPanel {
                VStack(alignment: .leading, spacing: 0) {
                    stepRow(
                        number: "1",
                        title: "Add your agent code",
                        description: "Drop your agent source into the my-agent-code/ directory, or use the built-in Default Harness."
                    )

                    HStack {
                        Rectangle()
                            .fill(Color.white.opacity(0.1))
                            .frame(width: 2, height: 24)
                            .padding(.leading, 14)
                        Spacer()
                    }
                    .accessibilityHidden(true)

                    stepRow(
                        number: "2",
                        title: "Create a run",
                        description: "Use the wizard to configure and launch your benchmarking run."
                    )
                }
                .padding(20)
            }
            .frame(maxWidth: 480)

            HStack(spacing: 12) {
                Button {
                    viewModel.showLaunchSheet = true
                } label: {
                    Label("Create Your First Run", systemImage: "play.fill")
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)

                Button("Refresh") {
                    Task { await viewModel.fetchRuns() }
                }
                .controlSize(.large)
            }

            HStack(spacing: 8) {
                Image(systemName: "questionmark.circle")
                    .foregroundStyle(.secondary)
                    .accessibilityHidden(true)
                Text("Tip: Choose \"Default Harness\" if you just want to try things out without adding custom agent code.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            .padding(12)
            .background(Color.white.opacity(0.04))
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .accessibilityElement(children: .combine)

            Spacer()
        }
        .frame(maxWidth: 560)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func stepRow(number: String, title: String, description: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(number)
                .font(.body.weight(.bold))
                .foregroundStyle(.white)
                .frame(width: 30, height: 30)
                .background(
                    LinearGradient(
                        colors: [.blue, .blue.opacity(0.7)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
                .clipShape(Circle())
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .font(.body.weight(.semibold))
                Text(description)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Step \(number): \(title). \(description)")
    }
}
