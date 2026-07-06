import SwiftUI

struct FactsView: View {
    @State private var facts: Load<[Fact]> = .idle
    @State private var scope = "all"    // all | global | project
    @State private var retireError: String?

    private var filtered: [Fact] {
        guard case .loaded(let items) = facts else { return [] }
        return items
    }

    var body: some View {
        Group {
            switch facts {
            case .idle, .loading:
                ProgressView("Loading facts…")
            case .failed(let msg):
                ErrorBanner(message: msg) { Task { await load() } }
            case .loaded(let items) where items.isEmpty:
                ContentUnavailableView("No facts", systemImage: "text.badge.xmark")
            case .loaded:
                List {
                    ForEach(filtered) { fact in
                        row(fact)
                    }
                }
                .refreshable { await load() }
            }
        }
        .navigationTitle("Facts")
        .toolbar {
            ToolbarItem(placement: .principal) {
                Picker("Scope", selection: $scope) {
                    Text("All").tag("all")
                    Text("Global").tag("global")
                    Text("Project").tag("project")
                }
                .pickerStyle(.segmented)
            }
        }
        .onChange(of: scope) { Task { await load() } }
        .task { if case .idle = facts { await load() } }
        .alert("Couldn't retire fact", isPresented: .init(
            get: { retireError != nil }, set: { if !$0 { retireError = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(retireError ?? "")
        }
    }

    private func row(_ fact: Fact) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(fact.text)
                .font(.subheadline)
            HStack(spacing: 6) {
                if let t = fact.topic { TagChip(text: t) }
                if let s = fact.scope {
                    TagChip(text: s, tint: s == "global" ? .teal : .secondary)
                }
                if let p = fact.project { TagChip(text: p, tint: .blue) }
            }
        }
        .padding(.vertical, 2)
        .swipeActions {
            Button("Retire", systemImage: "archivebox", role: .destructive) {
                Task { await retire(fact) }
            }
        }
    }

    private func load() async {
        facts = .loading
        do {
            let s = scope == "all" ? nil : scope
            facts = .loaded(try await EnvironmentValues.makeClient().facts(scope: s))
        } catch {
            facts = .failed(error.localizedDescription)
        }
    }

    private func retire(_ fact: Fact) async {
        do {
            try await EnvironmentValues.makeClient().retireFact(fact.text)
            if case .loaded(var items) = facts {
                items.removeAll { $0.text == fact.text }
                facts = .loaded(items)
            }
        } catch {
            retireError = error.localizedDescription
        }
    }
}
