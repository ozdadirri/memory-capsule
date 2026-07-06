import SwiftUI

struct TimelineView: View {
    @State private var entries: Load<[TimelineEntry]> = .idle
    @State private var project: String?

    private var grouped: [(day: String, items: [TimelineEntry])] {
        guard case .loaded(let items) = entries else { return [] }
        let byDay = Dictionary(grouping: items.reversed()) { DateFmt.day($0.startedAt) }
        // items come sorted ascending; reversed puts newest first, then sort groups
        return byDay
            .sorted { (DateFmt.parse($0.value.first?.startedAt) ?? .distantPast)
                    > (DateFmt.parse($1.value.first?.startedAt) ?? .distantPast) }
            .map { (day: $0.key, items: $0.value) }
    }

    var body: some View {
        NavigationStack {
            Group {
                switch entries {
                case .idle, .loading:
                    ProgressView("Loading timeline…")
                case .failed(let msg):
                    ErrorBanner(message: msg) { Task { await load() } }
                case .loaded(let items) where items.isEmpty:
                    ContentUnavailableView("No sessions yet", systemImage: "calendar")
                case .loaded:
                    List {
                        ForEach(grouped, id: \.day) { group in
                            Section(group.day) {
                                ForEach(group.items) { entry in
                                    row(entry)
                                }
                            }
                        }
                    }
                    .refreshable { await load() }
                }
            }
            .navigationTitle("Timeline")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    ProjectFilterMenu(selection: $project)
                }
            }
            .onChange(of: project) { Task { await load() } }
            .task { if case .idle = entries { await load() } }
            .navigationDestination(for: String.self) { sessionID in
                SessionDetailView(sessionID: sessionID)
            }
        }
    }

    @ViewBuilder
    private func row(_ entry: TimelineEntry) -> some View {
        if entry.cardStatus == "ok" {
            NavigationLink(value: entry.sessionId) { rowBody(entry) }
        } else {
            rowBody(entry)
        }
    }

    private func rowBody(_ entry: TimelineEntry) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(entry.cardStatus == "trivial" ? "(trivial session)" : entry.displayTitle)
                .font(.subheadline)
                .foregroundStyle(entry.cardStatus == "trivial" ? .secondary : .primary)
            HStack(spacing: 6) {
                Text(DateFmt.time(entry.startedAt))
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                TagChip(text: entry.source, tint: entry.source == "claude" ? .orange : .blue)
                if let p = entry.project { TagChip(text: p) }
                if let o = entry.outcome { TagChip(text: o, tint: outcomeTint(o)) }
            }
        }
        .padding(.vertical, 2)
    }

    private func load() async {
        entries = .loading
        do {
            entries = .loaded(try await EnvironmentValues.makeClient().timeline(project: project))
        } catch {
            entries = .failed(error.localizedDescription)
        }
    }
}
