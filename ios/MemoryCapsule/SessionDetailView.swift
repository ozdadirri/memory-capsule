import SwiftUI

struct SessionDetailView: View {
    let sessionID: String
    @State private var detail: Load<SessionDetail> = .idle
    @State private var showTranscript = false

    var body: some View {
        Group {
            switch detail {
            case .idle, .loading:
                ProgressView("Loading session…")
            case .failed(let msg):
                ErrorBanner(message: msg) { Task { await load() } }
            case .loaded(let d):
                content(d)
            }
        }
        .navigationTitle("Session")
        .navigationBarTitleDisplayMode(.inline)
        .task { if case .idle = detail { await load() } }
    }

    private func content(_ d: SessionDetail) -> some View {
        List {
            if let card = d.card {
                Section {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(card.title)
                            .font(.headline)
                        HStack(spacing: 6) {
                            if let p = card.project { TagChip(text: p, tint: .blue) }
                            if let o = card.outcome { TagChip(text: o, tint: outcomeTint(o)) }
                            ForEach(card.tags ?? [], id: \.self) { TagChip(text: $0) }
                        }
                    }
                    Text(card.narrative)
                        .font(.subheadline)
                        .textSelection(.enabled)
                }

                if let decisions = card.decisions, !decisions.isEmpty {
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

                if let facts = card.facts, !facts.isEmpty {
                    Section("Facts extracted") {
                        ForEach(facts, id: \.self) { f in
                            VStack(alignment: .leading, spacing: 3) {
                                Text(f.text).font(.subheadline)
                                HStack(spacing: 6) {
                                    if let t = f.topic { TagChip(text: t) }
                                    if let s = f.scope {
                                        TagChip(text: s, tint: s == "global" ? .teal : .secondary)
                                    }
                                }
                            }
                        }
                    }
                }

                if let tech = card.tech, !tech.isEmpty {
                    Section("Tech") {
                        FlowChips(items: tech)
                    }
                }
            } else {
                Section {
                    Text("No memory card for this session.")
                        .foregroundStyle(.secondary)
                }
            }

            Section {
                DisclosureGroup("Transcript", isExpanded: $showTranscript) {
                    if let t = d.transcript {
                        Text(t)
                            .font(.caption.monospaced())
                            .textSelection(.enabled)
                        if d.transcriptTruncated == true {
                            Text("(truncated)")
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                        }
                    } else {
                        Text("No transcript available.")
                            .foregroundStyle(.secondary)
                    }
                }
            }

            Section {
                Text(sessionID)
                    .font(.caption2.monospaced())
                    .foregroundStyle(.tertiary)
                    .textSelection(.enabled)
            }
        }
    }

    private func load() async {
        detail = .loading
        do {
            detail = .loaded(try await EnvironmentValues.makeClient().session(sessionID, raw: true))
        } catch {
            detail = .failed(error.localizedDescription)
        }
    }
}

/// Simple wrapping chip row.
struct FlowChips: View {
    let items: [String]

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 90), alignment: .leading)],
                  alignment: .leading, spacing: 6) {
            ForEach(items, id: \.self) { TagChip(text: $0, tint: .indigo) }
        }
    }
}
