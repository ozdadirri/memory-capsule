# Memory Capsule — iPhone & iPad app

Native SwiftUI client for the capsule REST API. iPhone gets a tab bar; iPad
gets an adaptable sidebar (same code, `.tabViewStyle(.sidebarAdaptable)`).

## Screens

- **Home** — catalog stats, knowledge-graph counts, service health, sync-now.
- **Search** — hybrid semantic + keyword search over facts and sessions.
- **Ask** — chat grounded in your memory (local Ollama models; slow but private).
- **Timeline** — sessions grouped by day, filterable by project.
- **Projects** — per-project focus: digest, key decisions, open threads, facts.
- Session detail (card + transcript), Facts (swipe to retire), Settings.

## Running it

1. On the Mac, expose the API on the LAN (default binds to localhost only):

   ```sh
   .venv/bin/capsule serve --host 0.0.0.0
   ```

2. Open `ios/MemoryCapsule.xcodeproj` in Xcode 16+, pick your team under
   Signing & Capabilities, select your iPhone/iPad, and Run. A free Apple ID
   works for on-device installs (re-sign every 7 days); no paid account needed.

3. In the app's Settings tab (gear on Home), set the server URL — it defaults
   to `http://xMacPro.local:8765`. For access away from home, put both devices
   on a Tailscale tailnet and use the Mac's tailnet name instead.

The API is unauthenticated by design (see `capsule/api.py`), so only expose it
on networks you trust.
