import SwiftUI

/// The support page, then what the app is, its source, and the copyright line.
struct AboutSection: View {
    var body: some View {
        Section {
            Link(destination: Support.url) { Label("Support", systemImage: "text.bubble") }
        }
        Section("About") {
            Text("WiFi Talk turns your iPhone into your Windows or Mac computer's keyboard, trackpad, microphone and speaker, over your Wi-Fi.")
                .font(.callout)
            Link("Source code on GitHub", destination: URL(string: "https://github.com/ibnkabed/wifi-talk-app")!)
            Text("Copyright (c) 2026 IbnKabed")
                .font(.caption)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .environment(\.layoutDirection, .leftToRight)
        }
    }
}
