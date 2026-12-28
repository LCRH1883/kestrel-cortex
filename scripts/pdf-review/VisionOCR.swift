// Optional macOS App Sandbox worker. One detached page in, bounded observations out.
import CoreGraphics
import Foundation
import ImageIO
import Vision

struct Line: Encodable {
    let text: String
    let polygon: [[CGFloat]]
    let confidence: Float
    var disagreement = false
    var recovered: Bool?

    var box: CGRect {
        polygon.reduce(CGRect.null) { $0.union(CGRect(x: $1[0], y: $1[1], width: 0, height: 0)) }
    }
}

struct Reading: Encodable {
    let width: CGFloat
    let height: CGFloat
    let lines: [Line]
    var note: String?
    var fullPage: Bool?
}

func recognize(_ bitmap: CGImage, language: String) throws -> [Line] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = [language]
    request.usesLanguageCorrection = language == "en-US"
    try VNImageRequestHandler(cgImage: bitmap).perform([request])
    return (request.results ?? []).compactMap { observation in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        let corners = [observation.topLeft, observation.topRight,
                       observation.bottomRight, observation.bottomLeft]
        return Line(text: candidate.string, polygon: corners.map { [$0.x, 1 - $0.y] },
                    confidence: candidate.confidence)
    }
}

// Normalize local paper brightness on a bounded raster. Keep the displayed geometry.
func enhance(_ image: CGImage) -> CGImage? {
    let w = image.width, h = image.height
    guard let gray = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                               bytesPerRow: w, space: CGColorSpaceCreateDeviceGray(),
                               bitmapInfo: CGImageAlphaInfo.none.rawValue),
          let pixels = gray.data?.assumingMemoryBound(to: UInt8.self) else { return nil }
    gray.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    let stride = w + 1, radius = max(6, max(w,h) / 140)
    var sums = [Int32](repeating: 0, count: (h + 1) * stride)
    for y in 0..<h {
        var row: Int32 = 0
        for x in 0..<w {
            row += Int32(pixels[y*w+x])
            sums[(y+1)*stride+x+1] = sums[y*stride+x+1] + row
        }
    }
    for y in 0..<h {
        let top = max(0,y-radius), bottom = min(h,y+radius+1)
        for x in 0..<w {
            let left = max(0,x-radius), right = min(w,x+radius+1)
            let sum = sums[bottom*stride+right] - sums[bottom*stride+left]
                    - sums[top*stride+right] + sums[top*stride+left]
            let mean = Int(sum) / ((bottom-top)*(right-left))
            pixels[y*w+x] = UInt8(clamping: 255 + 15 * (Int(pixels[y*w+x]) - mean - 2))
        }
    }
    return gray.makeImage()
}

func readPage() throws -> Reading {
    let limit = 20 * 1024 * 1024
    let data = FileHandle.standardInput.readData(ofLength: limit + 1)
    guard data.count <= limit, let provider = CGDataProvider(data: data as CFData),
          let document = CGPDFDocument(provider), document.numberOfPages == 1,
          let page = document.page(at: 1) else { exit(2) }
    let crop = page.getBoxRect(.cropBox).intersection(page.getBoxRect(.mediaBox))
    let sideways = page.rotationAngle % 180 != 0
    let w = sideways ? crop.height : crop.width
    let h = sideways ? crop.width : crop.height
    guard w.isFinite, h.isFinite, w >= 1, h >= 1 else { exit(2) }
    func render(_ size: CGFloat) -> CGImage {
        let scale = min(4, size / max(w, h))
        let width = Int((w * scale).rounded()), height = Int((h * scale).rounded())
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                      bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { exit(2) }
        let bounds = CGRect(x: 0, y: 0, width: width, height: height)
        context.setFillColor(gray: 1, alpha: 1)
        context.fill(bounds)
        context.scaleBy(x: CGFloat(width) / w, y: CGFloat(height) / h)
        let displayed = CGRect(x: 0, y: 0, width: w, height: h)
        context.concatenate(page.getDrawingTransform(.cropBox, rect: displayed, rotate: 0, preserveAspectRatio: true))
        context.drawPDFPage(page)
        guard let bitmap = context.makeImage() else { exit(2) }
        return bitmap
    }
    let bitmap = render(2640)
    var language = "en-US"
    var lines = try recognize(bitmap, language: language)
    // English recognition can return fragments or no lines on Korean pages.
    if lines.filter({ $0.confidence >= 0.8 && $0.text.count >= 5 }).count < 2 {
        let korean = try recognize(bitmap, language: "ko-KR")
        let hangul = korean.flatMap { $0.text.unicodeScalars }.filter { (0xAC00...0xD7A3).contains($0.value) }
        if hangul.count >= 10 && korean.count >= lines.count {
            lines = korean
            language = "ko-KR"
        }
    }
    // Short handwritten notes can score highly even when recognition is unstable.
    // Take only an entire observed line, and flag non-unanimous results for review.
    if (1...6).contains(lines.count) {
        let passes = try [CGFloat(1320), CGFloat(1650)].map { try recognize(render($0), language: language) }
        var tieBreakers: [[Line]]?
        for i in lines.indices {
            let box = lines[i].box
            func aligned(_ pass: [Line]) -> Line? {
                let nearby = pass.filter {
                    let overlap = $0.box.intersection(box)
                    return !overlap.isNull && overlap.width * overlap.height >
                        0.55 * max(box.width * box.height, $0.box.width * $0.box.height)
                }
                return nearby.count == 1 ? nearby[0] : nil
            }
            let matches = passes.compactMap(aligned)
            if matches.count == 2 && matches.allSatisfy({ $0.text == lines[i].text }) { continue }
            var votes = [lines[i]] + matches
            var required = 2
            // A split between high and low resolution is common in script.
            // Reuse the extra renders for every disputed line on this page.
            if language == "en-US" {
                if tieBreakers == nil {
                    tieBreakers = try [CGFloat(1024), CGFloat(2100)].map {
                        try recognize(render($0), language: language)
                    }
                }
                votes += (tieBreakers ?? []).compactMap(aligned)
                required = 3
            }
            if let winner = votes.first(where: { vote in votes.filter { $0.text == vote.text }.count >= required }) {
                lines[i] = winner
            }
            lines[i].disagreement = true
        }
    }
    // Recover isolated missing rows in faint handwriting. Keep candidates separate
    // until the independent transcription corroborates them.
    // An English heading and footer can hide Korean dates in the body.
    // Keep the entire observed line, including its own geometry, only when
    // two Korean readings agree and exactly one English line overlaps it.
    if language == "en-US" && !lines.isEmpty {
        let korean = try recognize(bitmap, language: "ko-KR")
        let candidates = korean.filter { line in
            line.text.unicodeScalars.filter { (0xAC00...0xD7A3).contains($0.value) }.count >= 3
        }
        if !candidates.isEmpty {
            let second = try recognize(render(2100), language: "ko-KR")
            for var candidate in candidates {
                let rect = candidate.box
                func overlaps(_ other: Line) -> Bool {
                    let shared = rect.intersection(other.box)
                    return !shared.isNull && shared.width * shared.height >
                        0.55 * max(rect.width * rect.height, other.box.width * other.box.height)
                }
                let indices = lines.indices.filter { overlaps(lines[$0]) }
                guard indices.count == 1, let index = indices.first,
                      second.filter({ overlaps($0) && $0.text == candidate.text }).count == 1,
                      korean.filter({ overlaps($0) }).count == 1,
                      lines[index].text != candidate.text else { continue }
                candidate.disagreement = true
                lines[index] = candidate
            }
        }
    }
    if CommandLine.arguments.contains("--note"), language == "en-US",
       (12...32).contains(lines.count), lines.filter({ $0.box.width < 0.3 }).count >= 4,
       let contrast = enhance(render(1320)), let retry = try? recognize(contrast, language: language) {
        let original = lines
        for var candidate in retry where candidate.text.count >= 22 && lines.count < 40 {
            let mid = candidate.box.midY
            guard let next = lines.firstIndex(where: { $0.box.midY > mid }), next > 0,
                  mid - lines[next-1].box.midY < 0.06, lines[next].box.midY - mid < 0.06,
                  original.allSatisfy({ abs($0.box.midY - mid) > max(0.011, $0.box.height * 0.65) }),
                  !lines.contains(where: { $0.box.intersects(candidate.box) }) else { continue }
            candidate.recovered = true
            candidate.disagreement = true
            lines.insert(candidate, at: next)
        }
    }
    var result = Reading(width: w, height: h, lines: lines)
    // Only expose the visible ink inside the displayed page to an opted-in second reader.
    if CommandLine.arguments.contains("--cursive"), language == "en-US" {
        // Do not use the detected line envelope here. Missing lines are the
        // reason for requesting a separate page-level transcription.
        let image = render(1450)
        for quality in [0.82, 0.62] {
            let bytes = NSMutableData()
            guard let writer = CGImageDestinationCreateWithData(bytes, "public.jpeg" as CFString, 1, nil)
            else { break }
            CGImageDestinationAddImage(writer, image,
                                       [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
            if CGImageDestinationFinalize(writer), bytes.length < 600000 {
                result.note = bytes.base64EncodedString()
                result.fullPage = true
                break
            }
        }
    } else if CommandLine.arguments.contains("--note"), language == "en-US", (1...40).contains(lines.count) {
        let region = lines.reduce(CGRect.null) { $0.union($1.box) }
        let image = render(lines.count > 6 ? 1600 : 2000)
        let bounds = CGRect(x: 0, y: 0, width: image.width, height: image.height)
        let rect = region.applying(CGAffineTransform(scaleX: bounds.width, y: bounds.height))
            .insetBy(dx: -60, dy: -55).intersection(bounds).integral
        let bytes = NSMutableData()
        if let crop = image.cropping(to: rect),
           let writer = CGImageDestinationCreateWithData(bytes, "public.jpeg" as CFString, 1, nil) {
            CGImageDestinationAddImage(writer, crop, [kCGImageDestinationLossyCompressionQuality: lines.count > 6 ? 0.78 : 0.94] as CFDictionary)
            if CGImageDestinationFinalize(writer), bytes.length < 600000 {
                result.note = bytes.base64EncodedString()
            }
        }
    }
    return result
}

do {
    let payload = try JSONEncoder().encode(readPage())
    guard payload.count <= 1024 * 1024 else { exit(2) }
    FileHandle.standardOutput.write(payload)
} catch {
    exit(1)
}
