import SwiftUI

struct SearchView: View {
    @State private var query = ""
    @State private var project: String?
    @State private var results: Load<[SearchResult]> = .idle

    var body: some View {
        NavigationStack {
            Group {
                switch results {
                case .idle:
                    ContentUnavailableView("Search your memory",
                                           systemImage: "magnifyingglass",
                                           description: Text("Facts and sessions, hybrid semantic + keyword search."))
                case .loading:
                    ProgressView("Searching…")
                case .failed(let msg):
                    ErrorBanner(message: msg) { Task { await run() } }
                case .loaded(let items) where items.isEmpty:
                    ContentUnavailableView.search(text: query)
                case .loaded(let items):
                    List(items) { r in
                        ResultRow(result: r)
                    }
                }
            }
            .navigationTitle("Search")
            .searchable(text: $query, prompt: "What do you remember about…")
            .onSubmit(of: .search) { Task { await run() } }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    ProjectFilterMenu(selection: $project)
                }
            }
            .navigationDestination(for: String.self) { sessionID in
                SessionDetailView(sessionID: sessionID)
            }
        }
    }

    private func run() async {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { return }
        results = .loading
        do {
            results = .loaded(try await EnvironmentValues.makeClient().search(q, project: project))
        } catch {
            results = .failed(error.localizedDescription)
        }
    }
}

struct ResultRow: View {
    let result: SearchResult

    var body: some View {
        if result.kind == "session", let sid = result.sessionId {
            NavigationLink(value: sid) { sessionBody }
        } else {
            factBody
        }
    }

    private var sessionBody: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(result.title ?? "Untitled session")
                .font(.headline)
            Text(result.text ?? "")
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .lineLimit(3)
            HStack(spacing: 6) {
                TagChip(text: "session", tint: .purple)
                if let p = result.project { TagChip(text: p) }
                Text(DateFmt.day(result.date))
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(.vertical, 2)
    }

    private var factBody: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(result.text ?? "")
                .font(.subheadline)
            HStack(spacing: 6) {
                TagChip(text: "fact", tint: .teal)
                if let t = result.topic { TagChip(text: t) }
                if let p = result.project { TagChip(text: p) }
            }
        }
        .padding(.vertical, 2)
    }
}
