import SwiftUI

struct TerminalView: View {
    let stream: LiveStreamResponse?

    var body: some View {
        VStack(spacing: 0) {
            // Header
            HStack {
                Image(systemName: "terminal")
                    .accessibilityHidden(true)
                Text("Live dmux Stream")
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                if let stream = stream {
                    Text(stream.dmuxWaitStatus)
                        .foregroundStyle(.tertiary)
                }
            }
            .font(.system(.caption, design: .monospaced))
            .foregroundStyle(.secondary)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(Color.black.opacity(0.3))
            .overlay(
                Rectangle()
                    .frame(height: 1)
                    .foregroundColor(Color.white.opacity(0.08)),
                alignment: .bottom
            )

            // Content
            ScrollView {
                VStack(alignment: .leading) {
                    if let excerpt = stream?.capture.excerpt, !excerpt.isEmpty {
                        Text(excerpt)
                            .font(.system(.footnote, design: .monospaced))
                            .foregroundStyle(Color(red: 162/255, green: 189/255, blue: 213/255))
                            .lineSpacing(4)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .accessibilityLabel("Terminal output: \(excerpt)")
                    } else {
                        Text("Waiting for stream...")
                            .font(.system(.footnote, design: .monospaced))
                            .foregroundStyle(.tertiary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .accessibilityLabel("Terminal output: Waiting for stream")
                    }
                }
                .padding(16)
            }
            .frame(maxHeight: 400)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Live terminal output")
        .background(
            ZStack {
                LinearGradient(
                    colors: [Color.black.opacity(0.6), Color(red: 15/255, green: 20/255, blue: 30/255).opacity(0.7)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                Rectangle()
                    .fill(.ultraThinMaterial)
            }
        )
        .clipShape(RoundedRectangle(cornerRadius: 16))
        .overlay(
            RoundedRectangle(cornerRadius: 16)
                .stroke(Color.white.opacity(0.1), lineWidth: 1)
        )
        .shadow(color: Color.black.opacity(0.3), radius: 32, x: 0, y: 8)
    }
}
