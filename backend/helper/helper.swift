// Gives the Python backend access to Apple's Vision, AVFoundation, MapKit, WebKit and ImageCaptureCore.
import AVFoundation
import AppKit
import CoreLocation
import ImageCaptureCore
import MapKit
import Vision
import WebKit

let printLock = NSLock()
func emit(_ object: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: object)
    printLock.lock(); defer { printLock.unlock() }
    FileHandle.standardOutput.write(data + Data([10]))
}
func fail(_ message: String) -> Never { emit(["error": message]); exit(1) }
// What a command is given comes on stdin, each as a JSON string on a line of its own. A name can have a line break in it, so never as it is.
func item(_ line: String) -> String {
    guard let text = try? JSONDecoder().decode(String.self, from: Data(line.utf8)) else { fail("The helper couldn't read what it was given") }
    return text
}
func next() -> String? { readLine().map(item) }
func lines() -> [String] { var all: [String] = []; while let l = next() { all.append(l) }; return all }
func box(_ r: CGRect) -> [Double] { [r.minX, 1 - r.maxY, r.width, r.height].map { Double($0) } }

// MARK: vision: "rotation<tab>path" on stdin, one JSON line each. Rotation 0 is unknown, so faces are looked for each way up.

func upright(_ face: VNDetectFaceRectanglesRequest) -> [[Double]] {
    (face.results ?? []).filter { abs($0.roll?.doubleValue ?? 0) < 0.8 }.map { box($0.boundingBox) + [Double($0.confidence)] }
}
func describe(_ print: VNGenerateImageFeaturePrintRequest, _ salient: VNGenerateAttentionBasedSaliencyImageRequest, _ out: inout [String: Any]) {
    if let f = print.results?.first { out["print"] = f.data.base64EncodedString() }
    if let s = salient.results?.first?.salientObjects?.first { out["salient"] = box(s.boundingBox) }
}
func vision() {
    let paths = lines()
    let options: [(String, CGImagePropertyOrientation)] = [("1", .up), ("8", .left), ("6", .right)]
    DispatchQueue.concurrentPerform(iterations: paths.count) { i in
        autoreleasepool {
            let line = paths[i].split(separator: "\t", maxSplits: 1).map(String.init)
            let path = line[1], known = CGImagePropertyOrientation(rawValue: UInt32(line[0]) ?? 0)
            let url = URL(fileURLWithPath: path)
            var faces: [String: Any] = [:], scene: [String: Any] = [:]
            var out: [String: Any] = ["path": path]
            if let known {
                let face = VNDetectFaceRectanglesRequest()
                try? VNImageRequestHandler(url: url, orientation: known).perform([face])
                faces[line[0]] = upright(face)
                let print = VNGenerateImageFeaturePrintRequest(), salient = VNGenerateAttentionBasedSaliencyImageRequest()
                try? VNImageRequestHandler(url: url, orientation: .up).perform([print, salient])
                describe(print, salient, &out)
            }
            for (name, orientation) in known == nil ? options : [] {
                let face = VNDetectFaceRectanglesRequest(), classify = VNClassifyImageRequest()
                let print = VNGenerateImageFeaturePrintRequest(), salient = VNGenerateAttentionBasedSaliencyImageRequest()
                let requests: [VNRequest] = name == "1" ? [face, classify, print, salient] : [face, classify]
                try? VNImageRequestHandler(url: url, orientation: orientation).perform(requests)
                faces[name] = upright(face)
                scene[name] = (classify.results ?? []).reduce(0.0) { $0 + Double($1.confidence * $1.confidence) }
                if name == "1" { describe(print, salient, &out) }
            }
            out["faces"] = faces; out["scene"] = scene
            emit(out)
        }
    }
}

// MARK: faces: a path on stdin, one JSON line each with every face as [x, y, width, height, how far it's turned, quality].

let tileCount = 3, tileOverlap = 0.2

func faces() {
    let paths = lines()
    let queue = OperationQueue()
    // Leaves the Mac to whoever is sorting.
    queue.maxConcurrentOperationCount = 2
    for path in paths {
        queue.addOperation {
            autoreleasepool {
                guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
                    return emit(["path": path, "faces": []])
                }
                var found = look(image)
                // Vision shrinks what it's given, so small faces only show in a part of the picture.
                let side = 1 / (Double(tileCount) - Double(tileCount - 1) * tileOverlap), step = side * (1 - tileOverlap)
                for i in 0..<tileCount * tileCount {
                    let x = Double(i % tileCount) * step, y = Double(i / tileCount) * step
                    let w = Double(image.width), h = Double(image.height)
                    guard let tile = image.cropping(to: CGRect(x: x * w, y: y * h, width: side * w, height: side * h)) else { continue }
                    // One at the edge of a tile is cut off, and whole in another.
                    for f in look(tile) where min(f[0], f[1]) > 0.005 && max(f[0] + f[2], f[1] + f[3]) < 0.995 {
                        found.append([x + f[0] * side, y + f[1] * side, f[2] * side, f[3] * side, f[4], f[5]])
                    }
                }
                emit(["path": path, "faces": found])
            }
        }
    }
    queue.waitUntilAllOperationsAreFinished()
}
func look(_ image: CGImage) -> [[Double]] {
    let handler = VNImageRequestHandler(cgImage: image), face = VNDetectFaceRectanglesRequest(), quality = VNDetectFaceCaptureQualityRequest()
    try? handler.perform([face])
    let found = face.results ?? []
    if found.isEmpty { return [] }
    quality.inputFaceObservations = found
    try? handler.perform([quality])
    let good = quality.results ?? []
    return found.enumerated().map { i, f in
        box(f.boundingBox) + [f.roll?.doubleValue ?? 0, good.count == found.count ? Double(good[i].faceCaptureQuality ?? 0) : 0]
    }
}

// MARK: person: where people are in a photo, as gray pictures: one of all people, and one of each thing in front with much cleaner edges.
// `adobe.py` picks the things that are people. Says how many things there are.

func person(_ path: String, _ folder: String) throws {
    giveUp(after: 60)
    let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path)), people = VNGeneratePersonSegmentationRequest(), front = VNGenerateForegroundInstanceMaskRequest()
    people.qualityLevel = .accurate
    people.outputPixelFormat = kCVPixelFormatType_OneComponent8
    try handler.perform([people, front])
    let context = CIContext(), gray = CGColorSpace(name: CGColorSpace.linearGray)!
    func save(_ mask: CVPixelBuffer, _ name: String) throws {
        try context.writePNGRepresentation(of: CIImage(cvPixelBuffer: mask), to: URL(fileURLWithPath: folder).appendingPathComponent(name), format: .L8, colorSpace: gray)
    }
    guard let all = people.results?.first else { emit(["things": -1]); return }
    try save(all.pixelBuffer, "people.png")
    let things = front.results?.first
    for (i, one) in (things?.allInstances ?? IndexSet()).enumerated() { try save(things!.generateScaledMaskForImage(forInstances: IndexSet(integer: one), from: handler), "thing\(i).png") }
    emit(["things": things?.allInstances.count ?? 0])
}

// MARK: still: a photo that Python can't open, like JPEG XL or a RAW without a picture inside, as a plain one with normal colors.

/// Stops a damaged file from keeping everyone waiting forever. Calling it again gives more time.
final class Patience: @unchecked Sendable {
    static let shared = Patience()
    private let lock = NSLock()
    private var end = Date.distantFuture
    private init() {
        Thread.detachNewThread { while true { Thread.sleep(forTimeInterval: 1); if self.over { fail("It took too long to open, so it may be damaged") } } }
    }
    private var over: Bool { lock.lock(); defer { lock.unlock() }; return Date() > end }
    func set(_ seconds: Double) { lock.lock(); end = Date().addingTimeInterval(seconds); lock.unlock() }
}
func giveUp(after seconds: Double) { Patience.shared.set(seconds) }
/// Getting a video ready can take several times as long as it plays, on a busy Mac.
func giveUp(playing seconds: Double) { giveUp(after: 300 + (seconds.isFinite ? min(max(seconds, 0), 86400) : 0) * 10) }

func still(_ path: String, _ out: String, _ most: Int) {
    giveUp(after: 120)
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), CGImageSourceGetCount(source) > 0 else { fail("It's damaged, or it isn't really a photo.") }
    let main = CGImageSourceGetPrimaryImageIndex(source)
    guard let about = CGImageSourceCopyPropertiesAtIndex(source, main, nil) as? [CFString: Any], let width = about[kCGImagePropertyPixelWidth] as? Int,
          let height = about[kCGImagePropertyPixelHeight] as? Int, width > 0, height > 0 else { fail("It's damaged, or it isn't really a photo.") }
    // Checked before opening it, because a tiny file can hold a picture that fills the memory.
    guard width <= most / height else { fail("It says it's \(width) by \(height) pixels, far more than any phone or camera makes, so it wasn't opened") }
    // A TIFF with decimals comes out black when it's asked for in normal range, though it already is.
    let plainly = CGImageSourceGetType(source) as String? == "public.tiff"
    let options = (plainly ? [:] : [kCGImageSourceDecodeRequest: kCGImageSourceDecodeToSDR]) as CFDictionary
    guard let image = CGImageSourceCreateImageAtIndex(source, main, options), CGImageSourceGetStatusAtIndex(source, main) == .statusComplete,
          let canvas = CGContext(data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                 bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { fail("It's damaged or cut off. If the camera, card or phone still has it, copy it again.") }
    let all = CGRect(x: 0, y: 0, width: image.width, height: image.height)
    canvas.setFillColor(.white)
    canvas.fill(all)
    canvas.draw(image, in: all)
    guard let plain = canvas.makeImage(), let file = CGImageDestinationCreateWithURL(URL(fileURLWithPath: out) as CFURL, "public.tiff" as CFString, 1, nil) else { fail("There wasn't enough memory to open it") }
    CGImageDestinationAddImage(file, plain, nil)
    guard CGImageDestinationFinalize(file) else { fail("The disk may be full") }
    emit(["orientation": about[kCGImagePropertyOrientation] as? Int ?? 1])
}

// MARK: video

// A movie can say that its picture or sound is in another file. One from someone else could then show any video on this Mac, so those aren't opened.
// The option alone isn't enough: exporting goes to the other file all the same.
func opened(_ path: String) async throws -> AVURLAsset {
    let asset = AVURLAsset(url: URL(fileURLWithPath: path), options: [AVURLAssetReferenceRestrictionsKey: AVAssetReferenceRestrictions.forbidAll.rawValue])
    for track in try await asset.load(.tracks) where !(try await track.load(.isSelfContained)) { fail("Its picture or sound is in another file") }
    return asset
}

func video(_ path: String, _ folder: String, _ count: Int) async throws {
    giveUp(after: 120)
    let asset = try await opened(path)
    guard let track = try await asset.loadTracks(withMediaType: .video).first else { fail("No video track") }
    let (size, transform) = try await track.load(.naturalSize, .preferredTransform)
    let shown = size.applying(transform), seconds = try await asset.load(.duration).seconds
    giveUp(playing: seconds)
    var out: [String: Any] = ["duration": seconds, "width": Int(abs(shown.width)), "height": Int(abs(shown.height))]
    for item in try await asset.load(.metadata) {
        guard let id = item.identifier?.rawValue else { continue }
        // Android's place comes as bytes, after its length and language.
        if id.hasSuffix("/%A9xyz"), let data = try? await item.load(.dataValue) { out["location"] = String(decoding: data.dropFirst(4), as: UTF8.self) }
        guard let value = try? await item.load(.stringValue) else { continue }
        if id.hasSuffix("quicktime.creationdate") { out["created"] = value }
        if id.hasSuffix("quicktime.location.ISO6709") || id.hasSuffix("/%A9xyz") { out["location"] = value }
        if id.hasSuffix("quicktime.model") || id.hasSuffix("com.android.model") { out["camera"] = value }
        if id.hasSuffix("quicktime.content.identifier") { out["live_id"] = value }
    }
    if out["created"] == nil, let date = try await asset.load(.creationDate)?.load(.dateValue) {
        out["created"] = ISO8601DateFormatter().string(from: date)
    }
    let generator = AVAssetImageGenerator(asset: asset)
    generator.appliesPreferredTrackTransform = true
    generator.maximumSize = CGSize(width: 2048, height: 2048)
    var frames: [String] = []
    for i in 0..<count {
        let time = CMTime(seconds: seconds * (Double(i) + 0.5) / Double(count), preferredTimescale: 600)
        guard let image = try? await generator.image(at: time).image else { continue }
        let file = "\(folder)/frame\(i).jpg"
        try NSBitmapImageRep(cgImage: image).representation(using: .jpeg, properties: [.compressionFactor: 0.88])!
            .write(to: URL(fileURLWithPath: file))
        frames.append(file)
    }
    out["frames"] = frames
    let proxy = URL(fileURLWithPath: "\(folder)/play.mp4")
    try? FileManager.default.removeItem(at: proxy)
    if let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPreset1280x720) {
        session.shouldOptimizeForNetworkUse = true
        // Everyone who sorts gets this copy, and only the owner may know where it was made.
        session.metadataItemFilter = .forSharing()
        do { try await session.export(to: proxy, as: .mp4); out["proxy"] = true } catch { out["proxy"] = false }
    }
    emit(out)
}

// MARK: Live Photos

func exactFrames(_ path: String) async throws -> AVAssetImageGenerator {
    let generator = AVAssetImageGenerator(asset: try await opened(path))
    generator.appliesPreferredTrackTransform = true
    // The frame that was picked, not the nearest one that's quick to read.
    generator.requestedTimeToleranceBefore = .zero
    generator.requestedTimeToleranceAfter = .zero
    return generator
}

func moments(_ path: String, _ folder: String, _ count: Int) async throws {
    let generator = try await exactFrames(path), seconds = try await generator.asset.load(.duration).seconds
    guard let track = try await generator.asset.loadTracks(withMediaType: .video).first else { fail("This clip has no picture") }
    let (size, transform) = try await track.load(.naturalSize, .preferredTransform)
    let shown = size.applying(transform)
    generator.maximumSize = CGSize(width: 1024, height: 1024)
    var at: [Double] = []
    for i in 0..<count {
        let time = CMTime(seconds: seconds * (Double(i) + 0.5) / Double(count), preferredTimescale: 6000)
        guard let (image, actual) = try? await generator.image(at: time) else { continue }
        // A short clip can have fewer frames than places to look.
        if let last = at.last, actual.seconds - last < 0.001 { continue }
        try NSBitmapImageRep(cgImage: image).representation(using: .jpeg, properties: [.compressionFactor: 0.6])!
            .write(to: URL(fileURLWithPath: "\(folder)/moment-\(at.count).jpg"), options: .atomic)
        at.append(actual.seconds)
    }
    emit(["at": at, "width": Int(abs(shown.width)), "height": Int(abs(shown.height))])
}

func moment(_ path: String, _ out: String, _ seconds: Double) async throws {
    let image = try await exactFrames(path).image(at: CMTime(seconds: seconds, preferredTimescale: 600000)).image
    try NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
    emit(["ok": true])
}

// Copies the picture and sound without re-encoding, leaving out location and other personal details.
func videoShare(_ path: String, _ out: String) async throws {
    let asset = try await opened(path), clean = AVMutableComposition()
    let range = CMTimeRange(start: .zero, duration: try await asset.load(.duration))
    for type in [AVMediaType.video, .audio] {
        for track in try await asset.loadTracks(withMediaType: type) {
            guard let copy = clean.addMutableTrack(withMediaType: type, preferredTrackID: kCMPersistentTrackID_Invalid) else { continue }
            try copy.insertTimeRange(range.intersection(try await track.load(.timeRange)), of: track, at: .zero)
            if type == .video { copy.preferredTransform = try await track.load(.preferredTransform) }
        }
    }
    guard let session = AVAssetExportSession(asset: clean, presetName: AVAssetExportPresetPassthrough) else { fail("This video can't be prepared for sharing") }
    session.metadataItemFilter = .forSharing()
    try await session.export(to: URL(fileURLWithPath: out), as: .mov)
    emit(["ok": true])
}

// A copy at full size that plays everywhere: H.264 with normal colors and no personal details to share, or HEVC that keeps HDR and everything else.
func videoConvert(_ path: String, _ out: String, _ sharing: Bool) async throws {
    let preset = sharing ? AVAssetExportPresetHighestQuality : AVAssetExportPresetHEVCHighestQuality
    giveUp(after: 120)
    let asset = try await opened(path)
    giveUp(playing: try await asset.load(.duration).seconds)
    guard let session = AVAssetExportSession(asset: asset, presetName: preset) else { fail("This video can't be converted") }
    session.shouldOptimizeForNetworkUse = true
    if sharing { session.metadataItemFilter = .forSharing() }
    try await session.export(to: URL(fileURLWithPath: out), as: out.hasSuffix(".mp4") ? .mp4 : .mov)
    emit(["ok": true])
}

// MARK: camera

final class Camera: NSObject, ICDeviceBrowserDelegate, ICCameraDeviceDelegate {
    let browser = ICDeviceBrowser()
    var ready: ((ICCameraDevice) -> Void)?
    var wanted: String?

    func start() {
        browser.delegate = self
        browser.browsedDeviceTypeMask = ICDeviceTypeMask(rawValue: ICDeviceTypeMask.camera.rawValue | ICDeviceLocationTypeMask.local.rawValue)!
        browser.start()
    }
    static func id(_ d: ICDevice) -> String { d.uuidString ?? d.serialNumberString ?? d.name ?? "camera" }
    static func files(_ c: ICCameraDevice) -> [ICCameraFile] { (c.mediaFiles ?? []).compactMap { $0 as? ICCameraFile } }
    static func key(_ f: ICCameraFile) -> String {
        var parts = [f.name ?? "?"], folder = f.parentFolder
        while let p = folder { parts.insert(p.name ?? "", at: 0); folder = p.parentFolder }
        return parts.joined(separator: "/")
    }
    func deviceBrowser(_ b: ICDeviceBrowser, didAdd d: ICDevice, moreComing: Bool) {
        guard let camera = d as? ICCameraDevice, let wanted, Camera.id(d) == wanted else { return }
        camera.delegate = self
        camera.requestOpenSession()
    }
    func deviceBrowser(_ b: ICDeviceBrowser, didRemove d: ICDevice, moreGoing: Bool) {
        if let wanted, Camera.id(d) == wanted { fail("The camera was disconnected") }
    }
    func deviceDidBecomeReady(withCompleteContentCatalog d: ICCameraDevice) { ready?(d); ready = nil }
    func device(_ d: ICDevice, didOpenSessionWithError e: Error?) {
        if let e { fail("Couldn't open the camera: \(e.localizedDescription)") }
        askForOriginals(d)
    }
    // Without this, an iPhone hands over JPEG and H.264 copies made on the spot, and lists those instead of what it really has.
    func askForOriginals(_ d: ICDevice) {
        guard ready != nil, let c = d as? ICCameraDevice, c.capabilities.contains(ICDeviceCapability.cameraDeviceSupportsHEIF.rawValue) else { return }
        c.mediaPresentation = .originalAssets
    }
    func device(_ d: ICDevice, didCloseSessionWithError e: Error?) {}
    func didRemove(_ d: ICDevice) { fail("The camera was disconnected") }
    func cameraDevice(_ c: ICCameraDevice, didAdd items: [ICCameraItem]) {}
    func cameraDevice(_ c: ICCameraDevice, didRemove items: [ICCameraItem]) {}
    func cameraDevice(_ c: ICCameraDevice, didRenameItems items: [ICCameraItem]) {}
    func cameraDevice(_ c: ICCameraDevice, didReceiveThumbnail t: CGImage?, for i: ICCameraItem, error: Error?) {}
    func cameraDevice(_ c: ICCameraDevice, didReceiveMetadata m: [AnyHashable: Any]?, for i: ICCameraItem, error: Error?) {}
    func cameraDevice(_ c: ICCameraDevice, didReceivePTPEvent e: Data) {}
    func cameraDeviceDidChangeCapability(_ c: ICCameraDevice) { askForOriginals(c) }
    func cameraDeviceDidRemoveAccessRestriction(_ d: ICDevice) {}
    func cameraDeviceDidEnableAccessRestriction(_ d: ICDevice) { fail("Unlock the phone. If it asks, tap Trust and enter its passcode, then try again.") }
}

func open(_ id: String, _ use: @escaping (ICCameraDevice) -> Void) -> Never {
    let camera = Camera()
    camera.wanted = id
    camera.ready = use
    camera.start()
    // A phone with many thousands of photos needs minutes to list them, so only give up when it stops getting further.
    func wait(_ before: Int) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 120) {
            guard camera.ready != nil else { return }
            let device = (camera.browser.devices ?? []).first { Camera.id($0) == id } as? ICCameraDevice
            let listed = device?.contentCatalogPercentCompleted ?? 0
            if listed <= before { fail("The camera didn't respond. Check that it's on and unlocked.") }
            wait(listed)
        }
    }
    wait(0)
    withExtendedLifetime(camera) { RunLoop.main.run() }
    exit(0)
}

func cameraList() {
    let camera = Camera()
    camera.start()
    RunLoop.main.run(until: Date().addingTimeInterval(2.5))
    emit(["cameras": (camera.browser.devices ?? []).map { d in
        ["id": Camera.id(d), "name": d.name ?? "Camera", "locked": (d as? ICCameraDevice)?.isAccessRestrictedAppleDevice ?? false]
    }])
}

// Lines up to an empty one, for a command that also listens later.
func first() -> Set<String> { var s = Set<String>(); while let l = readLine(), !l.isEmpty { s.insert(item(l)) }; return s }
// Camera files are matched by size and path, and what's deleted was compared by its contents first.
func sized(_ f: ICCameraFile) -> String { "\(f.fileSize)\t\(Camera.key(f))" }

// A formatted card starts over with the same names, and many cameras make every RAW the same size. So a file was only imported before if one of its times is known too.
func known(_ f: ICCameraFile, _ imported: [String: [Double]]) -> Bool {
    let times = [f.creationDate, f.exifCreationDate, f.fileCreationDate, f.modificationDate, f.fileModificationDate].compactMap { $0?.timeIntervalSince1970 }
    return (imported[sized(f)] ?? []).contains { t in times.contains { abs($0 - t) <= 2 } }
}

// "size<tab>name<tab>time,time" on stdin
func imported() -> [String: [Double]] {
    var out: [String: [Double]] = [:]
    for line in lines() {
        let parts = line.components(separatedBy: "\t")
        out[parts.dropLast().joined(separator: "\t"), default: []] += parts.last!.split(separator: ",").compactMap { Double($0) }
    }
    return out
}

func cameraFetch(_ id: String, _ folder: String, _ wanted: @escaping (ICCameraFile) -> Bool) -> Never {
    open(id) { camera in
        let files = Camera.files(camera).filter(wanted)
        // Originals an iPhone keeps only in iCloud aren't listed. An Android phone lists nothing until it's told to act as a camera.
        emit(["total": files.count, "icloud": camera.iCloudPhotosEnabled, "empty": Camera.files(camera).isEmpty])
        func next(_ i: Int) {
            guard i < files.count else { emit(["finished": true]); exit(0) }
            let f = files[i], name = "\(i)-\(f.name ?? "file")"
            let options: [ICDownloadOption: Any] = [.downloadsDirectoryURL: URL(fileURLWithPath: folder), .saveAsFilename: name, .overwrite: true]
            f.requestDownload(options: options) { saved, error in
                var out: [String: Any] = ["key": Camera.key(f), "name": f.name ?? "file", "size": Int(f.fileSize)]
                if let error { out["error"] = error.localizedDescription } else { out["path"] = "\(folder)/\(saved ?? name)" }
                if let d = f.exifCreationDate ?? f.creationDate { out["created"] = d.timeIntervalSince1970 }
                emit(out)
                DispatchQueue.main.async { next(i + 1) }
            }
        }
        next(0)
    }
}

// Hands over each file, waits for "delete" or anything else, and then deletes exactly the file it handed over. All in one session,
// so nothing is ever looked up again by its name. stdin: the files, an empty line, and then an answer for each one with a path.
func cameraFree(_ id: String, _ folder: String, _ wanted: Set<String>) -> Never {
    open(id) { camera in
        guard camera.capabilities.contains(ICDeviceCapability.cameraDeviceCanDeleteOneFile.rawValue) else { fail("This camera doesn't allow deleting over USB. Use its card instead.") }
        let files = Camera.files(camera).filter { wanted.contains(sized($0)) }
        let named = Dictionary(grouping: files, by: sized)
        func next(_ i: Int) {
            guard i < files.count else { emit(["finished": true]); exit(0) }
            let f = files[i], name = "\(i)-\(f.name ?? "file")"
            func tell(_ more: [String: Any]) { emit(["key": Camera.key(f), "size": Int(f.fileSize)].merging(more) { $1 }) }
            func goOn() { DispatchQueue.main.async { next(i + 1) } }
            // As on two cards. Which is which can't be told by name.
            guard named[sized(f)]!.count == 1 else { tell(["twice": true]); return goOn() }
            f.requestDownload(options: [.downloadsDirectoryURL: URL(fileURLWithPath: folder), .saveAsFilename: name, .overwrite: true]) { saved, error in
                if let error { tell(["error": error.localizedDescription]); return goOn() }
                tell(["path": "\(folder)/\(saved ?? name)"])
                // Not on the main thread, which has to notice when the camera goes away.
                DispatchQueue.global().async {
                    let answer = readLine()
                    DispatchQueue.main.async {
                        guard let answer else { exit(0) }
                        guard answer == "delete" else { return goOn() }
                        guard Camera.files(camera).contains(where: { $0 === f }) else { tell(["error": "It isn't on the camera anymore"]); return goOn() }
                        _ = camera.requestDeleteFiles([f], deleteFailed: { _ in }) { result, error in
                            let gone = (result[.successful] ?? []).contains { $0 === f }
                            tell(gone ? ["deleted": true] : ["error": error?.localizedDescription ?? "The camera didn't delete it"])
                            goOn()
                        }
                    }
                }
            }
        }
        next(0)
    }
}

// stdin: folders. Says for each if it's in something that Finder shows as one file, like a Photos library, or if that can't be told.
func packages() {
    for path in lines() {
        var at = URL(fileURLWithPath: path), inside = false
        while at.path != "/" && !inside {
            inside = (try? at.resourceValues(forKeys: [.isPackageKey]))?.isPackage ?? true
            at.deleteLastPathComponent()
        }
        emit(["key": path, "inside": inside])
    }
}

// stdin: files to move to the Mac's Trash. Only one that's in `looks`, which is {file: [number, size, time]} as JSON, is touched, and only a file that is that one stays there.
// Says where each one is then, so it can be put back.
func trash(_ looks: String) {
    // By their letters, because two names that Swift calls the same can be two files.
    var wanted: [[UInt8]: [Int64]] = [:]
    for (path, look) in (try? JSONDecoder().decode([String: [Int64]].self, from: Data(looks.utf8))) ?? [:] { wanted[Array(path.utf8)] = look }
    for path in lines() {
        func now(_ at: String) -> [Int64]? {
            var st = stat()
            guard lstat(at, &st) == 0, st.st_mode & S_IFMT == S_IFREG else { return nil }
            return [Int64(st.st_ino), Int64(st.st_size), Int64(st.st_mtimespec.tv_sec) * 1_000_000_000 + Int64(st.st_mtimespec.tv_nsec)]
        }
        guard let want = wanted[Array(path.utf8)] else { emit(["key": path, "error": "It wasn't on the list, so it wasn't touched"]); continue }
        guard now(path) == want else { emit(["key": path, "error": "It changed just now, so it wasn't touched"]); continue }
        var there: NSURL?
        do { try FileManager.default.trashItem(at: URL(fileURLWithPath: path), resultingItemURL: &there) } catch { emit(["key": path, "error": error.localizedDescription]); continue }
        let to = there?.path ?? ""
        // It's moved by its name, so what arrived is compared too. Another file that had the name by then goes straight back, never over something.
        if now(to) != want {
            let back = renamex_np(to, path, UInt32(RENAME_EXCL)) == 0
            emit(["key": path, "error": back ? "Another file had this name by then, so it was put back" : "Another file had this name by then and is in the Trash now. Put it back from there"])
            continue
        }
        emit(["trashed": path, "to": to])
    }
}

// MARK: places: "latitude<tab>longitude" on stdin, one JSON line each with what Apple calls the place.

func places() async {
    var line = 0
    while let text = next() {
        let at = text.split(separator: "\t").compactMap { Double($0) }
        // No name is fine: the owner can write one. Asked one at a time, because Apple refuses many at once.
        let found = at.count == 2 ? try? await CLGeocoder().reverseGeocodeLocation(CLLocation(latitude: at[0], longitude: at[1])).first : nil
        let name = found?.locality ?? found?.areasOfInterest?.first ?? found?.subAdministrativeArea ?? found?.administrativeArea ?? found?.inlandWater ?? found?.ocean ?? ""
        emit(["key": line, "name": name, "area": found?.subLocality ?? "", "sight": found?.areasOfInterest?.first ?? ""])
        line += 1
    }
}

// MARK: map: "latitude<tab>longitude" on stdin. Draws a map with all of them on it, and says where each one is, in points from its top left corner.

func map(_ out: String, _ width: Double, _ height: Double) async throws {
    let world = MKMapRect.world.width
    var at: [MKMapPoint] = [], text = next()
    while let line = text {
        let p = line.split(separator: "\t").compactMap { Double($0) }
        guard p.count == 2, CLLocationCoordinate2DIsValid(.init(latitude: p[0], longitude: p[1])) else { fail("That isn't a place") }
        at.append(MKMapPoint(CLLocationCoordinate2D(latitude: p[0], longitude: p[1])))
        text = next()
    }
    guard let first = at.first else { fail("There's no place to show") }
    // Fiji is one place, not both ends of the map.
    let wide = { (p: [MKMapPoint]) in p.map(\.x).max()! - p.map(\.x).min()! }
    let across = at.map { MKMapPoint(x: $0.x < world / 2 ? $0.x + world : $0.x, y: $0.y) }
    if wide(across) < wide(at) { at = across }
    let around = at.reduce(MKMapRect.null) { $0.union(MKMapRect(origin: $1, size: MKMapSize(width: 0, height: 0))) }
    // Room for the pins at the edges, and never closer than a few streets.
    let least = 900 * MKMapPointsPerMeterAtLatitude(first.coordinate.latitude)
    let scale = max(around.width / max(width - 96, 1), around.height / max(height - 96, 1), least / width)
    let options = MKMapSnapshotter.Options()
    options.size = CGSize(width: width, height: height)
    options.mapRect = MKMapRect(x: around.midX - scale * width / 2, y: around.midY - scale * height / 2, width: scale * width, height: scale * height)
    options.appearance = NSAppearance(named: .darkAqua)
    let look = MKStandardMapConfiguration(elevationStyle: .flat, emphasisStyle: .muted)
    look.pointOfInterestFilter = .excludingAll
    options.preferredConfiguration = look
    // Without a connection it can wait for a very long time.
    let patience = Task { try await Task.sleep(nanoseconds: 25_000_000_000); fail("Apple didn't send the map. Check the connection and try again.") }
    let shot = try await MKMapSnapshotter(options: options).start()
    patience.cancel()
    guard let image = shot.image.cgImage(forProposedRect: nil, context: nil, hints: nil) else { fail("The map couldn't be drawn") }
    try NSBitmapImageRep(cgImage: image).representation(using: .jpeg, properties: [.compressionFactor: 0.85])!.write(to: URL(fileURLWithPath: out), options: .atomic)
    // What was drawn can cover less than was asked for, because the world is only so tall. Its points count from the bottom.
    let middle = MKMapPoint(x: around.midX, y: around.midY), next = MKMapPoint(x: around.midX + scale * 10, y: around.midY)
    let center = shot.point(for: middle.coordinate), step = (shot.point(for: next.coordinate).x - center.x) / (scale * 10)
    emit(["pins": at.map { p -> Any in
        let x = center.x + (p.x - middle.x) * step, y = height - center.y + (p.y - middle.y) * step
        return x >= 0 && x <= width && y >= 0 && y <= height ? [Double(x), Double(y)] : NSNull()
    }])
}

// MARK: journey-video: opens the page of a journey and writes what it draws, frame by frame, as H.264 that phones and Instagram take.

final class Opened: NSObject, WKNavigationDelegate {
    var over: ((String?) -> Void)?
    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) { over?(nil) }
    func webView(_ view: WKWebView, didFail navigation: WKNavigation!, withError e: Error) { over?(e.localizedDescription) }
    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError e: Error) { over?(e.localizedDescription) }
    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { fail("The page of the journey stopped. Try again.") }
}

@MainActor func journeyVideo(_ page: String, _ out: String, _ width: Int, _ height: Int, _ dots: Int, _ rate: Int, _ seconds: Double, _ mark: String) async throws {
    NSApplication.shared.setActivationPolicy(.prohibited)
    // Without this macOS may put a page that nobody sees to sleep.
    let busy = ProcessInfo.processInfo.beginActivity(options: .userInitiated, reason: "Drawing a video")
    defer { ProcessInfo.processInfo.endActivity(busy) }
    giveUp(after: 120)
    let settings = WKWebViewConfiguration()
    settings.websiteDataStore = .nonPersistent()
    let opened = Opened(), url = URL(fileURLWithPath: page)
    func open() async -> WKWebView {
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 400, height: 400), configuration: settings)
        view.navigationDelegate = opened
        let problem: String? = await withCheckedContinuation { go in
            opened.over = { go.resume(returning: $0); opened.over = nil }
            view.loadFileURL(url, allowingReadAccessTo: url)
        }
        if let problem { fail(problem) }
        return view
    }
    var view = await open(), since = Date()
    let w = width * dots, h = height * dots
    let writer = try AVAssetWriter(outputURL: URL(fileURLWithPath: out), fileType: .mp4)
    writer.shouldOptimizeForNetworkUse = true
    let note = AVMutableMetadataItem()
    note.identifier = .commonIdentifierSoftware
    note.value = mark as NSString
    note.dataType = kCMMetadataBaseDataType_UTF8 as String
    writer.metadata = [note]
    let input = AVAssetWriterInput(mediaType: .video, outputSettings: [
        AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: w, AVVideoHeightKey: h,
        AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2, AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2, AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2],
        AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: w * h * rate / 10, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel, AVVideoMaxKeyFrameIntervalKey: rate * 2, AVVideoExpectedSourceFrameRateKey: rate]])
    input.expectsMediaDataInRealTime = false
    let frames = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: w, kCVPixelBufferHeightKey as String: h])
    writer.add(input)
    guard writer.startWriting() else { throw writer.error ?? CocoaError(.fileWriteUnknown) }
    writer.startSession(atSourceTime: .zero)
    let total = Int((seconds * Double(rate)).rounded()), colors = CGColorSpace(name: CGColorSpace.sRGB)!
    for n in 0..<total {
        // macOS slows a page that nobody sees down to almost nothing after half a minute. A frame only depends on its time, so a new page goes on where the last one was.
        if Date().timeIntervalSince(since) > 15 { view = await open(); since = Date() }
        // For each frame, so a long video has all the time it needs.
        giveUp(after: 120)
        guard let text = try await view.callAsyncJavaScript("return window.film.frame(at, w, h, dots)", arguments: ["at": Double(n) / Double(rate), "w": width, "h": height, "dots": dots], contentWorld: .page) as? String,
              let data = Data(base64Encoded: text), let source = CGImageSourceCreateWithData(data as CFData, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil), image.width == w, image.height == h
        else { fail("A frame of the video couldn't be drawn") }
        var buffer: CVPixelBuffer?
        guard let pool = frames.pixelBufferPool, CVPixelBufferPoolCreatePixelBuffer(nil, pool, &buffer) == kCVReturnSuccess, let buffer else { fail("There isn't enough memory for the video") }
        CVPixelBufferLockBaseAddress(buffer, [])
        let paper = CGContext(data: CVPixelBufferGetBaseAddress(buffer), width: w, height: h, bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer), space: colors,
                              bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
        paper?.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        CVPixelBufferUnlockBaseAddress(buffer, [])
        // The same numbers players expect of any video, or some show it with other colors.
        CVBufferSetAttachment(buffer, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
        CVBufferSetAttachment(buffer, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2, .shouldPropagate)
        CVBufferSetAttachment(buffer, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
        while !input.isReadyForMoreMediaData {
            guard writer.status == .writing else { throw writer.error ?? CocoaError(.fileWriteUnknown) }
            try await Task.sleep(nanoseconds: 2_000_000)
        }
        guard frames.append(buffer, withPresentationTime: CMTime(value: CMTimeValue(n), timescale: CMTimeScale(rate))) else { throw writer.error ?? CocoaError(.fileWriteUnknown) }
        if n % 10 == 0 { emit(["frame": n, "total": total]) }
    }
    input.markAsFinished()
    writer.endSession(atSourceTime: CMTime(value: CMTimeValue(total), timescale: CMTimeScale(rate)))
    await writer.finishWriting()
    guard writer.status == .completed else { throw writer.error ?? CocoaError(.fileWriteUnknown) }
    emit(["ok": true])
}

let a = CommandLine.arguments
switch a.count > 1 ? a[1] : "" {
case "vision": vision()
case "faces": faces()
case "person": do { try person(a[2], a[3]) } catch { fail(error.localizedDescription) }
case "still": still(a[2], a[3], Int(a[4])!)
case "video": do { try await video(a[2], a[3], Int(a[4])!) } catch { fail(error.localizedDescription) }
case "video-share": do { try await videoShare(a[2], a[3]) } catch { fail(error.localizedDescription) }
case "video-convert": do { try await videoConvert(a[2], a[3], a[4] == "private") } catch { fail(error.localizedDescription) }
case "moments": do { try await moments(a[2], a[3], Int(a[4])!) } catch { fail(error.localizedDescription) }
case "moment": do { try await moment(a[2], a[3], Double(a[4])!) } catch { fail(error.localizedDescription) }
case "places": await places()
case "map": do { try await map(a[2], Double(a[3])!, Double(a[4])!) } catch { fail(error.localizedDescription) }
case "journey-video": do { try await journeyVideo(a[2], a[3], Int(a[4])!, Int(a[5])!, Int(a[6])!, Int(a[7])!, Double(a[8])!, a[9]) } catch { fail(error.localizedDescription) }
case "trash": trash(a.count > 2 ? a[2] : "")
case "packages": packages()
case "camera-list": cameraList()
case "camera-fetch":
    let before = imported()
    // One that's left out is named, because the trip may only have it on a drive.
    cameraFetch(a[2], a[3]) { f in
        guard known(f, before) else { return true }
        emit(["skipped": Camera.key(f), "size": Int(f.fileSize)])
        return false
    }
case "camera-check": let only = Set(lines()); cameraFetch(a[2], a[3]) { only.contains(sized($0)) }
case "camera-free": let keys = first(); cameraFree(a[2], a[3], keys)
default: fail("Unknown command")
}
