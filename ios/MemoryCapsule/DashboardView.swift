import SwiftUI

struct DashboardView: View {
    @State private var stats: Load<Stats> = .idle
    @State private var services: [Service] = []
    @State private var syncing = false
    @State private var actionMessage: String?

    var body: some View {
        NavigationStack {
            Group {
                switch stats {
                case .idle, .loading:
                    ProgressView("Connecting…")
                case .failed(let msg):
                    ErrorBanner(message: msg) { Task { await load() } }
                case .loaded(let s):
                    dashboard(s)
                }
            }
            .navigationTitle("Memory Capsule")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    NavigationLink {
                        SettingsView()
                    } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
            .task { if case .idle = stats { await load() } }
        }
    }

    private func dashboard(_ s: Stats) -> some View {
        List {
            Section("Catalog") {
                LabeledContent("Sessions", value: "\(s.sessionsTotal)")
                ForEach(s.bySource.sorted(by: { $0.key < $1.key }), id: \.key) { k, v in
                    LabeledContent("from \(k)", value: "\(v)")
                }
                ForEach(s.cards.sorted(by: { $0.key < $1.key }), id: \.key) { k, v in
                    LabeledContent("cards \(k)", value: "\(v)")
                }
                if s.errors > 0 {
                    LabeledContent("ingest errors", value: "\(s.errors)")
                        .foregroundStyle(.red)
                }
            }

            Section("Knowledge graph") {
                ForEach(s.graph.sorted(by: { $0.value > $1.value }), id: \.key) { k, v in
                    LabeledContent(k, value: "\(v)")
                }
            }

            Section("Services") {
                ForEach(services) { svc in
                    ServiceRow(service: svc)
                }
            }

            Section {
                Button {
                    Task { await runSync() }
                } label: {
                    if syncing {
                        HStack {
                            ProgressView()
                            Text("Syncing… this can take a few minutes")
                        }
                    } else {
                        Label("Sync now", systemImage: "arrow.triangle.2.circlepath")
                    }
                }
                .disabled(syncing)

                NavigationLink("All facts") { FactsView() }
            }

            if let actionMessage {
                Section {
                    Text(actionMessage)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .refreshable { await load() }
    }

    private func load() async {
        stats = .loading
        do {
            let client = try EnvironmentValues.makeClient()
            async let s = client.stats()
            async let svcs = client.services()
            stats = .loaded(try await s)
            services = try await svcs
        } catch {
            stats = .failed(error.localizedDescription)
        }
    }

    private func runSync() async {
        syncing = true
        actionMessage = nil
        defer { syncing = false }
        do {
            let client = try EnvironmentValues.makeClient()
            try await client.serviceAction("sync-job", "run")
            actionMessage = "Sync finished."
            await load()
        } catch {
            actionMessage = "Sync failed: \(error.localizedDescription)"
        }
    }
}

private struct ServiceRow: View {
    let service: Service

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Circle()
                    .fill(service.status == "running" ? .green
                          : service.status == "stopped" ? .red : .orange)
                    .frame(width: 9, height: 9)
                Text(service.name)
                    .font(.headline)
            }
            Text(service.detail)
                .font(.caption)
                .foregroundStyle(.secondary)
            if let models = service.models, !models.isEmpty {
                HStack(spacing: 4) {
                    ForEach(models.sorted(by: { $0.key < $1.key }), id: \.key) { role, model in
                        TagChip(text: "\(role): \(model)", tint: .blue)
                    }
                }
            }
        }
        .padding(.vertical, 2)
    }
}
