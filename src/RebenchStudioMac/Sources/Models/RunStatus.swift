import SwiftUI

enum RunStatus: String, CaseIterable {
    case running = "running"
    case inProgress = "in_progress"
    case completed = "completed"
    case failed = "failed"
    case cancelled = "cancelled"
    case unknown = "unknown"

    init(from string: String) {
        self = RunStatus(rawValue: string.lowercased()) ?? .unknown
    }

    var color: Color {
        switch self {
        case .running, .inProgress: return .blue
        case .completed: return .green
        case .failed: return .red
        case .cancelled: return .orange
        case .unknown: return .gray
        }
    }

    var icon: String {
        switch self {
        case .running: return "bolt.fill"
        case .inProgress: return "progress.indicator"
        case .completed: return "checkmark.circle.fill"
        case .failed: return "xmark.circle.fill"
        case .cancelled: return "stop.circle.fill"
        case .unknown: return "questionmark.circle"
        }
    }

    var label: String {
        switch self {
        case .running: return "Running"
        case .inProgress: return "In Progress"
        case .completed: return "Completed"
        case .failed: return "Failed"
        case .cancelled: return "Cancelled"
        case .unknown: return "Unknown"
        }
    }

    var isActive: Bool {
        self == .running || self == .inProgress
    }
}
