// WiFi Talk companion for Mac.
//
// The Mac twin of windows/WiFiTalk.cs: an icon in the menu bar that listens on the local Wi-Fi network and does
// exactly what the paired phone tells it, nothing more. It makes no decisions and holds no AI model and no keys:
// the phone sends plain actions such as "type this text", "press cmd+t", "move the mouse".
//
// Built with the Swift compiler alone, with no package and no Xcode project: see build.sh.
//
// Protocol (the same as on Windows): one TCP connection per phone. Each frame is
// [1 byte type][4 bytes big-endian length][payload].
//   type 1 = JSON (both ways), type 2 = phone microphone audio (float32 mono 48 kHz),
//   type 3 = computer sound for the phone (float32 stereo interleaved, 48 kHz),
//   type 4 = a file being sent (either way; see Files).
// The first JSON frame must be {"hello":{"pin":"123456"}} or {"hello":{"token":"..."}}. The welcome carries
// "os":"mac", so the phone shows the Mac's keys.

import AppKit
import AVFoundation
import Carbon.HIToolbox
import CoreAudio
import CoreImage
import IOKit.pwr_mgt
import ServiceManagement

let port: UInt16 = 47831

struct Failure: LocalizedError {
    let text: String
    init(_ text: String) { self.text = text }
    var errorDescription: String? { text }
}

/// Runs `f` on the main thread and returns its result.
func onMain<T>(_ f: () throws -> T) rethrows -> T {
    Thread.isMainThread ? try f() : try DispatchQueue.main.sync(execute: f)
}

// ---------------------------------------------------------------- settings: the PIN and the paired phones

final class Store {
    private let file = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/WiFi Talk/settings.txt")
    private let gate = NSLock()
    private var savedPin = ""
    private var tokens = Set<String>()

    init() {
        for line in ((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(whereSeparator: \.isNewline) {
            if line.hasPrefix("pin=") { savedPin = String(line.dropFirst(4)) }
            else if line.hasPrefix("token=") { tokens.insert(String(line.dropFirst(6))) }
        }
        if savedPin.count != 6 { savedPin = Store.newPin(); save() }
    }

    // Swift's own random numbers come from the system's cryptographic generator.
    private static func newPin() -> String { String(format: "%06d", Int.random(in: 0..<1_000_000)) }

    static func newToken() -> String {
        Data((0..<24).map { _ in UInt8.random(in: 0...255) }).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
    }

    var pin: String { gate.withLock { savedPin } }
    var phoneCount: Int { gate.withLock { tokens.count } }
    func hasToken(_ t: String) -> Bool { gate.withLock { tokens.contains(t) } }
    func addToken(_ t: String) { gate.withLock { tokens.insert(t); save() } }

    /// A new PIN and no paired phones: every phone has to pair again.
    func reset() { gate.withLock { tokens.removeAll(); savedPin = Store.newPin(); save() } }

    private func save() {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let text = "pin=\(savedPin)\n" + tokens.sorted().map { "token=\($0)\n" }.joined()
        try? text.write(to: file, atomically: true, encoding: .utf8)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
    }
}

// ---------------------------------------------------------------- the icon in the menu bar

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let store = Store()
    private lazy var server = Server(store)
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var info: InfoWindow?
    private var phones = 0
    private var awake: NSObjectProtocol?

    func applicationDidFinishLaunching(_ note: Notification) {
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        refresh()
        server.phonesChanged = { n in
            DispatchQueue.main.async { self.phones = n; self.refresh() }
        }
        do { try server.start() } catch {
            alert("WiFi Talk could not listen on port \(port)", error.localizedDescription).runModal()
        }
        if !AXIsProcessTrusted() || store.phoneCount == 0 { showInfo() }
    }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool { showInfo(); return false }
    func applicationWillTerminate(_ note: Notification) { server.stop() }

    private func refresh() {
        item.button?.image = Art.menuIcon(connected: phones > 0)
        item.button?.toolTip = phones > 0 ? "WiFi Talk: phone connected" : "WiFi Talk: waiting for the phone"
        info?.fill(store, phones)
        // macOS slows down an app with no window in front; not while a phone is typing or playing sound
        if phones > 0, awake == nil {
            awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "A phone is connected")
        } else if phones == 0, let a = awake {
            ProcessInfo.processInfo.endActivity(a)
            awake = nil
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        func add(_ title: String, _ action: Selector?, on: Bool = false) {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: "")
            i.target = self
            i.state = on ? .on : .off
            menu.addItem(i)
        }
        add(phones > 0 ? "Phone connected" : "Waiting for the phone", nil)
        menu.addItem(.separator())
        add("Address and PIN…", #selector(showInfo))
        add("Open at Login", #selector(toggleLogin), on: SMAppService.mainApp.status == .enabled)
        add("Unpair All Phones (New PIN)…", #selector(unpair))
        menu.addItem(.separator())
        add("Get WiFi Talk for Android", #selector(openAndroid))
        add("Get WiFi Talk for iPhone", #selector(openIPhone))
        add("Support", #selector(openSupport))
        add("Close WiFi Talk", #selector(close))   // closes at once, with no question
    }

    @objc private func showInfo() {
        if info == nil { info = InfoWindow() }
        info?.fill(store, phones)
        info?.center()
        NSApp.activate(ignoringOtherApps: true)
        info?.makeKeyAndOrderFront(nil)
    }

    /// The support page in the browser, told which app and version it is opened from. Nothing else is sent.
    @objc private func openSupport() {
        let v = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        NSWorkspace.shared.open(URL(string: "https://ibnkabed-support.pages.dev/?app=wifi-talk&v=\(v)&os=mac&lang=en")!)
    }

    @objc private func openAndroid() { NSWorkspace.shared.open(PhoneApp.android) }
    @objc private func openIPhone() { NSWorkspace.shared.open(PhoneApp.iPhone) }

    @objc private func toggleLogin() {
        do {
            if SMAppService.mainApp.status == .enabled { try SMAppService.mainApp.unregister() }
            else { try SMAppService.mainApp.register() }
        } catch {
            alert("Could not change Open at Login", error.localizedDescription + "\nMove WiFi Talk to Applications first.").runModal()
        }
    }

    @objc private func unpair() {
        let a = alert("Unpair every phone and make a new PIN?", "Every phone has to pair again.")
        a.addButton(withTitle: "Unpair")
        a.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard a.runModal() == .alertFirstButtonReturn else { return }
        store.reset()
        server.dropAll()
        showInfo()
    }

    @objc private func close() { NSApp.terminate(nil) }

    private func alert(_ title: String, _ text: String) -> NSAlert {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        return a
    }
}

/// Where the phone app is found. The addresses are fixed: the page behind them sends each phone to the right place.
enum PhoneApp {
    static let android = URL(string: "https://wifi-talk.pages.dev/get/android")!
    static let iPhone = URL(string: "https://wifi-talk.pages.dev/get/iphone")!

    /// The address as a code for the phone's camera, with the phone's name on a button under it.
    static func card(_ name: String, _ url: URL, _ target: AnyObject, _ action: Selector) -> NSView {
        let view = NSImageView()
        view.widthAnchor.constraint(equalToConstant: 124).isActive = true
        view.heightAnchor.constraint(equalToConstant: 124).isActive = true
        view.wantsLayer = true
        view.layer?.backgroundColor = NSColor.white.cgColor   // the quiet border a camera needs, in the dark look too
        view.setAccessibilityLabel("Code that opens WiFi Talk for \(name)")
        if let filter = CIFilter(name: "CIQRCodeGenerator") {
            filter.setValue(Data(url.absoluteString.utf8), forKey: "inputMessage")
            filter.setValue("M", forKey: "inputCorrectionLevel")
            if let small = filter.outputImage {
                let big = small.transformed(by: CGAffineTransform(scaleX: 8, y: 8))
                if let drawn = CIContext().createCGImage(big, from: big.extent) {
                    view.image = NSImage(cgImage: drawn, size: NSSize(width: 108, height: 108))
                }
            }
        }
        let card = NSStackView(views: [view, NSButton(title: name, target: target, action: action)])
        card.orientation = .vertical
        card.spacing = 6
        return card
    }
}

/// The only window: the computer's address, the PIN to type on the phone, the permission macOS wants, and where the phone app is found.
final class InfoWindow: NSWindow {
    private let body = NSTextField(wrappingLabelWithString: "")
    private let permission = NSTextField(wrappingLabelWithString: "")
    private let open = NSButton(title: "Allow Keyboard and Mouse…", target: nil, action: nil)
    private var timer: Timer?

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 420, height: 260), styleMask: [.titled, .closable], backing: .buffered, defer: false)
        title = "WiFi Talk"
        isReleasedWhenClosed = false
        body.font = .systemFont(ofSize: 15)
        body.isSelectable = true
        permission.font = .systemFont(ofSize: 13)
        open.target = self
        open.action = #selector(askForPermission)
        let codes = NSStackView(views: [PhoneApp.card("Android", PhoneApp.android, self, #selector(openAndroid)),
                                        PhoneApp.card("iPhone", PhoneApp.iPhone, self, #selector(openIPhone))])
        codes.spacing = 24
        let missing = NSTextField(wrappingLabelWithString: "No WiFi Talk on the phone yet? Point its camera at a code:")
        missing.font = .systemFont(ofSize: 13)
        let stack = NSStackView(views: [body, permission, open, missing, codes])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.edgeInsets = NSEdgeInsets(top: 20, left: 20, bottom: 20, right: 20)
        stack.widthAnchor.constraint(equalToConstant: 420).isActive = true
        contentView = stack
        showPermission()
        // the switch is turned on in System Settings, so the window looks again by itself
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            if self?.isVisible == true { self?.showPermission() }
        }
    }

    func fill(_ store: Store, _ phones: Int) {
        body.stringValue = """
        Open WiFi Talk on your phone (same Wi-Fi) and enter:

        Address:  \(Net.addresses().joined(separator: "   or   "))
        PIN:  \(store.pin)

        \(phones > 0 ? "● Phone connected" : "○ Waiting for the phone")
        Paired phones: \(store.phoneCount)
        """
    }

    @objc private func openAndroid() { NSWorkspace.shared.open(PhoneApp.android) }
    @objc private func openIPhone() { NSWorkspace.shared.open(PhoneApp.iPhone) }

    private func showPermission() {
        let ok = AXIsProcessTrusted()
        permission.stringValue = ok ? "The keyboard and the mouse are allowed."
            : "To let the phone type and move the mouse, turn on WiFi Talk in System Settings › Privacy & Security › Accessibility. "
            + "After an update, remove it from that list and add it again."
        permission.textColor = ok ? .secondaryLabelColor : .systemOrange
        open.isHidden = ok
    }

    /// macOS's own question puts the app in the Accessibility list; it shows once, so the page is opened as well.
    @objc private func askForPermission() {
        _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
    }
}

enum Art {
    /// The mark of the Windows tray icon, in the menu bar's own colour, with a dot while a phone is connected.
    static func menuIcon(connected: Bool) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let mark = Bundle.main.url(forResource: "menu", withExtension: "png").flatMap(NSImage.init(contentsOf:))
        let image = NSImage(size: size, flipped: false) { r in
            mark?.draw(in: r)
            if connected, let c = NSGraphicsContext.current {
                c.compositingOperation = .clear
                NSBezierPath(ovalIn: NSRect(x: 10.5, y: -0.5, width: 8, height: 8)).fill()
                c.compositingOperation = .sourceOver
                NSColor.black.setFill()
                NSBezierPath(ovalIn: NSRect(x: 12, y: 1, width: 5, height: 5)).fill()
            }
            return true
        }
        image.isTemplate = true
        return image
    }
}

enum Net {
    /// The Mac's IPv4 addresses on its Wi-Fi and Ethernet.
    static func addresses() -> [String] {
        var list: [String] = []
        var first: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&first) == 0 else { return ["127.0.0.1"] }
        defer { freeifaddrs(first) }
        for p in sequence(first: first!, next: { $0.pointee.ifa_next }) {
            guard let a = p.pointee.ifa_addr, a.pointee.sa_family == UInt8(AF_INET),
                  p.pointee.ifa_flags & UInt32(IFF_UP) != 0, String(cString: p.pointee.ifa_name).hasPrefix("en") else { continue }
            let text = a.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { String(cString: inet_ntoa($0.pointee.sin_addr)) }
            if !text.hasPrefix("169.254.") { list.append(text) }
        }
        return list.isEmpty ? ["127.0.0.1"] : list
    }

    /// Only phones on the local network may connect.
    static func isLocal(_ a: in_addr) -> Bool {
        let v = UInt32(bigEndian: a.s_addr)
        let b = (v >> 24, (v >> 16) & 255)
        return b.0 == 127 || b.0 == 10 || (b.0 == 172 && (16...31).contains(b.1)) || b == (192, 168) || b == (169, 254)
    }
}

// ---------------------------------------------------------------- the server

final class Server {
    let store: Store
    var phonesChanged: (Int) -> Void = { _ in }
    private var listener: Int32 = -1
    private let gate = NSLock()
    private var sessions: [Session] = []
    private var failures = 0
    private var lockedUntil = Date.distantPast

    init(_ store: Store) { self.store = store }

    func start() throws {
        listener = socket(AF_INET, SOCK_STREAM, 0)
        var yes: Int32 = 1
        setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &yes, 4)
        var a = sockaddr_in()
        a.sin_family = sa_family_t(AF_INET)
        a.sin_port = port.bigEndian
        let size = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafePointer(to: &a) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listener, $0, size) } }
        guard bound == 0, listen(listener, 8) == 0 else { throw Failure(String(cString: strerror(errno))) }
        let fd = listener
        Thread.detachNewThread { [weak self] in
            while true {
                var from = sockaddr_in()
                var len = socklen_t(MemoryLayout<sockaddr_in>.size)
                let c = withUnsafeMutablePointer(to: &from) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { accept(fd, $0, &len) } }
                if c < 0 {
                    if errno == EINTR || errno == ECONNABORTED { continue }
                    return
                }
                guard let self, Net.isLocal(from.sin_addr) else { Darwin.close(c); continue }
                let s = Session(c, self)
                Thread.detachNewThread { s.run() }
            }
        }
    }

    func stop() { Darwin.close(listener); dropAll() }
    func dropAll() { gate.withLock { sessions }.forEach { $0.close() } }

    /// Checks a hello; returns the token to keep. Five wrong PINs lock pairing for a minute.
    func authorize(pin: String, token: String) throws -> String {
        if !token.isEmpty {
            if store.hasToken(token) { return token }
            throw Failure("unpaired")
        }
        return try gate.withLock {
            if Date() < lockedUntil { throw Failure("locked") }
            if pin == store.pin {
                failures = 0
                let t = Store.newToken()
                store.addToken(t)
                return t
            }
            failures += 1
            if failures >= 5 { failures = 0; lockedUntil = Date().addingTimeInterval(60) }
            throw Failure("wrong_pin")
        }
    }

    func joined(_ s: Session) { phonesChanged(gate.withLock { sessions.append(s); return sessions.count }) }
    func left(_ s: Session) { phonesChanged(gate.withLock { sessions.removeAll { $0 === s }; return sessions.count }) }
}

typealias Fields = [String: Any]

final class Session {
    private let fd: Int32
    private unowned let server: Server
    private let writeGate = NSLock()
    private let closeGate = NSLock()
    private var closed = false
    private var authed = false
    private var upload: (handle: FileHandle, url: URL)?
    private var speaker: Speaker?
    private var mic: MicOut?

    init(_ fd: Int32, _ server: Server) {
        self.fd = fd
        self.server = server
        var yes: Int32 = 1
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, 4)
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, 4)
        setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &yes, 4)
        setReadTimeout(15)   // the hello must come quickly
    }

    private func setReadTimeout(_ seconds: Int) {
        var t = timeval(tv_sec: seconds, tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &t, socklen_t(MemoryLayout<timeval>.size))
    }

    /// Ends the connection; the reading thread then finishes and frees the socket.
    func close() { closeGate.withLock { if !closed { shutdown(fd, SHUT_RDWR) } } }

    func run() {
        while let (type, payload) = readFrame() {
            var go = true
            autoreleasepool {
                switch type {
                case 1: go = handle(payload)
                case 2: mic?.write(payload)
                case 4: try? upload?.handle.write(contentsOf: payload)
                default: break
                }
            }
            if !go { break }
        }
        speaker?.stop()
        mic?.stop()
        try? upload?.handle.close()
        if authed {
            onMain { Input.releaseButtons() }   // a phone that left in the middle of a drag
            server.left(self)
        }
        closeGate.withLock { closed = true; Darwin.close(fd) }
    }

    private func readFrame() -> (UInt8, Data)? {
        guard let head = readAll(5) else { return nil }
        let length = head.dropFirst().reduce(0) { $0 << 8 | Int($1) }
        guard length <= 16 << 20, authed || (head[0] == 1 && length <= 4096), let body = readAll(length) else { return nil }
        return (head[0], body)
    }

    private func readAll(_ count: Int) -> Data? {
        var data = Data(count: count)
        var off = 0
        while off < count {
            let n = data.withUnsafeMutableBytes { recv(fd, $0.baseAddress! + off, count - off, 0) }
            if n < 0, errno == EINTR { continue }
            if n <= 0 { return nil }
            off += n
        }
        return data
    }

    @discardableResult
    func send(_ type: UInt8, _ payload: Data) -> Bool {
        let n = UInt32(payload.count)
        let frame = Data([type, UInt8(n >> 24), UInt8(n >> 16 & 255), UInt8(n >> 8 & 255), UInt8(n & 255)]) + payload
        return writeGate.withLock {
            var off = 0
            while off < frame.count {
                let sent = frame.withUnsafeBytes { Darwin.send(fd, $0.baseAddress! + off, frame.count - off, 0) }
                if sent < 0, errno == EINTR { continue }
                if sent <= 0 { return false }
                off += sent
            }
            return true
        }
    }

    func sendJSON(_ o: Fields) {
        if let d = try? JSONSerialization.data(withJSONObject: o) { send(1, d) }
    }

    /// One JSON message; false ends the connection.
    private func handle(_ payload: Data) -> Bool {
        guard let msg = (try? JSONSerialization.jsonObject(with: payload)) as? Fields else { return authed }
        if !authed {
            guard let hello = msg["hello"] as? Fields else { return false }
            do {
                let token = try server.authorize(pin: str(hello, "pin"), token: str(hello, "token"))
                authed = true
                setReadTimeout(0)
                server.joined(self)
                sendJSON(["welcome": ["token": token, "name": Host.current().localizedName ?? "Mac", "os": "mac",
                                      "mic": MicOut.cable() != nil, "version": 1] as Fields])
                return true
            } catch {
                sendJSON(["error": error.localizedDescription])
                return false
            }
        }
        guard let actions = msg["do"] as? [Any] else { return true }
        var reply: Fields = ["done": msg["id"] ?? NSNull(), "ok": true]
        do {
            for case let a as Fields in actions { try perform(a, &reply) }
        } catch {
            reply["ok"] = false
            reply["error"] = error.localizedDescription
        }
        // "q": true (mouse moves, many a second) asks for a reply only when something failed
        if msg["q"] as? Bool == true, reply["ok"] as? Bool == true { return true }
        sendJSON(reply)
        return true
    }

    /// One action. Everything the companion can do is in this switch.
    private func perform(_ a: Fields, _ reply: inout Fields) throws {
        switch str(a, "t") {
        case "text": try input { Input.typeText(str(a, "s")) }
        case "keys": try input { try Input.combo(str(a, "k")) }
        case "move": try input { Input.move(num(a, "dx"), num(a, "dy")) }
        case "click": try input { Input.click(str(a, "b"), Int(min(3, max(1, num(a, "n"))))) }
        case "down": try input { Input.button(str(a, "b"), true) }
        case "up": try input { Input.button(str(a, "b"), false) }
        case "scroll": try input { Input.scroll(num(a, "dx"), num(a, "dy")) }
        case "clip":
            onMain {
                NSPasteboard.general.clearContents()
                if !str(a, "s").isEmpty { NSPasteboard.general.setString(str(a, "s"), forType: .string) }
            }
        case "getclip": reply["clip"] = onMain { NSPasteboard.general.string(forType: .string) ?? "" }
        case "power": try Power.run(str(a, "s"))
        case "speaker":
            speaker?.stop()
            speaker = nil
            if a["on"] as? Bool == true { speaker = try Speaker(self) }
        case "mic":
            mic?.stop()
            mic = nil
            if a["on"] as? Bool == true {
                let m = try MicOut()
                mic = m
                reply["device"] = m.name
                // a capture begun before this app made any sound may not know to leave it out
                if speaker != nil { speaker?.stop(); speaker = try Speaker(self) }
            }
        case "ls": reply["listing"] = try Files.list(str(a, "s"))
        case "get": try Files.send(str(a, "s"), self)
        case "put":
            try? upload?.handle.close()
            upload = nil
            upload = try Files.create(str(a, "s"), in: str(a, "sub"))
        case "putend":
            guard let u = upload else { throw Failure("no upload in progress") }
            upload = nil
            let size = try u.handle.offset()
            try u.handle.close()
            reply["file"] = ["name": u.url.lastPathComponent, "path": Files.relative(u.url), "size": size] as Fields
        case "ping": break
        default: throw Failure("unknown action: " + str(a, "t"))
        }
    }

    private func input(_ f: () throws -> Void) throws {
        guard AXIsProcessTrusted() else {
            throw Failure("On the Mac, turn on WiFi Talk in System Settings › Privacy & Security › Accessibility")
        }
        try onMain(f)
    }
}

func str(_ a: Fields, _ k: String) -> String { a[k] as? String ?? "" }
func num(_ a: Fields, _ k: String) -> Double {
    let v = (a[k] as? NSNumber)?.doubleValue ?? 0
    return v.isFinite ? max(-100_000, min(100_000, v)) : 0
}

// ---------------------------------------------------------------- keyboard and mouse (all on the main thread)

enum Input {
    private static let source = CGEventSource(stateID: .hidSystemState)

    private static let modifiers: [String: (key: Int, flag: CGEventFlags)] = [
        "ctrl": (kVK_Control, .maskControl), "control": (kVK_Control, .maskControl),
        "shift": (kVK_Shift, .maskShift),
        "alt": (kVK_Option, .maskAlternate), "option": (kVK_Option, .maskAlternate),
        "cmd": (kVK_Command, .maskCommand), "win": (kVK_Command, .maskCommand), "windows": (kVK_Command, .maskCommand)]

    private static let named: [String: Int] = [
        "enter": kVK_Return, "return": kVK_Return, "tab": kVK_Tab, "esc": kVK_Escape, "escape": kVK_Escape, "space": kVK_Space,
        "backspace": kVK_Delete, "delete": kVK_ForwardDelete, "del": kVK_ForwardDelete,
        "up": kVK_UpArrow, "down": kVK_DownArrow, "left": kVK_LeftArrow, "right": kVK_RightArrow,
        "home": kVK_Home, "end": kVK_End, "pageup": kVK_PageUp, "pagedown": kVK_PageDown, "capslock": kVK_CapsLock,
        "volumeup": kVK_VolumeUp, "volumedown": kVK_VolumeDown, "mute": kVK_Mute,
        "f1": kVK_F1, "f2": kVK_F2, "f3": kVK_F3, "f4": kVK_F4, "f5": kVK_F5, "f6": kVK_F6, "f7": kVK_F7, "f8": kVK_F8,
        "f9": kVK_F9, "f10": kVK_F10, "f11": kVK_F11, "f12": kVK_F12]

    private static let spelled = ["plus": "=", "minus": "-", "comma": ",", "period": "."]

    /// The play keys are not on the keyboard proper: macOS takes them as system events (NX_KEYTYPE_*).
    private static let media = ["playpause": 16, "next": 17, "previous": 18, "prev": 18]

    /// Where each character sits on the keyboard in use (its Latin layout when it types Arabic, for example).
    private static func characterKeys() -> [String: Int] {
        var map: [String: Int] = [:]
        guard let layout = TISCopyCurrentASCIICapableKeyboardLayoutInputSource()?.takeRetainedValue(),
              let raw = TISGetInputSourceProperty(layout, kTISPropertyUnicodeKeyLayoutData) else { return map }
        let data = Unmanaged<CFData>.fromOpaque(raw).takeUnretainedValue() as Data
        data.withUnsafeBytes { bytes in
            guard let keys = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return }
            for code in 0..<51 {
                var dead: UInt32 = 0, count = 0
                var chars = [UniChar](repeating: 0, count: 4)
                let status = UCKeyTranslate(keys, UInt16(code), UInt16(kUCKeyActionDisplay), 0, UInt32(LMGetKbdType()),
                                            OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, 4, &count, &chars)
                let s = String(utf16CodeUnits: chars, count: count).lowercased()
                if status == noErr, s.count == 1, map[s] == nil { map[s] = code }
            }
        }
        return map
    }

    /// "cmd+shift+t", "enter", "volumeup": holds the modifiers, taps the last key, releases in reverse.
    static func combo(_ text: String) throws {
        let text = text.replacingOccurrences(of: " ", with: "").lowercased()
        var parts = text.split(separator: "+").map(String.init)
        if text.hasSuffix("+") { parts.append("plus") }
        var held: [(key: Int, flag: CGEventFlags)] = []
        var keys: [Int] = []
        for p in parts {
            if let m = modifiers[p] { held.append(m) }
            else if let m = media[p] { mediaKey(m); return }
            else if let k = named[p] ?? characterKeys()[spelled[p] ?? p] { keys.append(k) }
            else { throw Failure("unknown key: " + p) }
        }
        var flags: CGEventFlags = []
        for m in held { flags.insert(m.flag); key(m.key, true, flags) }
        for k in keys { key(k, true, flags); key(k, false, flags) }
        for m in held.reversed() { flags.remove(m.flag); key(m.key, false, flags) }
    }

    private static func key(_ code: Int, _ down: Bool, _ flags: CGEventFlags) {
        guard let e = CGEvent(keyboardEventSource: source, virtualKey: CGKeyCode(code), keyDown: down) else { return }
        // arrows and the like carry marks of their own (fn, keypad), which the system shortcuts look for
        e.flags = e.flags.intersection([.maskSecondaryFn, .maskNumericPad]).union(flags)
        e.post(tap: .cghidEventTap)
    }

    private static func mediaKey(_ code: Int) {
        for state in [0xA, 0xB] {
            NSEvent.otherEvent(with: .systemDefined, location: .zero, modifierFlags: .init(rawValue: UInt(state << 8)), timestamp: 0,
                               windowNumber: 0, context: nil, subtype: 8, data1: code << 16 | state << 8, data2: -1)?
                .cgEvent?.post(tap: .cghidEventTap)
        }
    }

    /// Types any text, Arabic included, as Unicode characters; a new line is the Return key.
    static func typeText(_ text: String) {
        var sent = 0
        for c in text.replacingOccurrences(of: "\r\n", with: "\n") {
            if c == "\n" { key(kVK_Return, true, []); key(kVK_Return, false, []); continue }
            if c == "\t" { key(kVK_Tab, true, []); key(kVK_Tab, false, []); continue }
            let units = Array(String(c).utf16)
            for down in [true, false] {
                guard let e = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down) else { continue }
                e.flags = []
                e.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
                e.post(tap: .cghidEventTap)
            }
            sent += 1
            if sent % 50 == 0 { usleep(4000) }   // a long saved text must not outrun the app that receives it
        }
    }

    private static var point = CGPoint.zero
    private static var pointAt = Date.distantPast
    private static var pressed: String?
    private static var lastClick = (at: Date.distantPast, point: CGPoint.zero, button: "", count: 0)

    /// Where the pointer is. A move just posted may not have landed yet, so the last one sent counts for a moment.
    private static func here() -> CGPoint {
        Date().timeIntervalSince(pointAt) < 0.25 ? point : CGEvent(source: nil)?.location ?? point
    }

    /// Moves by the screen's points, whatever its scale: a Retina screen is crossed as fast as any other, as on Windows.
    static func move(_ dx: Double, _ dy: Double) {
        let from = here()
        var count: UInt32 = 0
        var ids = [CGDirectDisplayID](repeating: 0, count: 16)
        CGGetActiveDisplayList(16, &ids, &count)
        let screens = ids.prefix(Int(count)).map { CGDisplayBounds($0) }
        let current = ids.prefix(Int(count)).first { CGDisplayBounds($0).contains(from) } ?? CGMainDisplayID()
        var to = CGPoint(x: from.x + dx, y: from.y + dy)
        if !screens.contains(where: { $0.contains(to) }) {
            let b = CGDisplayBounds(current)
            to = CGPoint(x: min(max(to.x, b.minX), b.maxX - 1), y: min(max(to.y, b.minY), b.maxY - 1))
        }
        let type: CGEventType = pressed.map { kind($0).drag } ?? .mouseMoved
        guard let e = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: to,
                              mouseButton: pressed.map { kind($0).button } ?? .left) else { return }
        e.setIntegerValueField(.mouseEventDeltaX, value: Int64((to.x - from.x).rounded()))
        e.setIntegerValueField(.mouseEventDeltaY, value: Int64((to.y - from.y).rounded()))
        e.post(tap: .cghidEventTap)
        point = to
        pointAt = Date()
    }

    private static func kind(_ b: String) -> (button: CGMouseButton, down: CGEventType, up: CGEventType, drag: CGEventType) {
        switch b {
        case "right": return (.right, .rightMouseDown, .rightMouseUp, .rightMouseDragged)
        case "middle": return (.center, .otherMouseDown, .otherMouseUp, .otherMouseDragged)
        default: return (.left, .leftMouseDown, .leftMouseUp, .leftMouseDragged)
        }
    }

    /// The phone sends a double-click as two clicks; macOS wants the second one to say it is the second.
    static func click(_ b: String, _ times: Int) {
        for _ in 0..<times { button(b, true); button(b, false) }
    }

    static func button(_ b: String, _ press: Bool) {
        let at = here(), k = kind(b)
        if press {
            let again = lastClick.button == b && Date().timeIntervalSince(lastClick.at) < NSEvent.doubleClickInterval
                && hypot(at.x - lastClick.point.x, at.y - lastClick.point.y) < 5
            lastClick = (Date(), at, b, again ? lastClick.count + 1 : 1)
        }
        guard let e = CGEvent(mouseEventSource: source, mouseType: press ? k.down : k.up, mouseCursorPosition: at, mouseButton: k.button) else { return }
        e.setIntegerValueField(.mouseEventClickState, value: Int64(lastClick.count))
        e.post(tap: .cghidEventTap)
        pressed = press ? b : nil
    }

    static func releaseButtons() { if let b = pressed { button(b, false) } }

    private static var restX = 0.0, restY = 0.0

    /// Scrolls by wheel notches (fractions add up, one notch is 40 points): positive dy scrolls up, positive dx right.
    static func scroll(_ dx: Double, _ dy: Double) {
        restX += dx * 40
        restY += dy * 40
        let x = restX.rounded(.towardZero), y = restY.rounded(.towardZero)
        restX -= x
        restY -= y
        if x == 0 && y == 0 { return }
        CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 2, wheel1: Int32(y), wheel2: Int32(-x), wheel3: 0)?
            .post(tap: .cghidEventTap)
    }
}

enum Power {
    static func run(_ what: String) throws {
        switch what {
        case "lock":
            guard AXIsProcessTrusted() else { throw Failure("Accessibility is off for WiFi Talk on the Mac") }
            try onMain { try Input.combo("ctrl+cmd+q") }
        case "sleep":
            let root = IOPMFindPowerManagement(mach_port_t(MACH_PORT_NULL))
            defer { IOServiceClose(root) }
            guard IOPMSleepSystem(root) == kIOReturnSuccess else { throw Failure("The Mac refused to sleep") }
        case "shutdown": try loginWindow(kAEShutDown)
        case "restart": try loginWindow(kAERestart)
        default: throw Failure("unknown power action")
        }
    }

    /// Restart and shut down the way the Apple menu does (Apple's QA1134): apps are asked to quit first.
    /// macOS asks the user once to let WiFi Talk control the login window.
    private static func loginWindow(_ event: OSType) throws {
        let to = NSAppleEventDescriptor(bundleIdentifier: "com.apple.loginwindow")
        let e = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: AEEventID(event), targetDescriptor: to,
                                       returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
        do { _ = try e.sendEvent(options: [.waitForReply, .canInteract], timeout: 25) } catch {
            if (error as NSError).code == errAEEventNotPermitted {
                throw Failure("On the Mac, allow WiFi Talk in System Settings › Privacy & Security › Automation")
            }
            throw error
        }
    }
}

// ---------------------------------------------------------------- the shared folder

/// One folder the phone can browse, fetch from and send to: Downloads/WiFi Talk. Every path from the phone is
/// relative to it, and anything that would climb out of it (a link included) is refused.
enum Files {
    static let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Downloads/WiFi Talk")
        .resolvingSymlinksInPath()

    static func resolve(_ relative: String) throws -> URL {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let url = root.appendingPathComponent(relative).standardizedFileURL.resolvingSymlinksInPath()
        guard url.path == root.path || url.path.hasPrefix(root.path + "/") else { throw Failure("outside the shared folder") }
        return url
    }

    static func relative(_ url: URL) -> String { String(url.path.dropFirst(root.path.count + 1)) }

    static func list(_ relative: String) throws -> Fields {
        let dir = try resolve(relative)
        let keys: [URLResourceKey] = [.isDirectoryKey, .fileSizeKey, .contentModificationDateKey]
        let found = try FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: keys, options: .skipsHiddenFiles)
        let path = Files.relative(dir)
        let entries: [Fields] = found.map { f in
            let v = try? f.resourceValues(forKeys: Set(keys))
            return ["name": f.lastPathComponent, "path": path.isEmpty ? f.lastPathComponent : path + "/" + f.lastPathComponent,
                    "is_dir": v?.isDirectory ?? false, "size": v?.fileSize ?? 0,
                    "modified": v?.contentModificationDate?.timeIntervalSince1970 ?? 0]
        }.sorted { a, b in
            let (x, y) = (a["is_dir"] as! Bool, b["is_dir"] as! Bool)
            return x != y ? x : str(a, "name").localizedStandardCompare(str(b, "name")) == .orderedAscending
        }
        let parent: Any = path.isEmpty ? NSNull() : (path as NSString).deletingLastPathComponent
        return ["root": "Downloads/WiFi Talk", "path": path, "parent": parent, "entries": entries]
    }

    /// Streams a file to the phone as type-4 frames; the action's reply follows the last one.
    static func send(_ relative: String, _ session: Session) throws {
        let f = try FileHandle(forReadingFrom: resolve(relative))
        defer { try? f.close() }
        while let piece = try f.read(upToCount: 256 * 1024), !piece.isEmpty {
            guard session.send(4, piece) else { throw Failure("the phone left") }
        }
    }

    /// A new file for an upload, never overwriting: "name (2).ext" when the name is taken.
    static func create(_ name: String, in sub: String) throws -> (handle: FileHandle, url: URL) {
        var name = (name as NSString).lastPathComponent
        if ["", ".", "..", "/"].contains(name) { name = "file" }
        let dir = try resolve(sub)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let stem = (name as NSString).deletingPathExtension, ext = (name as NSString).pathExtension
        for i in 1..<10_000 {
            let url = dir.appendingPathComponent(i == 1 ? name : "\(stem) (\(i))" + (ext.isEmpty ? "" : "." + ext))
            let fd = open(url.path, O_WRONLY | O_CREAT | O_EXCL, 0o644)
            if fd >= 0 { return (FileHandle(fileDescriptor: fd, closeOnDealloc: true), url) }
            if errno != EEXIST { throw Failure(String(cString: strerror(errno))) }
        }
        throw Failure("too many files with this name")
    }
}

// ---------------------------------------------------------------- Core Audio helpers

enum Audio {
    static func address(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }

    static func check(_ status: OSStatus, _ what: String) throws {
        if status != noErr { throw Failure("\(what) (error \(status))") }
    }

    static func devices() -> [AudioObjectID] {
        var a = address(kAudioHardwarePropertyDevices), size: UInt32 = 0
        let system = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(system, &a, 0, nil, &size) == noErr, size > 0 else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        return AudioObjectGetPropertyData(system, &a, 0, nil, &size, &ids) == noErr ? ids : []
    }

    static func name(_ id: AudioObjectID) -> String {
        var a = address(kAudioObjectPropertyName), size = UInt32(MemoryLayout<CFString?>.size)
        var name: Unmanaged<CFString>?
        return AudioObjectGetPropertyData(id, &a, 0, nil, &size, &name) == noErr ? name?.takeRetainedValue() as String? ?? "" : ""
    }

    /// This app as Core Audio knows it, to leave its own sound out of the capture.
    static func ownProcess() -> AudioObjectID? {
        var a = address(kAudioHardwarePropertyTranslatePIDToProcessObject), size = UInt32(MemoryLayout<AudioObjectID>.size)
        var pid = getpid(), id = AudioObjectID(kAudioObjectUnknown)
        let status = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a, UInt32(MemoryLayout<pid_t>.size), &pid, &size, &id)
        return status == noErr && id != kAudioObjectUnknown ? id : nil
    }
}

// ---------------------------------------------------------------- computer sound to the phone (a Core Audio tap)

/// What the Mac plays, as float32 stereo at 48 kHz. macOS asks once for "System Audio Recording"; until it is
/// allowed the sound that comes is silence.
final class Speaker {
    private var tap = AudioObjectID(kAudioObjectUnknown)
    private var device = AudioObjectID(kAudioObjectUnknown)
    private var proc: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "speaker", qos: .userInteractive)
    private weak var session: Session?
    private var converter: AVAudioConverter!
    private let output = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48_000, channels: 2, interleaved: true)!
    private var pending = Data()
    private let gate = NSLock()
    private var waiting = 0

    /// macOS holds the capture's start until its permission question is answered. The phone's keyboard must not wait
    /// for that, so the start runs on a queue of its own and only a quick failure is reported.
    private let starter = DispatchQueue(label: "speaker-start")

    init(_ session: Session) throws {
        self.session = session
        let done = DispatchSemaphore(value: 0)
        let failure = Box()
        starter.async {
            do { try self.start() } catch { failure.error = error; self.end() }
            done.signal()
        }
        if done.wait(timeout: .now() + 2) == .success, let e = failure.error { throw e }
    }

    private final class Box { var error: Error? }

    private func start() throws {
        // The phone's own microphone is played by this app into the virtual cable: it must not come back to the phone.
        let what = CATapDescription(stereoGlobalTapButExcludeProcesses: Audio.ownProcess().map { [$0] } ?? [])
        what.name = "WiFi Talk"
        what.isPrivate = true
        what.muteBehavior = .unmuted
        try Audio.check(AudioHardwareCreateProcessTap(what, &tap), "The Mac's sound could not be captured")
        var a = Audio.address(kAudioTapPropertyFormat), size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        var format = AudioStreamBasicDescription()
        try Audio.check(AudioObjectGetPropertyData(tap, &a, 0, nil, &size, &format), "The sound format could not be read")
        guard let input = AVAudioFormat(streamDescription: &format), let c = AVAudioConverter(from: input, to: output) else {
            throw Failure("The Mac's sound format isn't supported")
        }
        converter = c
        let aggregate: Fields = [
            kAudioAggregateDeviceNameKey: "WiFi Talk", kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true, kAudioAggregateDeviceTapAutoStartKey: false,
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: what.uuid.uuidString, kAudioSubTapDriftCompensationKey: true] as Fields]]
        try Audio.check(AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &device), "The capture device could not be made")
        try Audio.check(AudioDeviceCreateIOProcIDWithBlock(&proc, device, queue) { [weak self] _, data, _, _, _ in
            self?.take(data, input)
        }, "The capture could not be prepared")
        session?.sendJSON(["speaker": ["rate": 48_000, "channels": 2]])
        try Audio.check(AudioDeviceStart(device, proc), "The capture could not start")
    }

    private func take(_ data: UnsafePointer<AudioBufferList>, _ format: AVAudioFormat) {
        guard let input = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: data), input.frameLength > 0 else { return }
        let room = AVAudioFrameCount(Double(input.frameLength) * 48_000 / format.sampleRate) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: room) else { return }
        var given = false
        converter.convert(to: out, error: nil) { _, status in
            if given { status.pointee = .noDataNow; return nil }
            given = true
            status.pointee = .haveData
            return input
        }
        guard let samples = out.floatChannelData?[0], out.frameLength > 0 else { return }
        pending.append(Data(bytes: samples, count: Int(out.frameLength) * 8))
        guard pending.count >= 48_000 / 50 * 8 else { return }   // every ~20 ms
        let piece = pending
        pending = Data()
        // a stalled Wi-Fi drops sound instead of holding the capture back or falling behind
        guard gate.withLock({ waiting < 25 ? { waiting += 1; return true }() : false }) else { return }
        sender.async { [weak self] in
            guard let self else { return }
            self.session?.send(3, piece)
            self.gate.withLock { self.waiting -= 1 }
        }
    }

    private let sender = DispatchQueue(label: "speaker-send", qos: .userInteractive)

    func stop() { starter.async { self.end() } }

    private func end() {
        if let p = proc { AudioDeviceStop(device, p); AudioDeviceDestroyIOProcID(device, p); proc = nil }
        if device != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(device); device = AudioObjectID(kAudioObjectUnknown) }
        if tap != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tap); tap = AudioObjectID(kAudioObjectUnknown) }
    }
}

// ---------------------------------------------------------------- the phone as the computer's microphone

/// Plays the phone's microphone into a virtual audio cable (VB-CABLE or BlackHole), whose other end then works as
/// a microphone in every Mac app. Without a cable the feature is off.
final class MicOut {
    let name: String
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let format = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1)!
    private let gate = NSLock()
    private var waiting = 0

    static func cable() -> (id: AudioObjectID, name: String)? {
        let all = Audio.devices().map { (id: $0, name: Audio.name($0)) }
        return all.first { $0.name.localizedCaseInsensitiveContains("VB-Cable") }
            ?? all.first { $0.name.localizedCaseInsensitiveContains("BlackHole") }
    }

    init() throws {
        guard var cable = MicOut.cable() else { throw Failure("no_virtual_cable") }
        name = cable.name
        guard let unit = engine.outputNode.audioUnit else { throw Failure("The virtual cable could not be opened") }
        try Audio.check(AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0, &cable.id,
                                             UInt32(MemoryLayout<AudioObjectID>.size)), "The virtual cable could not be opened")
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: format)
        try engine.start()
        player.play()
    }

    func write(_ pcm: Data) {
        let frames = pcm.count / 4
        guard frames > 0, engine.isRunning, let b = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)) else { return }
        // more than ~half a second behind: drop rather than lag
        guard gate.withLock({ waiting < 25 ? { waiting += 1; return true }() : false }) else { return }
        b.frameLength = AVAudioFrameCount(frames)
        pcm.withUnsafeBytes { _ = memcpy(b.floatChannelData![0], $0.baseAddress!, frames * 4) }
        player.scheduleBuffer(b) { [weak self] in
            guard let self else { return }
            self.gate.withLock { self.waiting -= 1 }
        }
    }

    func stop() { player.stop(); engine.stop() }
}

// ----------------------------------------------------------------

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
