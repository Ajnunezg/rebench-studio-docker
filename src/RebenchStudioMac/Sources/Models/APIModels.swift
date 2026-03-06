import Foundation

struct RunListResponse: Codable {
    let status: String
    let runs: [RunSummary]
}

struct RunDetailResponse: Codable {
    let status: String
    let run: RunDetail
}

struct LiveStreamResponse: Codable {
    let status: String
    let runId: String
    let dmuxStatus: String
    let dmuxWaitStatus: String
    let paneId: String
    let capture: TmuxCapture
    let generatedAt: String

    enum CodingKeys: String, CodingKey {
        case status
        case runId = "run_id"
        case dmuxStatus = "dmux_status"
        case dmuxWaitStatus = "dmux_wait_status"
        case paneId = "pane_id"
        case capture
        case generatedAt = "generated_at"
    }
}

struct TmuxCapture: Codable {
    let status: String
    let excerpt: String
    let markerSeen: Bool
    let stderr: String?

    enum CodingKeys: String, CodingKey {
        case status
        case excerpt
        case markerSeen = "marker_seen"
        case stderr
    }
}

struct RunSummary: Codable, Identifiable, Hashable {
    let runId: String
    let runRoot: String
    let status: String
    let resolvedRebenchDataset: String
    let model: String
    let provider: String
    let updatedAt: String
    let agentType: String?
    let agentName: String?
    let rawTotalRows: Int?
    let rawFailedRows: Int?

    var id: String { runId }

    enum CodingKeys: String, CodingKey {
        case runId = "run_id"
        case runRoot = "run_root"
        case status
        case resolvedRebenchDataset = "resolved_rebench_dataset"
        case model
        case provider
        case updatedAt = "updated_at"
        case agentType = "agent_type"
        case agentName = "agent_name"
        case rawTotalRows = "raw_total_rows"
        case rawFailedRows = "raw_failed_rows"
    }
}

struct RunDetail: Codable {
    let runId: String
    let status: String
    let model: String
    let dmuxCouncil: DmuxCouncil
    let packetPreview: [PacketPreview]
    let focusGroups: [FocusGroup]
    let agentType: String?
    let agentName: String?
    let agentMetrics: [String: AnyCodableValue]?
    let kiraMetrics: [String: AnyCodableValue]?
    let rawFailedRows: Int?
    let rawTotalRows: Int?
    let resolvedRebenchDataset: String?
    let heartbeat: Heartbeat?
    let totalTasks: Int?

    enum CodingKeys: String, CodingKey {
        case runId = "run_id"
        case status
        case model
        case dmuxCouncil = "dmux_council"
        case packetPreview = "packet_preview"
        case focusGroups = "focus_groups"
        case agentType = "agent_type"
        case agentName = "agent_name"
        case agentMetrics = "agent_metrics"
        case kiraMetrics = "kira_metrics"
        case rawFailedRows = "raw_failed_rows"
        case rawTotalRows = "raw_total_rows"
        case resolvedRebenchDataset = "resolved_rebench_dataset"
        case heartbeat
        case totalTasks = "total_tasks"
    }
}

// MARK: - Heartbeat

struct Heartbeat: Codable {
    let alive: Bool
    let elapsedS: Double?
    let phase: String?
    let pid: Int?
    let warnings: [String]?
    let tasksCompleted: Int?
    let timestamp: String?

    enum CodingKeys: String, CodingKey {
        case alive
        case elapsedS = "elapsed_s"
        case phase
        case pid
        case warnings
        case tasksCompleted = "tasks_completed"
        case timestamp
    }
}

struct DmuxCouncil: Codable {
    let status: String
    let packets: Int
    let focusGroups: Int
    let selectedPackets: Int
    let paneId: String
    let dispatchStatus: String

    enum CodingKeys: String, CodingKey {
        case status
        case packets
        case focusGroups = "focus_groups"
        case selectedPackets = "selected_packets"
        case paneId = "pane_id"
        case dispatchStatus = "dispatch_status"
    }
}

struct PacketPreview: Codable, Identifiable {
    let name: String
    let status: String?
    let group: String?

    var id: String { name }
}

struct FocusGroup: Codable, Identifiable {
    let group: String
    let assignedTasks: [String]?

    var id: String { group }

    enum CodingKeys: String, CodingKey {
        case group
        case assignedTasks = "assigned_tasks"
    }
}

// MARK: - Generic JSON Value

enum AnyCodableValue: Codable, Hashable, CustomStringConvertible {
    case string(String)
    case int(Int)
    case double(Double)
    case bool(Bool)
    case array([AnyCodableValue])
    case dictionary([String: AnyCodableValue])
    case null

    var description: String {
        switch self {
        case .string(let v): return v
        case .int(let v): return String(v)
        case .double(let v): return String(v)
        case .bool(let v): return v ? "true" : "false"
        case .array(let v): return "[\(v.map(\.description).joined(separator: ", "))]"
        case .dictionary(let v):
            let pairs = v.map { "\($0.key): \($0.value.description)" }
            return "{\(pairs.joined(separator: ", "))}"
        case .null: return "null"
        }
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let v = try? container.decode(Bool.self) { self = .bool(v); return }
        if let v = try? container.decode(Int.self) { self = .int(v); return }
        if let v = try? container.decode(Double.self) { self = .double(v); return }
        if let v = try? container.decode(String.self) { self = .string(v); return }
        if let v = try? container.decode([AnyCodableValue].self) { self = .array(v); return }
        if let v = try? container.decode([String: AnyCodableValue].self) { self = .dictionary(v); return }
        if container.decodeNil() { self = .null; return }
        self = .null
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let v): try container.encode(v)
        case .int(let v): try container.encode(v)
        case .double(let v): try container.encode(v)
        case .bool(let v): try container.encode(v)
        case .array(let v): try container.encode(v)
        case .dictionary(let v): try container.encode(v)
        case .null: try container.encodeNil()
        }
    }
}

// MARK: - Agent Detection & Configuration

struct AgentDetectionResponse: Codable, Equatable {
    let status: String
    let hasConfig: Bool
    let detected: AgentDetected?
    let config: AgentConfig?
    let validationErrors: [String]?

    enum CodingKeys: String, CodingKey {
        case status
        case hasConfig = "has_config"
        case detected, config
        case validationErrors = "validation_errors"
    }
}

struct AgentDetected: Codable, Equatable {
    let files: [String]?
    let candidateEntryPoints: [String]?
    let suggestedInstallCommand: String?

    enum CodingKeys: String, CodingKey {
        case files
        case candidateEntryPoints = "candidate_entry_points"
        case suggestedInstallCommand = "suggested_install_command"
    }
}

struct AgentConfig: Codable, Equatable {
    var name: String?
    var entryPoint: String
    var installCommand: String?
    var model: String?
    var argsTemplate: String?

    enum CodingKeys: String, CodingKey {
        case name
        case entryPoint = "entry_point"
        case installCommand = "install_command"
        case model
        case argsTemplate = "args_template"
    }
}

struct AgentConfigureResponse: Codable {
    let status: String
    let configPath: String?

    enum CodingKeys: String, CodingKey {
        case status
        case configPath = "config_path"
    }
}

// MARK: - API Keys

struct APIKeysResponse: Codable {
    let status: String
    let keys: [APIKeyInfo]
    let anyConfigured: Bool

    enum CodingKeys: String, CodingKey {
        case status, keys
        case anyConfigured = "any_configured"
    }
}

struct APIKeyInfo: Codable, Identifiable {
    let name: String
    let configured: Bool
    let maskedValue: String

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, configured
        case maskedValue = "masked_value"
    }
}
