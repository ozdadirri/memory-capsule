import SwiftUI

struct AskView: View {
    @State private var question = ""
    @State private var project: String?
    @State private var asking = false
    @State private var response: ChatResponse?
    @State private var errorMessage: String?
    @FocusState private var focused: Bool

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if let response {
                            answerCard(response)
                        } else if asking {
                            HStack {
                                ProgressView()
                                Text("Thinking with local models — can take a minute…")
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                            .frame(maxWidth: .infinity, alignment: .center)
                            .padding(.top, 40)
                        } else if let errorMessage {
                            ErrorBanner(message: errorMessage) { Task { await ask() } }
                        } else {
                            ContentUnavailableView(
                                "Ask your memory",
                                systemImage: "bubble.left.and.text.bubble.right",
                                description: Text("Answers are grounded in your own sessions and facts, generated fully locally."))
                                .padding(.top, 40)
                        }
                    }
                    .padding()
                }

                Divider()
                HStack(spacing: 8) {
                    TextField("e.g. why did we pick Neo4j?", text: $question, axis: .vertical)
                        .textFieldStyle(.roundedBorder)
                        .lineLimit(1...4)
                        .focused($focused)
                        .onSubmit { Task { await ask() } }
                    Button {
                        Task { await ask() }
                    } label: {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.title2)
                    }
                    .disabled(asking || question.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                .padding()
            }
            .navigationTitle("Ask")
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

    private func answerCard(_ r: ChatResponse) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(.init(r.answer))   // render lightweight markdown
                .textSelection(.enabled)

            if !r.sources.isEmpty {
                Text("Sources")
                    .font(.headline)
                ForEach(Array(r.sources.enumerated()), id: \.offset) { i, src in
                    HStack(alignment: .top, spacing: 8) {
                        Text("[\(i + 1)]")
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)
                        if src.kind == "session", let sid = src.sessionId {
                            NavigationLink(value: sid) {
                                Text(src.title ?? src.text ?? sid)
                                    .font(.caption)
                                    .multilineTextAlignment(.leading)
                            }
                        } else {
                            Text(src.text ?? "")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func ask() async {
        let q = question.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty, !asking else { return }
        asking = true
        response = nil
        errorMessage = nil
        focused = false
        defer { asking = false }
        do {
            response = try await EnvironmentValues.makeClient().chat(q, project: project)
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
