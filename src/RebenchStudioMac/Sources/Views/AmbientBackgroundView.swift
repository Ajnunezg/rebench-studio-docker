import SwiftUI

struct AmbientBackgroundView: View {
    @State private var animate = false
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                LinearGradient(
                    colors: [Color(red: 8/255, green: 11/255, blue: 18/255).opacity(0.9),
                             Color(red: 20/255, green: 25/255, blue: 45/255).opacity(1.0)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                .ignoresSafeArea()

                if !reduceMotion {
                    // Orb 1
                    Circle()
                        .fill(
                            RadialGradient(gradient: Gradient(colors: [Color(red: 0.5, green: 0.5, blue: 1.0, opacity: 0.45), .clear]), center: .center, startRadius: 0, endRadius: 400)
                        )
                        .frame(width: 900, height: 900)
                        .blur(radius: 140)
                        .position(x: animate ? -50 : 0, y: animate ? -50 : 0)

                    // Orb 2
                    Circle()
                        .fill(
                            RadialGradient(gradient: Gradient(colors: [Color(red: 244/255, green: 91/255, blue: 105/255, opacity: 0.35), .clear]), center: .center, startRadius: 0, endRadius: 350)
                        )
                        .frame(width: 800, height: 800)
                        .blur(radius: 140)
                        .position(x: geometry.size.width + (animate ? 50 : 0), y: geometry.size.height + (animate ? 50 : 0))

                    // Orb 3
                    Circle()
                        .fill(
                            RadialGradient(gradient: Gradient(colors: [Color(red: 0.5, green: 1.0, blue: 0.5, opacity: 0.25), .clear]), center: .center, startRadius: 0, endRadius: 250)
                        )
                        .frame(width: 600, height: 600)
                        .blur(radius: 140)
                        .position(x: geometry.size.width / 2 + (animate ? 30 : -30), y: geometry.size.height / 2 + (animate ? -30 : 30))
                } else {
                    // Static gradient orbs when reduce-motion is on
                    Circle()
                        .fill(
                            RadialGradient(gradient: Gradient(colors: [Color(red: 0.5, green: 0.5, blue: 1.0, opacity: 0.3), .clear]), center: .center, startRadius: 0, endRadius: 400)
                        )
                        .frame(width: 900, height: 900)
                        .blur(radius: 140)
                        .position(x: -25, y: -25)

                    Circle()
                        .fill(
                            RadialGradient(gradient: Gradient(colors: [Color(red: 244/255, green: 91/255, blue: 105/255, opacity: 0.2), .clear]), center: .center, startRadius: 0, endRadius: 350)
                        )
                        .frame(width: 800, height: 800)
                        .blur(radius: 140)
                        .position(x: geometry.size.width + 25, y: geometry.size.height + 25)
                }
            }
        }
        .onAppear {
            guard !reduceMotion else { return }
            withAnimation(.easeInOut(duration: 20).repeatForever(autoreverses: true)) {
                animate.toggle()
            }
        }
        .accessibilityHidden(true)
    }
}
