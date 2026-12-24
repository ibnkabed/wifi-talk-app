// The other side of mac/test/test_input.py: a window that writes down every key and mouse event it receives, or
// (probe --record <seconds> <device>) a recorder that prints how loud an input device was, or
// (probe --pointer) where the pointer is.
import AppKit
import CoreAudio

setvbuf(stdout, nil, _IOLBF, 0)

func out(_ o: [String: Any]) {
    let d = try! JSONSerialization.data(withJSONObject: o)
    print(String(data: d, encoding: .utf8)!)
}

final class Pad: NSView {
    override var acceptsFirstResponder: Bool { true }
    private func mods(_ e: NSEvent) -> String {
        [(NSEvent.ModifierFlags.control, "ctrl"), (.option, "alt"), (.shift, "shift"), (.command, "cmd")]
            .filter { e.modifierFlags.contains($0.0) }.map(\.1).joined(separator: "+")
    }
    private func mouse(_ kind: String, _ e: NSEvent) {
        out(["e": kind, "n": e.clickCount, "mods": mods(e)])
    }
    override func performKeyEquivalent(with e: NSEvent) -> Bool { keyDown(with: e); return true }
    override func keyDown(with e: NSEvent) {
        out(["e": "key", "code": Int(e.keyCode), "chars": e.characters ?? "", "plain": e.charactersIgnoringModifiers ?? "", "mods": mods(e)])
    }
    override func mouseDown(with e: NSEvent) { mouse("down", e) }
    override func mouseUp(with e: NSEvent) { mouse("up", e) }
    override func mouseDragged(with e: NSEvent) { mouse("drag", e) }
    override func rightMouseDown(with e: NSEvent) { mouse("right", e) }
    override func scrollWheel(with e: NSEvent) { out(["e": "scroll", "dx": e.scrollingDeltaX, "dy": e.scrollingDeltaY]) }
}

if CommandLine.arguments.count == 4, CommandLine.arguments[1] == "--record" {
    var a = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyTranslateUIDToDevice, mScope: kAudioObjectPropertyScopeGlobal,
                                       mElement: kAudioObjectPropertyElementMain)
    var uid = CommandLine.arguments[3] as CFString, device = AudioObjectID(0), size = UInt32(4)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a, 8, &uid, &size, &device)
    var peak: Float = 0, blocks = 0
    var proc: AudioDeviceIOProcID?
    let made = AudioDeviceCreateIOProcIDWithBlock(&proc, device, nil) { _, data, _, _, _ in
        for b in UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: data)) {
            guard let f = b.mData?.assumingMemoryBound(to: Float.self) else { continue }
            for i in 0..<Int(b.mDataByteSize) / 4 { peak = max(peak, abs(f[i])) }
        }
        blocks += 1
    }
    let started = AudioDeviceStart(device, proc)
    out(["e": "recording", "device": Int(device), "made": Int(made), "started": Int(started)])
    Thread.sleep(forTimeInterval: Double(CommandLine.arguments[2])!)
    AudioDeviceStop(device, proc)
    out(["e": "peak", "peak": peak, "blocks": blocks])
    exit(0)
}

if CommandLine.arguments.last == "--pointer" {
    let at = CGEvent(source: nil)!.location, mode = CGDisplayCopyDisplayMode(CGMainDisplayID())!, b = CGDisplayBounds(CGMainDisplayID())
    print("{\"x\": \(at.x), \"y\": \(at.y), \"scale\": \(Double(mode.pixelWidth) / Double(mode.width)), \"w\": \(b.width), \"h\": \(b.height)}")
    exit(0)
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let window = NSWindow(contentRect: NSScreen.main!.visibleFrame, styleMask: [.titled], backing: .buffered, defer: false)
window.contentView = Pad()
window.level = .floating
window.makeKeyAndOrderFront(nil)
window.makeFirstResponder(window.contentView)
app.activate(ignoringOtherApps: true)
DispatchQueue.main.asyncAfter(deadline: .now() + 2) { out(["e": "ready", "key": window.isKeyWindow]) }
app.run()
