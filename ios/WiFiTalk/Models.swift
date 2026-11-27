import Foundation

struct PairResponse: Decodable {
    let token: String
    let name: String
}

struct MicStartResult: Decodable {
    let ok: Bool
    let device: String
    let channels: Int
    let sampleRate: Int
    let voiceProcessing: Bool?

    enum CodingKeys: String, CodingKey {
        case ok, device, channels
        case sampleRate = "sample_rate"
        case voiceProcessing = "voice_processing"
    }
}

struct ClipboardResponse: Decodable {
    let text: String
}

struct HealthResponse: Decodable {
    let ok: Bool
    let name: String
}

struct SpeakerStartResult: Decodable {
    let ok: Bool
    let session: String
    let device: String
    let sampleRate: Int
    let channels: Int

    enum CodingKeys: String, CodingKey {
        case ok, session, device, channels
        case sampleRate = "sample_rate"
    }
}

/// One folder inside the computer's transfer folder, as the phone sees it.
///
/// The phone never names an absolute path: `path` is relative to the shared
/// folder, which is the only thing the companion will resolve.
struct RemoteFileListing: Decodable {
    let root: String
    let path: String
    let parent: String?
    let entries: [RemoteFile]
}

struct RemoteFile: Decodable, Identifiable, Hashable {
    let name: String
    let path: String
    let isDirectory: Bool
    let size: Int
    let modified: Double

    var id: String { path }

    enum CodingKeys: String, CodingKey {
        case name, path, size, modified
        case isDirectory = "is_dir"
    }

    var sizeLabel: String {
        if isDirectory { return "Folder" }
        let units = ["bytes", "KB", "MB", "GB"]
        var value = Double(size)
        var index = 0
        while value >= 1024, index < units.count - 1 {
            value /= 1024
            index += 1
        }
        return index == 0
            ? "\(size) \(units[0])"
            : String(format: "%.1f %@", value, units[index])
    }

    var modifiedLabel: String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US")
        formatter.dateFormat = "d MMM · HH:mm"
        return formatter.string(from: Date(timeIntervalSince1970: modified))
    }

    /// SF Symbol picked from the extension, so a folder of photos reads as
    /// photos at a glance rather than as twenty identical rows.
    var icon: String {
        if isDirectory { return "folder.fill" }
        switch (name as NSString).pathExtension.lowercased() {
        case "jpg", "jpeg", "png", "heic", "gif", "webp": return "photo"
        case "mp4", "mov", "m4v", "avi", "mkv": return "film"
        case "mp3", "m4a", "wav", "aac": return "music.note"
        case "pdf": return "doc.richtext"
        case "zip", "rar", "7z": return "doc.zipper"
        case "doc", "docx", "txt", "md", "rtf": return "doc.text"
        case "xls", "xlsx", "csv": return "tablecells"
        default: return "doc"
        }
    }
}

struct UploadedFile: Decodable {
    let ok: Bool
    let name: String
    let path: String
    let size: Int
}

struct EmptyResponse: Decodable {
    let ok: Bool
}

enum RemoteInputCommand: Sendable {
    case edit(backspaces: Int, inserted: String)
    case text(String)
    case key(String, modifiers: [String], count: Int)
    case combo(String, modifiers: [String])
}

/// One thing the finger did on the trackpad, in the wire shape the companion's
/// `/v1/mouse` route reads.
///
/// A batch is sent rather than a request per event: a tap is a press and a
/// release, a drag is a move with a button already held, and the order inside
/// one packet is what keeps them from arriving inside out.
enum MouseEvent: Sendable {
    case move(dx: Double, dy: Double)
    case scroll(dx: Double, dy: Double)
    case click(button: String, count: Int)
    case button(String, down: Bool)

    var payload: [String: Any] {
        switch self {
        case .move(let dx, let dy):
            return ["t": "move", "dx": dx, "dy": dy]
        case .scroll(let dx, let dy):
            return ["t": "scroll", "dx": dx, "dy": dy]
        case .click(let button, let count):
            return ["t": "click", "b": button, "n": count]
        case .button(let button, let down):
            return ["t": down ? "down" : "up", "b": button]
        }
    }
}

struct APIError: Decodable {
    let error: String
}

enum WiFiTalkError: LocalizedError {
    case invalidAddress
    case notPaired
    case server(String)
    case invalidResponse

    var errorDescription: String? {
        switch self {
        case .invalidAddress: return "The computer address isn't valid"
        case .notPaired: return "Pair with the computer first"
        case .server(let message): return message
        case .invalidResponse: return "The computer sent an unexpected answer"
        }
    }
}
