import SwiftUI
import UserNotifications

@main
struct RebenchStudioMacApp: App {
    @State private var viewModel = AppViewModel()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environment(viewModel)
                .frame(minWidth: 900, minHeight: 600)
                .background(WindowAccessor())
        }
        .windowStyle(.hiddenTitleBar)
        .commands {
            SidebarCommands()

            CommandGroup(replacing: .newItem) {
                Button("New Run...") {
                    viewModel.showLaunchSheet = true
                }
                .keyboardShortcut("n")
            }

            CommandGroup(after: .toolbar) {
                Button("Refresh Runs") {
                    Task {
                        await viewModel.fetchRuns()
                    }
                }
                .keyboardShortcut("r")

                Divider()

                Button("Focus Sidebar") {
                    NSApp.sendAction(#selector(NSSplitViewController.toggleSidebar(_:)), to: nil, from: nil)
                }
                .keyboardShortcut("1")

                Button("Focus Detail") {
                    // Bring focus to the main content area
                    if let window = NSApplication.shared.keyWindow {
                        window.makeFirstResponder(window.contentView)
                    }
                }
                .keyboardShortcut("2")
            }
        }

        MenuBarExtra {
            MenuBarView(viewModel: viewModel)
        } label: {
            Label("Rebench", systemImage: "cpu")
        }
        .menuBarExtraStyle(.menu)

        Settings {
            PreferencesView()
        }
    }
}

// Helper to make the window transparent and set frame autosave
struct WindowAccessor: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async {
            if let window = view.window {
                window.isOpaque = false
                window.backgroundColor = .clear
                window.titlebarAppearsTransparent = true
                window.setFrameAutosaveName("RebenchStudioMainWindow")
            }
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {}
}
