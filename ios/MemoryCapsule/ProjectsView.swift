import SwiftUI

struct ProjectsView: View {
    @State private var projects: Load<[String]> = .idle

    var body: some View {
        NavigationStack {
            Group {
                switch projects {
                case .idle, .loading:
                    ProgressView("Loading projects…")
                case .failed(let msg):
                    ErrorBanner(message: msg) { Task { await load() } }
                case .loaded(let items) where items.isEmpty:
                    ContentUnavailableView("No projects yet", systemImage: "folder")
                case .loaded(let items):
                    List(items, id: \.self) { p in
                        NavigationLink(p) { FocusView(project: p) }
                    }
                    .refreshable { await load() }
                }
            }
            .navigationTitle("Projects")
            .task { if case .idle = projects { await load() } }
            .navigationDestination(for: String.self) { sessionID in
                SessionDetailView(sessionID: sessionID)
            }
        }
    }

    private func load() async {
        projects = .loading
        do {
            projects = .loaded(try await EnvironmentValues.makeClient().projects())
        } catch {
            projects = .failed(error.localizedDescription)
        }
    }
}

struct FocusView: View {
    let project: String
    @State private var focus: Load<FocusData> = .idle

    var body: some View {
        Group {
            switch focus {
            case .idle, .loading:
                ProgressView("Loading \(project)…")
            case .failed(let msg):
                ErrorBanner(message: msg) { Task { await load() } }
            case .loaded(let data):
                content(data)
            }
        }
        .navigationTitle(project)
        .task { if case .idle = focus { await load() } }
    }

    private func content(_ d: FocusData) -> some View {
        List {
            if let digest = d.digest {
                Section("Digest (\(digest.nCards ?? 0) sessions)") {
                    if let status = digest.status {
                        Text(status)
                    }
                }
                if let decisions = digest.keyDecisions, !decisions.isEmpty {
                    Section("Key decisions") {
                        ForEach(decisions, id: \.self) { Text($0).font(.subheadline) }
                    }
                }
                if let threads = digest.openThreads, !threads.isEmpty {
                    Section("Open threads") {
                        ForEach(threads, id: \.self) { t in
                            Label { Text(t).font(.subheadline) } icon: {
                                Image(systemName: "circle.dashed")
                                    .foregroundStyle(.orange)
                            }
                        }
                    }
                }
            }

            if let facts = d.facts, !facts.isEmpty {
                Section("Facts") {
                    ForEach(facts, id: \.text) { f in
                        VStack(alignment: .leading, spacing: 3) {
                            Text(f.text).font(.subheadline)
                            if let scope = f.scope {
                                TagChip(text: scope, tint: scope == "global" ? .teal : .secondary)
                            }
                        }
                    }
                }
            }

            if let decisions = d.decisions, !decisions.isEmpty {
                Section("Decisions") {
                    ForEach(decisions, id: \.self) { dec in
                        VStack(alignment: .leading, spacing: 3) {
                            Text(dec.text).font(.subheadline)
                            if let why = dec.why {
                                Text(why)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }

            if let sessions = d.sessions, !sessions.isEmpty {
                Section("Recent sessions") {
                    ForEach(sessions) { s in
                        NavigationLink(value: s.id) {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(s.title ?? s.id).font(.subheadline)
                                HStack(spacing: 6) {
                                    Text(DateFmt.day(s.date))
                                        .font(.caption2)
                                        .foregroundStyle(.tertiary)
                                    if let o = s.outcome {
                                        TagChip(text: o, tint: outcomeTint(o))
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        .refreshable { await load() }
    }

    private func load() async {
        focus = .loading
        do {
            focus = .loaded(try await EnvironmentValues.makeClient().focus(project))
        } catch {
            focus = .failed(error.localizedDescription)
        }
    }
}
