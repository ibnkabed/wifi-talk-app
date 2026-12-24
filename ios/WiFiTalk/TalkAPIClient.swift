import Foundation

/// The app's way to the computer, with the same calls the screens have always used.
///
/// Behind it there is no HTTP server: one TCP connection to the small WiFi Talk companion (`Companion`), which
/// only executes plain actions. There is no AI model anywhere, on the phone or on the computer.
struct TalkAPIClient: Sendable {
    let address: String
    let token: String

    init(address: String, token: String = "") throws {
        let normalized = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalized.isEmpty else { throw WiFiTalkError.invalidAddress }
        self.address = normalized
        self.token = token
    }

    @MainActor
    private func companion() async throws -> Companion {
        guard !token.isEmpty else { throw WiFiTalkError.notPaired }
        return try await Hub.ensure(address: address, token: token)
    }

    // MARK: pairing and health

    @MainActor
    func pair(pin: String) async throws -> PairResponse {
        let token = try await Hub.companion.connect(address: address, pin: pin, token: nil)
        Hub.address = address
        if case .connected(let name) = Hub.companion.state { return PairResponse(token: token, name: name) }
        return PairResponse(token: token, name: "PC")
    }

    @MainActor
    func health() async throws -> HealthResponse {
        let c = try await companion()
        try await c.run([["t": "ping"]])
        var name = "PC"
        if case .connected(let n) = c.state { name = n }
        return HealthResponse(ok: true, name: name)
    }

    // MARK: keyboard and mouse

    @MainActor
    func sendText(_ text: String) async throws {
        try await companion().run([["t": "text", "s": text]])
    }

    @MainActor
    func sendEdit(backspaces: Int, inserted: String) async throws {
        var actions: [[String: Any]] = Array(repeating: ["t": "keys", "k": "backspace"], count: max(0, backspaces))
        if !inserted.isEmpty { actions.append(["t": "text", "s": inserted]) }
        guard !actions.isEmpty else { return }
        try await companion().run(actions)
    }

    @MainActor
    func sendKey(_ key: String, modifiers: [String] = [], count: Int = 1) async throws {
        let combo = (modifiers + [key]).joined(separator: "+")
        try await companion().run(Array(repeating: ["t": "keys", "k": combo], count: max(1, min(count, 50))))
    }

    @MainActor
    func sendCombo(_ key: String, modifiers: [String]) async throws {
        try await companion().run([["t": "keys", "k": (modifiers + [key.lowercased()]).joined(separator: "+")]])
    }

    @MainActor
    func sendInput(_ commands: [RemoteInputCommand]) async throws {
        for command in commands {
            switch command {
            case .edit(let backspaces, let inserted): try await sendEdit(backspaces: backspaces, inserted: inserted)
            case .text(let text): try await sendText(text)
            case .key(let key, let modifiers, let count): try await sendKey(key, modifiers: modifiers, count: count)
            case .combo(let key, let modifiers): try await sendCombo(key, modifiers: modifiers)
            }
        }
    }

    /// One trackpad batch, without waiting for an answer (the companion answers only a failure).
    @MainActor
    func sendMouse(_ events: [MouseEvent]) async throws {
        try await companion().send(events.map(\.payload))
    }

    @MainActor
    func setClipboard(_ text: String) async throws {
        try await companion().run([["t": "clip", "s": text]])
    }

    @MainActor
    func getClipboard() async throws -> String {
        try await companion().run([["t": "getclip"]])["clip"] as? String ?? ""
    }

    @MainActor
    func power(_ action: String) async throws {
        try await companion().run([["t": "power", "s": action]])
    }

    // MARK: the shared folder (Downloads/WiFi Talk on the computer)

    @MainActor
    func listFiles(_ relative: String = "") async throws -> RemoteFileListing {
        let reply = try await companion().run([["t": "ls", "s": relative]])
        guard let listing = reply["listing"],
              let data = try? JSONSerialization.data(withJSONObject: listing),
              let decoded = try? JSONDecoder().decode(RemoteFileListing.self, from: data) else {
            throw WiFiTalkError.invalidResponse
        }
        return decoded
    }

    @MainActor
    func downloadFile(_ file: RemoteFile, into directory: URL,
                      progress: @escaping @Sendable (Double) -> Void) async throws -> URL {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let target = directory.appendingPathComponent(file.name)
        try? FileManager.default.removeItem(at: target)
        FileManager.default.createFile(atPath: target.path, contents: nil)
        let handle = try FileHandle(forWritingTo: target)
        let c = try await companion()
        var received = 0
        let total = max(1, file.size)
        c.onFileChunk = { data in
            handle.write(data)
            received += data.count
            progress(min(1, Double(received) / Double(total)))
        }
        defer { c.onFileChunk = nil; try? handle.close() }
        try await c.run([["t": "get", "s": file.path]])
        return target
    }

    @MainActor
    func uploadFile(at fileURL: URL, name: String, subpath: String = "",
                    progress: @escaping @Sendable (Double) -> Void) async throws -> UploadedFile {
        let c = try await companion()
        try await c.run([["t": "put", "s": name, "sub": subpath]])
        let handle = try FileHandle(forReadingFrom: fileURL)
        defer { try? handle.close() }
        let total = max(1, (try? FileManager.default.attributesOfItem(atPath: fileURL.path)[.size] as? Int) ?? 1)
        var sent = 0
        while let chunk = try handle.read(upToCount: 256 * 1024), !chunk.isEmpty {
            try await c.sendFileChunk(chunk)
            sent += chunk.count
            progress(min(1, Double(sent) / Double(total)))
        }
        let reply = try await c.run([["t": "putend"]])
        guard let file = reply["file"] as? [String: Any] else { throw WiFiTalkError.invalidResponse }
        return UploadedFile(ok: true, name: file["name"] as? String ?? name, path: file["path"] as? String ?? name,
                            size: (file["size"] as? NSNumber)?.intValue ?? sent)
    }

    // MARK: the phone as the computer's microphone, the computer's sound on the phone

    @MainActor
    func startMic(sampleRate: Int, voiceProcessing: Bool) async throws -> MicStartResult {
        do {
            let reply = try await companion().run([["t": "mic", "on": true]])
            return MicStartResult(ok: true, device: reply["device"] as? String ?? "CABLE Input", channels: 1,
                                  sampleRate: 48_000, voiceProcessing: true)
        } catch {
            if error.localizedDescription == "no_virtual_cable" {
                throw WiFiTalkError.server("To use the iPhone as the computer's microphone, install the free VB-CABLE driver on the computer (or BlackHole on a Mac), then restart WiFi Talk there")
            }
            throw error
        }
    }

    /// float32 mono 48 kHz, as the microphone streamer has always produced it.
    @MainActor
    func sendMicChunk(_ data: Data, sequence: Int, sampleOffset: Int, sampleCount: Int) async throws {
        try await companion().sendMicrophone(data)
    }

    @MainActor
    func stopMic() async throws {
        try await companion().run([["t": "mic", "on": false]])
    }

    @MainActor
    func startSpeaker() async throws -> SpeakerStartResult {
        Hub.speakerAudio.clear()
        try await companion().run([["t": "speaker", "on": true]])
        return SpeakerStartResult(ok: true, session: "tcp", device: "Computer", sampleRate: 48_000, channels: 2)
    }

    /// The computer's sound arrives on its own as it plays (float32 stereo 48 kHz); this hands over what came,
    /// or nothing after a quiet moment.
    func speakerChunk(session: String, cushionMilliseconds: Int) async throws -> Data {
        await Hub.speakerAudio.next(timeout: 1.0)
    }

    @MainActor
    func stopSpeaker(session: String) async throws {
        try await companion().run([["t": "speaker", "on": false]])
        Hub.speakerAudio.clear()
    }
}

/// The one connection to the companion, shared by every screen.
@MainActor
enum Hub {
    static let companion: Companion = {
        let c = Companion()
        c.onSpeakerAudio = { Hub.speakerAudio.push($0) }
        return c
    }()
    static var address = ""
    nonisolated static let speakerAudio = ChunkQueue()

    static func ensure(address: String, token: String) async throws -> Companion {
        var waited = 0
        while case .connecting = companion.state, waited < 100 {
            try await Task.sleep(nanoseconds: 100_000_000)
            waited += 1
        }
        if companion.isConnected && self.address == address { return companion }
        _ = try await companion.connect(address: address, pin: nil, token: token)
        self.address = address
        return companion
    }
}

/// Computer sound waiting for the speaker streamer: pushed by the connection, pulled by the streamer.
final class ChunkQueue: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [Data] = []
    private var waiter: (id: Int, c: CheckedContinuation<Data, Never>)?
    private var nextID = 0

    func push(_ data: Data) {
        lock.lock()
        if let w = waiter {
            waiter = nil
            lock.unlock()
            w.c.resume(returning: data)
            return
        }
        items.append(data)
        if items.count > 250 { items.removeFirst(items.count - 250) }
        lock.unlock()
    }

    func next(timeout: Double) async -> Data {
        await withCheckedContinuation { (c: CheckedContinuation<Data, Never>) in
            lock.lock()
            if !items.isEmpty {
                var all = Data()
                for item in items { all.append(item) }
                items.removeAll()
                lock.unlock()
                c.resume(returning: all)
                return
            }
            if let old = waiter { old.c.resume(returning: Data()) }
            nextID += 1
            let id = nextID
            waiter = (id, c)
            lock.unlock()
            DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { [weak self] in
                guard let self else { return }
                self.lock.lock()
                if let w = self.waiter, w.id == id {
                    self.waiter = nil
                    self.lock.unlock()
                    w.c.resume(returning: Data())
                } else {
                    self.lock.unlock()
                }
            }
        }
    }

    func clear() {
        lock.lock()
        items.removeAll()
        lock.unlock()
    }
}
