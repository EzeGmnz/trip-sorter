// Gives the Python backend access to Apple's Vision, AVFoundation and ImageCaptureCore.
import AVFoundation
import AppKit
import CoreLocation
import ImageCaptureCore
import Vision

let printLock = NSLock()
func emit(_ object: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: object)
    printLock.lock(); defer { printLock.unlock() }
    FileHandle.standardOutput.write(data + Data([10]))
}
func fail(_ message: String) -> Never { emit(["error": message]); exit(1) }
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
    var paths: [String] = []
    while let line = readLine() { paths.append(line) }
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
    var paths: [String] = []
    while let line = readLine() { paths.append(line) }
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

// MARK: video

func video(_ path: String, _ folder: String, _ count: Int) async throws {
    let asset = AVURLAsset(url: URL(fileURLWithPath: path))
    guard let track = try await asset.loadTracks(withMediaType: .video).first else { fail("No video track") }
    let (size, transform) = try await track.load(.naturalSize, .preferredTransform)
    let shown = size.applying(transform), seconds = try await asset.load(.duration).seconds
    var out: [String: Any] = ["duration": seconds, "width": Int(abs(shown.width)), "height": Int(abs(shown.height))]
    for item in try await asset.load(.metadata) {
        guard let id = item.identifier?.rawValue, let value = try? await item.load(.stringValue) else { continue }
        if id.hasSuffix("quicktime.creationdate") { out["created"] = value }
        if id.hasSuffix("quicktime.location.ISO6709") { out["location"] = value }
        if id.hasSuffix("quicktime.model") { out["camera"] = value }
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
        do { try await session.export(to: proxy, as: .mp4); out["proxy"] = true } catch { out["proxy"] = false }
    }
    emit(out)
}

// MARK: Live Photos

func exactFrames(_ path: String) -> AVAssetImageGenerator {
    let generator = AVAssetImageGenerator(asset: AVURLAsset(url: URL(fileURLWithPath: path)))
    generator.appliesPreferredTrackTransform = true
    // The frame that was picked, not the nearest one that's quick to read.
    generator.requestedTimeToleranceBefore = .zero
    generator.requestedTimeToleranceAfter = .zero
    return generator
}

func moments(_ path: String, _ folder: String, _ count: Int) async throws {
    let generator = exactFrames(path), seconds = try await generator.asset.load(.duration).seconds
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
    let asset = AVURLAsset(url: URL(fileURLWithPath: path)), clean = AVMutableComposition()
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
    func device(_ d: ICDevice, didOpenSessionWithError e: Error?) { if let e { fail("Couldn't open the camera: \(e.localizedDescription)") } }
    func device(_ d: ICDevice, didCloseSessionWithError e: Error?) {}
    func didRemove(_ d: ICDevice) { fail("The camera was disconnected") }
    func cameraDevice(_ c: ICCameraDevice, didAdd items: [ICCameraItem]) {}
    func cameraDevice(_ c: ICCameraDevice, didRemove items: [ICCameraItem]) {}
    func cameraDevice(_ c: ICCameraDevice, didRenameItems items: [ICCameraItem]) {}
    func cameraDevice(_ c: ICCameraDevice, didReceiveThumbnail t: CGImage?, for i: ICCameraItem, error: Error?) {}
    func cameraDevice(_ c: ICCameraDevice, didReceiveMetadata m: [AnyHashable: Any]?, for i: ICCameraItem, error: Error?) {}
    func cameraDevice(_ c: ICCameraDevice, didReceivePTPEvent e: Data) {}
    func cameraDeviceDidChangeCapability(_ c: ICCameraDevice) {}
    func cameraDeviceDidRemoveAccessRestriction(_ d: ICDevice) {}
    func cameraDeviceDidEnableAccessRestriction(_ d: ICDevice) { fail("Unlock the device and tap Trust, then try again") }
}

func open(_ id: String, _ use: @escaping (ICCameraDevice) -> Void) -> Never {
    let camera = Camera()
    camera.wanted = id
    camera.ready = use
    camera.start()
    DispatchQueue.main.asyncAfter(deadline: .now() + 120) { if camera.ready != nil { fail("The camera didn't respond. Check that it's on and unlocked.") } }
    withExtendedLifetime(camera) { RunLoop.main.run() }
    exit(0)
}

func cameraList() {
    let camera = Camera()
    camera.start()
    RunLoop.main.run(until: Date().addingTimeInterval(2.5))
    emit(["cameras": (camera.browser.devices ?? []).map { ["id": Camera.id($0), "name": $0.name ?? "Camera"] }])
}

func lines() -> Set<String> { var s = Set<String>(); while let l = readLine() { s.insert(l) }; return s }
// Camera files are matched by size and path, so a new photo with an old name is never taken for the old one.
func sized(_ f: ICCameraFile) -> String { "\(f.fileSize)\t\(Camera.key(f))" }

func cameraFetch(_ id: String, _ folder: String, only: Set<String>?, skip: Set<String>) -> Never {
    open(id) { camera in
        let files = Camera.files(camera).filter { only?.contains(sized($0)) ?? !skip.contains(sized($0)) }
        emit(["total": files.count])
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

func cameraDelete(_ id: String, _ keys: Set<String>) -> Never {
    open(id) { camera in
        guard camera.capabilities.contains(ICDeviceCapability.cameraDeviceCanDeleteOneFile.rawValue) else { fail("This camera doesn't allow deleting over USB. Use its card instead.") }
        let files = Camera.files(camera).filter { keys.contains(sized($0)) }
        _ = camera.requestDeleteFiles(files, deleteFailed: { _ in }) { result, error in
            let gone = (result[.successful] ?? []).compactMap { $0 as? ICCameraFile }.map(Camera.key)
            emit(["deleted": gone, "problem": error?.localizedDescription ?? ""])
            exit(0)
        }
    }
}

// stdin: files to move to the Mac's Trash
func trash() {
    for path in lines() {
        do { try FileManager.default.trashItem(at: URL(fileURLWithPath: path), resultingItemURL: nil); emit(["trashed": path]) }
        catch { emit(["key": path, "error": error.localizedDescription]) }
    }
}

// MARK: places: "latitude<tab>longitude" on stdin, one JSON line each with what Apple calls the place.

func places() async {
    var line = 0
    while let text = readLine() {
        let at = text.split(separator: "\t").compactMap { Double($0) }
        // No name is fine: the owner can write one. Asked one at a time, because Apple refuses many at once.
        let found = at.count == 2 ? try? await CLGeocoder().reverseGeocodeLocation(CLLocation(latitude: at[0], longitude: at[1])).first : nil
        let name = found?.locality ?? found?.areasOfInterest?.first ?? found?.subAdministrativeArea ?? found?.administrativeArea ?? found?.inlandWater ?? found?.ocean ?? ""
        emit(["key": line, "name": name])
        line += 1
    }
}

let a = CommandLine.arguments
switch a.count > 1 ? a[1] : "" {
case "vision": vision()
case "faces": faces()
case "video": do { try await video(a[2], a[3], Int(a[4])!) } catch { fail(error.localizedDescription) }
case "video-share": do { try await videoShare(a[2], a[3]) } catch { fail(error.localizedDescription) }
case "moments": do { try await moments(a[2], a[3], Int(a[4])!) } catch { fail(error.localizedDescription) }
case "moment": do { try await moment(a[2], a[3], Double(a[4])!) } catch { fail(error.localizedDescription) }
case "places": await places()
case "trash": trash()
case "camera-list": cameraList()
case "camera-fetch": let skip = lines(); cameraFetch(a[2], a[3], only: nil, skip: skip)
case "camera-check": let only = lines(); cameraFetch(a[2], a[3], only: only, skip: [])
case "camera-delete": let keys = lines(); cameraDelete(a[2], keys)
default: fail("Unknown command")
}
