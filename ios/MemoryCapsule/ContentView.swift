import SwiftUI

struct ContentView: View {
    var body: some View {
        TabView {
            Tab("Home", systemImage: "gauge.with.dots.needle.50percent") {
                DashboardView()
            }
            Tab("Search", systemImage: "magnifyingglass") {
                SearchView()
            }
            Tab("Ask", systemImage: "bubble.left.and.text.bubble.right") {
                AskView()
            }
            Tab("Timeline", systemImage: "calendar.day.timeline.left") {
                TimelineView()
            }
            Tab("Projects", systemImage: "folder") {
                ProjectsView()
            }
        }
        .tabViewStyle(.sidebarAdaptable)
    }
}

#Preview {
    ContentView()
}
