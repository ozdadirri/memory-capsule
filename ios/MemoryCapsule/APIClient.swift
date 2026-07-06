import Foundation

enum APIError: LocalizedError {
    case badURL(String)
    case http(Int, String)

    var errorDescription: String? {
        switch self {
        case .badURL(let s): return "Invalid server URL: \(s)"
        case .http(let code, let body): return "Server error \(code): \(body)"
        }
    }
}

struct APIClient {
    let baseURL: URL

    init(baseString: String) throws {
        guard let url = URL(string: baseString.trimmingCharacters(in: .whitespaces)),
              url.scheme != nil else {
            throw APIError.badURL(baseString)
        }
        self.baseURL = url
    }

    private static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    private func url(_ path: String, _ query: [URLQueryItem]) throws -> URL {
        guard var comps = URLComponents(url: baseURL.appending(path: path),
                                        resolvingAgainstBaseURL: false) else {
            throw APIError.badURL(path)
        }
        let items = query.filter { !($0.value ?? "").isEmpty }
        if !items.isEmpty { comps.queryItems = items }
        guard let u = comps.url else { throw APIError.badURL(path) }
        return u
    }

    private func run<T: Decodable>(_ request: URLRequest, timeout: TimeInterval) async throws -> T {
        var req = request
        req.timeoutInterval = timeout
        let (data, response) = try await URLSession.shared.data(for: req)
        if let http = response as? HTTPURLResponse, http.statusCode >= 400 {
            throw APIError.http(http.statusCode, String(data: data, encoding: .utf8) ?? "")
        }
        return try Self.decoder.decode(T.self, from: data)
    }

    func get<T: Decodable>(_ path: String, query: [URLQueryItem] = [],
                           timeout: TimeInterval = 30) async throws -> T {
        let request = URLRequest(url: try url(path, query))
        return try await run(request, timeout: timeout)
    }

    func post<T: Decodable>(_ path: String, body: [String: Any?] = [:],
                            timeout: TimeInterval = 60) async throws -> T {
        var req = URLRequest(url: try url(path, []))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let clean = body.compactMapValues { $0 }
        req.httpBody = try JSONSerialization.data(withJSONObject: clean)
        return try await run(req, timeout: timeout)
    }

    // ---- endpoints ----

    func stats() async throws -> Stats { try await get("/api/stats") }

    func services() async throws -> [Service] { try await get("/api/services") }

    func serviceAction(_ serviceID: String, _ action: String) async throws {
        struct OK: Decodable { var ok: Bool }
        let _: OK = try await post(
            "/api/services/\(serviceID)/\(action.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? action)",
            timeout: 600)
    }

    func projects() async throws -> [String] { try await get("/api/projects") }

    func search(_ q: String, project: String?) async throws -> [SearchResult] {
        try await get("/api/search", query: [
            .init(name: "q", value: q), .init(name: "project", value: project),
        ])
    }

    func focus(_ project: String) async throws -> FocusData {
        try await get("/api/focus/\(project)")
    }

    func facts(scope: String?) async throws -> [Fact] {
        try await get("/api/facts", query: [.init(name: "scope", value: scope)])
    }

    func retireFact(_ text: String) async throws {
        struct OK: Decodable { var ok: Bool }
        let _: OK = try await post("/api/facts/retire", body: ["text": text])
    }

    func timeline(project: String?) async throws -> [TimelineEntry] {
        try await get("/api/timeline", query: [.init(name: "project", value: project)])
    }

    func session(_ id: String, raw: Bool) async throws -> SessionDetail {
        try await get("/api/session/\(id)", query: [.init(name: "raw", value: raw ? "true" : nil)])
    }

    func chat(_ question: String, project: String?) async throws -> ChatResponse {
        try await post("/api/chat", body: ["question": question, "project": project],
                       timeout: 300)
    }
}
