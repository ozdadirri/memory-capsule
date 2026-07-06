import Foundation

// Decoded with .convertFromSnakeCase, so property names mirror the API's
// snake_case fields (see capsule/api.py and capsule/retrieval.py).

struct Stats: Codable {
    var sessionsTotal: Int
    var bySource: [String: Int]
    var byProject: [String: Int]
    var dateRange: [String?]
    var errors: Int
    var cards: [String: Int]
    var graph: [String: Int]
}

struct Service: Codable, Identifiable {
    var id: String
    var name: String
    var status: String
    var detail: String
    var actions: [String]
    var available: [String]?
    var models: [String: String]?
    var stats: [String: Int]?
    var schedule: String?
}

struct SearchResult: Codable, Identifiable, Hashable {
    var kind: String            // "fact" | "session"
    var text: String?
    var topic: String?
    var project: String?
    var title: String?
    var date: String?
    var sessionId: String?      // present when kind == "session" (API key: "id")
    var rrfScore: Double?

    enum CodingKeys: String, CodingKey {
        case kind, text, topic, project, title, date, rrfScore
        case sessionId = "id"
    }

    var id: String { sessionId ?? "\(kind):\(text ?? title ?? "")" }
}

struct Fact: Codable, Identifiable, Hashable {
    var text: String
    var topic: String?
    var scope: String?
    var project: String?
    var firstSeen: String?

    var id: String { text }
}

struct TimelineEntry: Codable, Identifiable, Hashable {
    var sessionId: String
    var source: String
    var project: String?
    var startedAt: String?
    var titleHint: String?
    var cardStatus: String?
    var title: String?
    var outcome: String?

    var id: String { sessionId }
    var displayTitle: String { title ?? titleHint ?? sessionId }
}

struct Decision: Codable, Hashable {
    var text: String
    var why: String?
}

struct CardFact: Codable, Hashable {
    var text: String
    var scope: String?
    var topic: String?
}

struct Card: Codable {
    var title: String
    var narrative: String
    var project: String?
    var outcome: String?
    var decisions: [Decision]?
    var facts: [CardFact]?
    var tech: [String]?
    var people: [String]?
    var tags: [String]?
}

struct SessionDetail: Codable {
    var sessionId: String
    var card: Card?
    var transcript: String?
    var transcriptTruncated: Bool?
}

struct Digest: Codable {
    var createdAt: String?
    var nCards: Int?
    var status: String?
    var keyDecisions: [String]?
    var openThreads: [String]?
    var tech: [String]?
}

struct ScopedFact: Codable, Hashable {
    var scope: String?
    var text: String
}

struct FocusSession: Codable, Identifiable, Hashable {
    var id: String
    var date: String?
    var title: String?
    var outcome: String?
}

struct FocusData: Codable {
    var project: String
    var digest: Digest?
    var facts: [ScopedFact]?
    var decisions: [Decision]?
    var sessions: [FocusSession]?
}

struct ChatResponse: Codable {
    var answer: String
    var sources: [SearchResult]
}

enum DateFmt {
    private static let iso = ISO8601DateFormatter()
    private static let isoFrac: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    static func parse(_ s: String?) -> Date? {
        guard let s else { return nil }
        return isoFrac.date(from: s) ?? iso.date(from: s)
    }

    static func day(_ s: String?) -> String {
        guard let d = parse(s) else { return String((s ?? "?").prefix(10)) }
        return d.formatted(date: .abbreviated, time: .omitted)
    }

    static func time(_ s: String?) -> String {
        guard let d = parse(s) else { return "" }
        return d.formatted(date: .omitted, time: .shortened)
    }
}
