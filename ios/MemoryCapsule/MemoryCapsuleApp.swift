import SwiftUI

@main
struct MemoryCapsuleApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

enum Defaults {
    static let serverURLKey = "serverURL"
    static let serverURL = "http://xMacPro.local:8765"
}

extension EnvironmentValues {
    /// Builds a client from the saved server URL; throws if the URL is malformed.
    static func makeClient() throws -> APIClient {
        let s = UserDefaults.standard.string(forKey: Defaults.serverURLKey) ?? Defaults.serverURL
        return try APIClient(baseString: s)
    }
}

/// Generic load state for a screenful of data.
enum Load<T> {
    case idle
    case loading
    case loaded(T)
    case failed(String)
}

struct ErrorBanner: View {
    let message: String
    let retry: () -> Void

    var body: some View {
        ContentUnavailableView {
            Label("Can't reach the capsule", systemImage: "wifi.exclamationmark")
        } description: {
            Text(message)
                .font(.footnote)
                .monospaced()
        } actions: {
            Button("Retry", action: retry)
                .buttonStyle(.borderedProminent)
        }
    }
}

struct TagChip: View {
    let text: String
    var tint: Color = .secondary

    var body: some View {
        Text(text)
            .font(.caption2)
            .padding(.horizontal, 7)
            .padding(.vertical, 2)
            .background(tint.opacity(0.15), in: Capsule())
            .foregroundStyle(tint)
    }
}

func outcomeTint(_ outcome: String?) -> Color {
    switch outcome {
    case "shipped": return .green
    case "abandoned": return .red
    case "blocked": return .orange
    default: return .secondary
    }
}

/// Picker over known projects, used by Search / Ask / Timeline.
struct ProjectFilterMenu: View {
    @Binding var selection: String?
    @State private var projects: [String] = []

    var body: some View {
        Menu {
            Picker("Project", selection: $selection) {
                Text("All projects").tag(String?.none)
                ForEach(projects, id: \.self) { p in
                    Text(p).tag(String?.some(p))
                }
            }
        } label: {
            Label(selection ?? "All projects",
                  systemImage: selection == nil ? "line.3.horizontal.decrease.circle"
                                                : "line.3.horizontal.decrease.circle.fill")
        }
        .task {
            if projects.isEmpty {
                projects = (try? await EnvironmentValues.makeClient().projects()) ?? []
            }
        }
    }
}
