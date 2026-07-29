import SwiftUI

struct SettingsView: View {
    @AppStorage(Defaults.serverURLKey) private var serverURL = Defaults.serverURL
    @State private var testResult: String?
    @State private var testing = false

    var body: some View {
        Form {
            Section {
                TextField("http://your-mac.local:8765", text: $serverURL)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .font(.body.monospaced())
            } header: {
                Text("Capsule server")
            } footer: {
                Text("Run `capsule serve --host 0.0.0.0` on your Mac, then use its .local hostname or LAN IP here. Both devices must be on the same network (or tailnet).")
            }

            Section {
                Button {
                    Task { await test() }
                } label: {
                    if testing {
                        HStack { ProgressView(); Text("Testing…") }
                    } else {
                        Label("Test connection", systemImage: "bolt.horizontal")
                    }
                }
                .disabled(testing)

                if let testResult {
                    Text(testResult)
                        .font(.footnote)
                        .foregroundStyle(testResult.hasPrefix("Connected") ? .green : .red)
                }
            }
        }
        .navigationTitle("Settings")
    }

    private func test() async {
        testing = true
        testResult = nil
        defer { testing = false }
        do {
            let stats = try await EnvironmentValues.makeClient().stats()
            testResult = "Connected — \(stats.sessionsTotal) sessions in the capsule."
        } catch {
            testResult = "Failed: \(error.localizedDescription)"
        }
    }
}
