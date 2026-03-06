import Foundation

enum APIError: Error {
    case invalidURL
    case networkError(Error)
    case invalidResponse
    case decodingError(Error)
    case serverError(String)
}

actor RebenchAPIClient {
    static let shared = RebenchAPIClient()

    private var _baseURL: String

    var baseURL: String {
        _baseURL
    }

    private let session: URLSession

    private init() {
        _baseURL = UserDefaults.standard.string(forKey: "serverURL") ?? "http://127.0.0.1:8765"

        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 30
        config.waitsForConnectivity = true
        session = URLSession(configuration: config)
    }

    func updateBaseURL(_ url: String) {
        guard let parsed = URL(string: url),
              let scheme = parsed.scheme?.lowercased(),
              (scheme == "http" || scheme == "https"),
              parsed.host != nil else {
            return
        }
        _baseURL = url.hasSuffix("/") ? String(url.dropLast()) : url
        UserDefaults.standard.set(_baseURL, forKey: "serverURL")
    }

    // MARK: - Retry wrapper

    private func fetchWithRetry(from url: URL, retries: Int = 3) async throws -> (Data, URLResponse) {
        var lastError: Error?
        let delays: [UInt64] = [1_000_000_000, 2_000_000_000, 4_000_000_000]

        for attempt in 0..<retries {
            do {
                return try await session.data(from: url)
            } catch let error as URLError {
                // Only retry on network errors, not HTTP errors
                lastError = error
                if attempt < retries - 1 {
                    try? await Task.sleep(nanoseconds: delays[attempt])
                }
            } catch {
                throw error
            }
        }
        throw APIError.networkError(lastError ?? URLError(.unknown))
    }

    private func fetchWithRetry(for request: URLRequest, retries: Int = 3) async throws -> (Data, URLResponse) {
        var lastError: Error?
        let delays: [UInt64] = [1_000_000_000, 2_000_000_000, 4_000_000_000]

        for attempt in 0..<retries {
            do {
                return try await session.data(for: request)
            } catch let error as URLError {
                lastError = error
                if attempt < retries - 1 {
                    try? await Task.sleep(nanoseconds: delays[attempt])
                }
            } catch {
                throw error
            }
        }
        throw APIError.networkError(lastError ?? URLError(.unknown))
    }

    // MARK: - API Methods

    func fetchRuns() async throws -> [RunSummary] {
        guard let url = URL(string: "\(_baseURL)/api/runs") else { throw APIError.invalidURL }
        let (data, response) = try await fetchWithRetry(from: url)

        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }

        do {
            let decoder = JSONDecoder()
            let listResponse = try decoder.decode(RunListResponse.self, from: data)
            return listResponse.runs
        } catch {
            throw APIError.decodingError(error)
        }
    }

    func fetchRunDetail(id: String) async throws -> RunDetail {
        guard var components = URLComponents(string: "\(_baseURL)/api/run") else {
            throw APIError.invalidURL
        }
        components.queryItems = [URLQueryItem(name: "id", value: id)]
        guard let url = components.url else { throw APIError.invalidURL }

        let (data, response) = try await fetchWithRetry(from: url)

        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }

        do {
            let decoder = JSONDecoder()
            let detailResponse = try decoder.decode(RunDetailResponse.self, from: data)
            return detailResponse.run
        } catch {
            throw APIError.decodingError(error)
        }
    }

    func fetchLiveStream(id: String) async throws -> LiveStreamResponse {
        guard let url = URL(string: "\(_baseURL)/api/live/\(id)") else { throw APIError.invalidURL }
        let (data, response) = try await fetchWithRetry(from: url)

        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }

        do {
            let decoder = JSONDecoder()
            return try decoder.decode(LiveStreamResponse.self, from: data)
        } catch {
            throw APIError.decodingError(error)
        }
    }

    func startRun(runId: String, model: String, workers: Int, agentType: String = "default") async throws {
        guard let url = URL(string: "\(_baseURL)/api/run/start") else { throw APIError.invalidURL }

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")

        let payload: [String: Any] = [
            "run_id": runId,
            "model": model,
            "workers": workers,
            "agent_type": agentType
        ]

        request.httpBody = try JSONSerialization.data(withJSONObject: payload)

        let (data, response) = try await fetchWithRetry(for: request)

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }

        if httpResponse.statusCode != 200 {
            if let errorDict = try? JSONSerialization.jsonObject(with: data) as? [String: String],
               let errorMessage = errorDict["error"] {
                throw APIError.serverError(errorMessage)
            }
            throw APIError.serverError("Status code: \(httpResponse.statusCode)")
        }
    }

    func detectAgent() async throws -> AgentDetectionResponse {
        guard let url = URL(string: "\(_baseURL)/api/agent/detect") else { throw APIError.invalidURL }
        let (data, response) = try await fetchWithRetry(from: url)
        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }
        return try JSONDecoder().decode(AgentDetectionResponse.self, from: data)
    }

    func fetchAPIKeys() async throws -> APIKeysResponse {
        guard let url = URL(string: "\(_baseURL)/api/settings/keys") else { throw APIError.invalidURL }
        let (data, response) = try await fetchWithRetry(from: url)
        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }
        return try JSONDecoder().decode(APIKeysResponse.self, from: data)
    }

    func saveAPIKeys(_ keys: [String: String]) async throws -> APIKeysResponse {
        guard let url = URL(string: "\(_baseURL)/api/settings/keys") else { throw APIError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = "PUT"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let payload: [String: Any] = ["keys": keys]
        request.httpBody = try JSONSerialization.data(withJSONObject: payload)
        let (data, response) = try await fetchWithRetry(for: request)
        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }
        return try JSONDecoder().decode(APIKeysResponse.self, from: data)
    }

    func configureAgent(config: AgentConfig) async throws -> AgentConfigureResponse {
        guard let url = URL(string: "\(_baseURL)/api/agent/configure") else { throw APIError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(config)
        let (data, response) = try await fetchWithRetry(for: request)
        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw APIError.invalidResponse
        }
        return try JSONDecoder().decode(AgentConfigureResponse.self, from: data)
    }
}
