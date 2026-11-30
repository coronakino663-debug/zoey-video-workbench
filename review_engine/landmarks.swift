import Foundation
import AVFoundation
import Vision

// All positions are normalised display coordinates, top left origin.
let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let generator = AVAssetImageGenerator(asset: asset)
generator.appliesPreferredTrackTransform = true
generator.maximumSize = CGSize(width: 420, height: 540)
generator.requestedTimeToleranceAfter = CMTime(seconds: 0.12, preferredTimescale: 600)
generator.requestedTimeToleranceBefore = generator.requestedTimeToleranceAfter
var results: [String: [String: [Double]]] = [:]
for arg in CommandLine.arguments.dropFirst(2) {
    guard let ms = Double(arg) else { continue }
    var points: [String: [Double]] = [:]
    do {
        let image = try generator.copyCGImage(at: CMTime(seconds: ms / 1000, preferredTimescale: 600), actualTime: nil)
        let face = VNDetectFaceRectanglesRequest()
        let hands = VNDetectHumanHandPoseRequest()
        hands.maximumHandCount = 2
        let handler = VNImageRequestHandler(cgImage: image)
        try handler.perform([face])
        if let f = face.results?.max(by: { $0.boundingBox.width < $1.boundingBox.width }) {
            let b = f.boundingBox
            points["face"] = [b.midX, 1-b.midY, b.width, b.height]
        }
        try handler.perform([hands])
        let fx = points["face"]?.first ?? 0.5
        let fingers = (hands.results ?? []).compactMap { try? $0.recognizedPoint(.indexTip) }.filter { $0.confidence > 0.42 }
        if let f = fingers.max(by: { abs($0.location.x-fx) < abs($1.location.x-fx) }) {
            points["hand"] = [f.location.x, 1-f.location.y]
        }
    } catch {}
    results[arg] = points
}
let output = try JSONSerialization.data(withJSONObject: results)
FileHandle.standardOutput.write(output)
