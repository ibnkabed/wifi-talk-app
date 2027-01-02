import SwiftUI

/// Where the computer's part of WiFi Talk is found. The addresses are fixed: the page behind them sends each
/// computer to the right place.
enum ComputerApp {
    static let windows = URL(string: "https://wifi-talk.pages.dev/get/windows")!
    static let mac = URL(string: "https://wifi-talk.pages.dev/get/mac")!
}

/// The user's choice of computer: each row opens its page or sends its address to the computer.
struct ComputerAppRows: View {
    var body: some View {
        row("WiFi Talk for Windows", ComputerApp.windows, "get-windows")
        row("WiFi Talk for Mac", ComputerApp.mac, "get-mac")
    }

    private func row(_ title: String, _ url: URL, _ id: String) -> some View {
        HStack {
            Link(title, destination: url).accessibilityIdentifier(id)
            Spacer()
            ShareLink(item: url) { Image(systemName: "square.and.arrow.up") }
                .accessibilityLabel("Send the \(title) link")
        }
        .buttonStyle(.borderless)
    }
}
