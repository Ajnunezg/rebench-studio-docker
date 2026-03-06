import SwiftUI

struct WizardStep1View: View {
    let onPickDefault: () -> Void
    let onPickCustom: () -> Void

    var body: some View {
        VStack(spacing: 20) {
            Text("What are you running?")
                .font(.title3.weight(.bold))
                .padding(.top, 24)
                .accessibilityAddTraits(.isHeader)

            Text("Choose how you want to run your benchmark.")
                .font(.body)
                .foregroundStyle(.secondary)

            HStack(spacing: 16) {
                TypeCard(
                    icon: "display",
                    accentColor: .blue,
                    title: "Default Harness",
                    description: "Use the built-in improvement pipeline with no extra setup.",
                    action: onPickDefault
                )

                TypeCard(
                    icon: "square.3.layers.3d",
                    accentColor: .green,
                    title: "Custom Agent",
                    description: "Run your own agent code from the my-agent-code/ directory.",
                    action: onPickCustom
                )
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 24)
        }
    }
}

private struct TypeCard: View {
    let icon: String
    let accentColor: Color
    let title: String
    let description: String
    let action: () -> Void

    @State private var isHovered = false

    var body: some View {
        Button(action: action) {
            VStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.title2)
                    .foregroundStyle(accentColor)
                    .frame(width: 56, height: 56)
                    .background(accentColor.opacity(0.15))
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                    .accessibilityHidden(true)

                Text(title)
                    .font(.body.weight(.semibold))
                    .foregroundStyle(.primary)

                Text(description)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(20)
            .frame(maxWidth: .infinity)
            .background(Color.white.opacity(isHovered ? 0.08 : 0.04))
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .overlay(
                RoundedRectangle(cornerRadius: 14)
                    .stroke(Color.white.opacity(isHovered ? 0.15 : 0.08), lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .onHover { isHovered = $0 }
        .accessibilityLabel("\(title): \(description)")
        .accessibilityAddTraits(.isButton)
    }
}
