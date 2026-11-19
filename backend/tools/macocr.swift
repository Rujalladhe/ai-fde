// Apple Vision text recognition as a long-running helper for the backend (macOS only, no installs needed).
// Build: scripts/build_macocr.sh  ->  backend/bin/macocr
// Protocol (stdin/stdout): the backend writes a 4-byte big-endian length + JPEG/PNG bytes; the helper answers one
// JSON line: {"items": [{"text", "score", "box": [x, y, w, h]}], "w", "h", "ms"} (boxes in image pixels, top-left
// origin), or {"error": "..."}. Optional argument: comma-separated recognition languages (default "en-US").
// Measured on InvoiceFlow screenshots (1280x800): ~140 ms per screen, words exact ("Workspace settings").
import Foundation
import ImageIO
import Vision

setvbuf(stdout, nil, _IOLBF, 0)
let input = FileHandle.standardInput
let languages = CommandLine.arguments.count > 1
    ? CommandLine.arguments[1].split(separator: ",").map(String.init) : ["en-US"]

func readExactly(_ n: Int) -> Data? {
    var data = Data()
    while data.count < n {
        let chunk = input.readData(ofLength: n - data.count)
        if chunk.isEmpty { return nil }
        data.append(chunk)
    }
    return data
}

func reply(_ obj: [String: Any]) {
    let json = (try? JSONSerialization.data(withJSONObject: obj)) ?? Data("{\"error\":\"json\"}".utf8)
    FileHandle.standardOutput.write(json)
    FileHandle.standardOutput.write(Data("\n".utf8))
}

while true {
    guard let header = readExactly(4) else { break }
    let length = header.withUnsafeBytes { Int(UInt32(bigEndian: $0.loadUnaligned(as: UInt32.self))) }
    guard length > 0, length < 40_000_000, let data = readExactly(length) else { break }
    autoreleasepool {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
            reply(["error": "could not decode image"])
            return
        }
        let w = Double(image.width), h = Double(image.height)
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false        // UI text: names, emails, domains must stay exactly as shown
        request.recognitionLanguages = languages
        let started = Date()
        do {
            try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        } catch {
            reply(["error": "\(error)"])
            return
        }
        var items: [[String: Any]] = []
        for observation in request.results ?? [] {
            guard let best = observation.topCandidates(1).first else { continue }
            let b = observation.boundingBox           // normalized, origin bottom-left
            items.append(["text": best.string, "score": Double(best.confidence),
                          "box": [Int(b.minX * w), Int((1 - b.maxY) * h), max(1, Int(b.width * w)), max(1, Int(b.height * h))]])
        }
        reply(["items": items, "w": Int(w), "h": Int(h), "ms": Date().timeIntervalSince(started) * 1000])
    }
}
