import Foundation
import UIKit

@MainActor
final class AppModel: ObservableObject {
    @Published var address: String
    @Published var pin = ""
    @Published private(set) var token: String
    @Published private(set) var isBusy = false
    @Published private(set) var isConnected = false
    @Published private(set) var isMainConnected = false
    @Published private(set) var isComputerMicActive = false
    @Published private(set) var computerMicDevice = ""
    @Published private(set) var isComputerSpeakerActive = false
    @Published private(set) var computerSpeakerDevice = ""
    @Published private(set) var message = ""
    @Published private(set) var isSpeakerStereo = false
    /// The clipboard button's slots, edited in the settings and saved as typed.
    @Published var pasteSnippets: [PasteSnippet] = PasteSnippetStore.read() {
        didSet { PasteSnippetStore.save(pasteSnippets) }
    }

    private let micStreamer = MicStreamer()
    private let speakerStreamer = SpeakerStreamer()
    private let defaults = UserDefaults.standard
    private var inputTail: Task<Void, Never>?
    private var connectionFailureCount = 0
    private var mouseQueue: [MouseEvent] = []
    private var isMouseInFlight = false
    private var lastMouseErrorAt: Date?
    /// The paired computer is a Mac; remembered, so the right keys show before the connection is back.
    @Published private(set) var isMac = false

    init() {
        address = defaults.string(forKey: "wifiTalkAddress") ?? ""
        token = defaults.string(forKey: "wifiTalkToken") ?? ""
        isMac = defaults.bool(forKey: "wifiTalkIsMac")
    }

    var isPaired: Bool { !address.isEmpty && !token.isEmpty }
    var connectionLabel: String {
        isMainConnected ? L("Connected") : L("Not connected")
    }

    private func client(withToken: Bool = true) throws -> TalkAPIClient {
        try TalkAPIClient(address: address, token: withToken ? token : "")
    }

    /// The same companion and the same pairing, handed to the files sheet.
    func transferClient() throws -> TalkAPIClient {
        try client()
    }

    func pair() async {
        await perform {
            let response = try await self.client(withToken: false).pair(pin: self.pin)
            self.token = response.token
            self.defaults.set(self.address, forKey: "wifiTalkAddress")
            self.defaults.set(response.token, forKey: "wifiTalkToken")
            self.pin = ""
            self.noteComputer()
            self.message = "Connected to the computer"
        }
    }

    func checkConnection() async {
        guard isPaired else {
            isMainConnected = false
            refreshOverallConnection()
            return
        }
        do {
            let response = try await client().health()
            if response.ok { markConnectionSucceeded() }
            else { markConnectionFailed() }
        } catch {
            markConnectionFailed()
        }
    }

    private func noteComputer() {
        guard isMac != Hub.companion.isMac else { return }
        isMac = Hub.companion.isMac
        defaults.set(isMac, forKey: "wifiTalkIsMac")
    }

    private func markConnectionSucceeded() {
        noteComputer()
        connectionFailureCount = 0
        isMainConnected = true
        refreshOverallConnection()
    }

    private func markConnectionFailed() {
        connectionFailureCount += 1
        if connectionFailureCount >= 3 {
            isMainConnected = false
        }
        refreshOverallConnection()
    }

    private func refreshOverallConnection() {
        isConnected = isMainConnected
    }

    /// Re-checks the link and says the answer out loud. The connection used to
    /// be a passive pill in the header; now it is a button, so a tap has to do
    /// something more than change a colour the user is already looking at.
    func reportConnection() async {
        await checkConnection()
        message = isConnected
            ? "\(connectionLabel) — \(address)"
            : "Can't reach the computer at \(address)"
    }

    func forgetPairing() {
        token = ""
        isMainConnected = false
        refreshOverallConnection()
        defaults.removeObject(forKey: "wifiTalkToken")
        Hub.companion.disconnect()
        message = ""
    }

    /// The clipboard button in the header: types a saved text into the
    /// computer's active window through the same queue as the text box, so it
    /// never goes near a model.
    func pasteSnippet(_ snippet: PasteSnippet) {
        guard snippet.isFilled else { return }
        enqueueInput([.edit(backspaces: 0, inserted: snippet.text)])
        message = "Pasted: \(snippet.title)"
    }

    @discardableResult
    func queueLiveEdit(from oldValue: String, to newValue: String, modifiers: [String] = []) -> Bool {
        guard oldValue != newValue else { return false }
        let oldCharacters = Array(oldValue)
        let newCharacters = Array(newValue)
        var prefix = 0
        while prefix < oldCharacters.count,
              prefix < newCharacters.count,
              oldCharacters[prefix] == newCharacters[prefix] {
            prefix += 1
        }
        // Everything from the first changed character to the end is resent.
        //
        // The PC does not know where this editor's caret is. The wire carries a
        // count of backspaces and the text to insert, and Windows applies both
        // at its own caret, which sits at the end of what was typed. Trimming a
        // shared suffix produced a diff that was right about the string and
        // wrong about the place: putting a fatha on the first letter of a nine
        // letter sentence sent one backspace and one letter, so the PC ate the
        // last letter of the sentence and hung the fatha on the end of it.
        // Tashkeel is where this shows, because a diacritic is by definition
        // applied to a letter that is already written and rarely the last one.
        let removedCount = oldCharacters.count - prefix
        let inserted = newCharacters.count > prefix ? String(newCharacters[prefix...]) : ""
        let insertedCharacters = Array(inserted)
        let comboMode = !Set(modifiers).isDisjoint(with: ["ctrl", "alt", "cmd"])
        let isCombo = comboMode
            && insertedCharacters.count == 1
            && insertedCharacters[0].asciiValue != nil
            && (insertedCharacters[0].isLetter || insertedCharacters[0].isNumber)
        var commands: [RemoteInputCommand] = []
        if modifiers.isEmpty {
            commands.append(.edit(backspaces: removedCount, inserted: inserted))
        } else {
            if removedCount > 0 {
                commands.append(.key("backspace", modifiers: modifiers, count: removedCount))
            }
            if isCombo {
                commands.append(.combo(inserted, modifiers: modifiers))
            } else {
                let parts = inserted.split(separator: "\n", omittingEmptySubsequences: false)
                for (index, part) in parts.enumerated() {
                    if index > 0 {
                        commands.append(.key("enter", modifiers: modifiers, count: 1))
                    }
                    if !part.isEmpty {
                        commands.append(.text(String(part)))
                    }
                }
            }
        }
        enqueueInput(commands)
        return isCombo
    }

    func sendKey(_ key: String, modifiers: [String] = [], count: Int = 1) {
        enqueueInput([.key(key, modifiers: modifiers, count: count)])
    }

    func sendCombo(_ key: String, modifiers: [String]) {
        enqueueInput([.combo(key, modifiers: modifiers)])
    }

    private func enqueueInput(_ commands: [RemoteInputCommand]) {
        let previous = inputTail
        inputTail = Task { [weak self, previous] in
            _ = await previous?.result
            guard let self else { return }
            do {
                try await self.client().sendInput(commands)
                self.markConnectionSucceeded()
            } catch {
                self.markConnectionFailed()
                self.message = error.localizedDescription
            }
        }
    }

    // MARK: - Trackpad

    /// The trackpad's own path to the companion, deliberately separate from
    /// `enqueueInput`.
    ///
    /// Two reasons it does not share the keyboard queue. A stroke produces
    /// pointer packets orders of magnitude faster than a typist produces
    /// keystrokes, and behind one serial queue a single slow keystroke would
    /// stall the pointer.
    ///
    /// Only one request is ever in flight. Whatever the finger does while it is
    /// out is folded into the next batch, so the pointer is self-clocking: it
    /// sends as fast as the network answers and no faster, and it never builds
    /// a backlog of stale movement.
    func moveCursor(dx: Double, dy: Double) {
        if case .move(let x, let y) = mouseQueue.last {
            mouseQueue[mouseQueue.count - 1] = .move(dx: x + dx, dy: y + dy)
        } else {
            mouseQueue.append(.move(dx: dx, dy: dy))
        }
        pumpMouse()
    }

    func scrollCursor(dx: Double, dy: Double) {
        if case .scroll(let x, let y) = mouseQueue.last {
            mouseQueue[mouseQueue.count - 1] = .scroll(dx: x + dx, dy: y + dy)
        } else {
            mouseQueue.append(.scroll(dx: dx, dy: dy))
        }
        pumpMouse()
    }

    func clickMouse(_ button: String, count: Int = 1) {
        mouseQueue.append(.click(button: button, count: count))
        pumpMouse()
    }

    func setMouseButton(_ button: String, down: Bool) {
        mouseQueue.append(.button(button, down: down))
        pumpMouse()
    }

    private func pumpMouse() {
        guard isPaired else {
            mouseQueue.removeAll()
            return
        }
        guard !isMouseInFlight, !mouseQueue.isEmpty else { return }
        let batch = Array(mouseQueue.prefix(64))
        mouseQueue.removeFirst(batch.count)
        isMouseInFlight = true
        Task { [weak self] in
            guard let self else { return }
            do {
                try await self.client().sendMouse(batch)
                // Only when it would actually change: this runs many times a
                // second, and republishing an unchanged value would redraw the
                // whole screen on every packet.
                if !self.isMainConnected { self.markConnectionSucceeded() }
            } catch {
                self.reportMouseFailure(error)
            }
            self.isMouseInFlight = false
            self.pumpMouse()
        }
    }

    /// A pointer that cannot reach the computer says so once, not on every
    /// packet, and drops what it was carrying rather than replaying a stroke
    /// the user has already finished.
    private func reportMouseFailure(_ error: Error) {
        mouseQueue.removeAll()
        let now = Date()
        if let last = lastMouseErrorAt, now.timeIntervalSince(last) < 2 { return }
        lastMouseErrorAt = now
        message = "The mouse can't reach the computer: \(error.localizedDescription)"
    }

    func copyPhoneClipboardToPC() async {
        guard let text = UIPasteboard.general.string, !text.isEmpty else {
            message = "The iPhone clipboard is empty"
            return
        }
        await perform {
            try await self.client().setClipboard(text)
            self.message = "Copied the iPhone clipboard to the computer"
        }
    }

    func copyPCClipboardToPhone() async {
        await perform {
            let text = try await self.client().getClipboard()
            guard !text.isEmpty else {
                self.message = "The computer clipboard is empty"
                return
            }
            UIPasteboard.general.string = text
            self.message = "Copied the computer clipboard to the iPhone"
        }
    }


    /// Put the computer speaker back on whichever engine is now the right one.
    ///
    /// The echo canceller subtracts only what its own engine renders, so the
    /// two streams cannot sit on separate engines: the computer's own voice
    /// would reach the microphone uncancelled and go straight back, and a model
    /// listening at the other end would take its own reply for an answer. So
    /// whichever side is switched second, the speaker is rebuilt on the engine
    /// that matches: the microphone's while it runs, its own once it stops.
    private func rebuildSpeakerStream() async {
        guard isComputerSpeakerActive else { return }
        await speakerStreamer.stop()
        do {
            try await speakerStreamer.start(
                client: client(),
                hostEngine: micStreamer.voiceProcessingEngine
            )
            isSpeakerStereo = speakerStreamer.isStereoOutput
            computerSpeakerDevice = speakerStreamer.deviceName
        } catch {
            isComputerSpeakerActive = false
            computerSpeakerDevice = ""
            isSpeakerStereo = false
            message = "Computer sound stopped: \(error.localizedDescription)"
        }
    }

    func toggleComputerMic() async {
        if isComputerMicActive {
            // The speaker is riding on the microphone's engine; take it off
            // before that engine goes away, and put it back on its own after.
            if isComputerSpeakerActive { await speakerStreamer.stop() }
            await micStreamer.stop(keepSessionActive: false)
            isComputerMicActive = false
            computerMicDevice = ""
            message = micStreamer.lastError.isEmpty
                ? "Computer microphone stopped"
                : "Microphone stopped: \(micStreamer.lastError)"
            await rebuildSpeakerStream()
            return
        }
        await perform {
            if self.isComputerSpeakerActive { await self.speakerStreamer.stop() }
            try await self.micStreamer.start(client: self.client()) { [weak self] status, connected in
                guard let self else { return }
                self.isComputerMicActive = true
                if connected { self.markConnectionSucceeded() }
                self.message = status
            }
            self.isComputerMicActive = true
            self.computerMicDevice = self.micStreamer.deviceName
            self.message = "The iPhone is now the computer's microphone, with voice processing"
        }
        await rebuildSpeakerStream()
    }

    func toggleComputerSpeaker() async {
        if isComputerSpeakerActive {
            await speakerStreamer.stop()
            isComputerSpeakerActive = false
            computerSpeakerDevice = ""
            isSpeakerStereo = false
            message = "Computer sound stopped"
            return
        }
        await perform {
            try await self.speakerStreamer.start(
                client: self.client(),
                hostEngine: self.micStreamer.voiceProcessingEngine
            )
            self.isComputerSpeakerActive = true
            self.computerSpeakerDevice = self.speakerStreamer.deviceName
            self.isSpeakerStereo = self.speakerStreamer.isStereoOutput
            self.message = self.speakerStreamer.isStereoOutput
                ? "Computer sound is playing on the iPhone's top and bottom speakers"
                : "Computer sound is playing on the bottom speaker only, because the iPhone microphone is on"
        }
    }

    func power(_ action: String) async {
        await perform {
            try await self.client().power(action)
            self.message = action == "restart" ? "Restarting the computer…" : "Shutting down the computer…"
        }
    }


    private func perform(_ work: @escaping () async throws -> Void) async {
        isBusy = true
        defer { isBusy = false }
        do {
            try await work()
            markConnectionSucceeded()
        } catch {
            markConnectionFailed()
            message = error.localizedDescription
        }
    }
}
