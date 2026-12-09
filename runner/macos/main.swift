import Cocoa
import Foundation
import AVFoundation
import Carbon
import CoreMedia
#if canImport(ScreenCaptureKit)
import ScreenCaptureKit
#endif

// ==============================================================================
// CRACKER Standalone Runner — Hardened Stealth Desktop Overlay (macOS)
// - Pure CALayer translucent HUD (zero NSVisualEffectView backdrop blur artifacts)
// - Zero tooltips (prevents NSToolTipPanel child window capture leaks)
// - Carbon RegisterEventHotKey global hotkeys (zero Accessibility permission needed,
//   consumes keys so Chrome/VS Code/IDE never receives them)
// - Hands-free keyboard control: hide/show, Ghost mode, scroll up/down,
//   minimal headerless mode, clear screen, audio toggle, and 1..5 quick signals
// - Optional macOS 13+ ScreenCaptureKit system audio capture (hear interviewer on AirPods)
// - NSWindow.sharingType = .none + .screenSaver + .transient + zero shadow
// ==============================================================================

weak var gHotkeyDelegate: OverlayAppDelegate?

private func carbonHotkeyCallback(
    _ nextHandler: EventHandlerCallRef?,
    _ event: EventRef?,
    _ userData: UnsafeMutableRawPointer?
) -> OSStatus {
    guard let event = event else { return noErr }
    var hotKeyID = EventHotKeyID()
    let status = GetEventParameter(
        event,
        EventParamName(kEventParamDirectObject),
        EventParamType(typeEventHotKeyID),
        nil,
        MemoryLayout<EventHotKeyID>.size,
        nil,
        &hotKeyID
    )
    if status == noErr {
        DispatchQueue.main.async {
            gHotkeyDelegate?.handleGlobalHotkey(id: hotKeyID.id)
        }
    }
    return noErr
}

class StealthTextView: NSTextView {
    override func resetCursorRects() {
        self.addCursorRect(self.bounds, cursor: NSCursor.arrow)
    }
}

class ResizeGripView: NSView {
    private var initialMouseLocation: NSPoint = .zero
    private var initialWindowFrame: NSRect = .zero

    override func resetCursorRects() {
        self.addCursorRect(self.bounds, cursor: NSCursor.arrow)
    }

    override func mouseDown(with event: NSEvent) {
        guard let win = self.window else { return }
        initialMouseLocation = NSEvent.mouseLocation
        initialWindowFrame = win.frame
    }

    override func mouseDragged(with event: NSEvent) {
        guard let win = self.window else { return }
        let currentMouse = NSEvent.mouseLocation
        let deltaX = currentMouse.x - initialMouseLocation.x
        let deltaY = currentMouse.y - initialMouseLocation.y

        let minWidth: CGFloat = 660
        let minHeight: CGFloat = 160

        let newWidth = max(minWidth, initialWindowFrame.width + deltaX)
        let newHeight = max(minHeight, initialWindowFrame.height - deltaY)
        let newY = initialWindowFrame.maxY - newHeight

        win.setFrame(NSRect(x: initialWindowFrame.origin.x, y: newY, width: newWidth, height: newHeight), display: true)
    }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        NSColor(white: 1.0, alpha: 0.25).setStroke()
        let path = NSBezierPath()
        path.lineWidth = 1.2
        path.move(to: NSPoint(x: bounds.maxX - 3, y: bounds.minY + 11))
        path.line(to: NSPoint(x: bounds.maxX - 11, y: bounds.minY + 3))
        path.move(to: NSPoint(x: bounds.maxX - 3, y: bounds.minY + 6))
        path.line(to: NSPoint(x: bounds.maxX - 6, y: bounds.minY + 3))
        path.stroke()
    }
}

class OverlayWindow: NSPanel {
    override var canBecomeKey: Bool { return false }
    override var canBecomeMain: Bool { return false }

    init(contentRect: NSRect) {
        super.init(
            contentRect: contentRect,
            styleMask: [.borderless, .resizable, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        self.sharingType = .none
        self.level = .screenSaver
        self.canHide = false
        self.isOpaque = false
        self.hasShadow = false
        self.backgroundColor = .clear
        self.ignoresMouseEvents = false
        self.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle, .transient]
        self.isMovableByWindowBackground = true
        self.minSize = NSSize(width: 660, height: 160)

        self.setAccessibilityElement(false)
        self.setAccessibilityRole(nil)
    }
}

class DraggableHeaderView: NSView {
    override func mouseDown(with event: NSEvent) {
        window?.performDrag(with: event)
    }
    override func resetCursorRects() {
        self.addCursorRect(self.bounds, cursor: NSCursor.arrow)
    }
}

class DraggableContainerView: NSView {
    override func mouseDown(with event: NSEvent) {
        window?.performDrag(with: event)
    }
    override func resetCursorRects() {
        self.addCursorRect(self.bounds, cursor: NSCursor.arrow)
    }
}

// MARK: - Microphone Capture (16kHz Mono PCM16)
class MicCaptureEngine {
    private let audioEngine = AVAudioEngine()
    private var isRunning = false
    private let audioQueue = DispatchQueue(label: "com.systemui.audio.mic", qos: .userInteractive)
    private let onAudioChunk: (String) -> Void
    private var audioConverter: AVAudioConverter?
    private var targetFormat: AVAudioFormat?

    init(onAudioChunk: @escaping (String) -> Void) {
        self.onAudioChunk = onAudioChunk
    }

    func start() {
        guard !isRunning else { return }
        if #available(macOS 10.14, *) {
            let status = AVCaptureDevice.authorizationStatus(for: .audio)
            if status == .notDetermined {
                AVCaptureDevice.requestAccess(for: .audio) { [weak self] granted in
                    if granted {
                        DispatchQueue.main.async { self?.startEngine() }
                    }
                }
                return
            } else if status != .authorized {
                return
            }
        }
        startEngine()
    }

    private func startEngine() {
        guard !isRunning else { return }
        let inputNode = audioEngine.inputNode
        let bus = 0
        let recordingFormat = inputNode.outputFormat(forBus: bus)

        if let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000.0, channels: 1, interleaved: false) {
            self.targetFormat = target
            self.audioConverter = AVAudioConverter(from: recordingFormat, to: target)
        }

        inputNode.removeTap(onBus: bus)
        inputNode.installTap(onBus: bus, bufferSize: 2048, format: recordingFormat) { [weak self] (buffer, _) in
            guard let self = self else { return }
            self.audioQueue.async {
                self.processBuffer(buffer, originalFormat: recordingFormat)
            }
        }

        do {
            try audioEngine.start()
            isRunning = true
        } catch {
            // Silently fail if mic unavailable
        }
    }

    func stop() {
        guard isRunning else { return }
        audioEngine.inputNode.removeTap(onBus: 0)
        audioEngine.stop()
        isRunning = false
    }

    var active: Bool { return isRunning }

    private func processBuffer(_ buffer: AVAudioPCMBuffer, originalFormat: AVAudioFormat) {
        if let converter = self.audioConverter, let targetFormat = self.targetFormat {
            let ratio = 16000.0 / originalFormat.sampleRate
            let targetCapacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio + 16)
            if let convertedBuffer = AVAudioPCMBuffer(pcmFormat: targetFormat, frameCapacity: targetCapacity) {
                var error: NSError? = nil
                var hasSupplied = false
                let inputBlock: AVAudioConverterInputBlock = { _, outStatus in
                    if !hasSupplied {
                        hasSupplied = true
                        outStatus.pointee = .haveData
                        return buffer
                    } else {
                        outStatus.pointee = .noDataNow
                        return nil
                    }
                }
                let status = converter.convert(to: convertedBuffer, error: &error, withInputFrom: inputBlock)
                if status != .error && error == nil, let channelData = convertedBuffer.floatChannelData?[0] {
                    let frameLength = Int(convertedBuffer.frameLength)
                    if frameLength > 0 {
                        var pcm16Data = Data(capacity: frameLength * 2)
                        for i in 0..<frameLength {
                            let clamped = max(-1.0, min(1.0, channelData[i]))
                            var int16Sample = Int16(clamped * 32767.0)
                            withUnsafeBytes(of: &int16Sample) { pcm16Data.append(contentsOf: $0) }
                        }
                        self.onAudioChunk(pcm16Data.base64EncodedString())
                        return
                    }
                }
            }
        }

        guard let channelData = buffer.floatChannelData?[0] else { return }
        let frameLength = Int(buffer.frameLength)
        guard frameLength > 0 else { return }
        var pcm16Data = Data(capacity: frameLength * 2)
        for i in 0..<frameLength {
            let clamped = max(-1.0, min(1.0, channelData[i]))
            var int16Sample = Int16(clamped * 32767.0)
            withUnsafeBytes(of: &int16Sample) { pcm16Data.append(contentsOf: $0) }
        }
        self.onAudioChunk(pcm16Data.base64EncodedString())
    }
}

// MARK: - System Audio Capture (macOS 13+ ScreenCaptureKit, hears interviewer on headphones/AirPods)
#if canImport(ScreenCaptureKit)
@available(macOS 13.0, *)
class SystemAudioCaptureEngine: NSObject, SCStreamOutput {
    private var stream: SCStream?
    private var isRunning = false
    private let audioQueue = DispatchQueue(label: "com.systemui.audio.sys", qos: .userInteractive)
    private let onAudioChunk: (String) -> Void

    init(onAudioChunk: @escaping (String) -> Void) {
        self.onAudioChunk = onAudioChunk
        super.init()
    }

    var active: Bool { return isRunning }

    func start() {
        guard !isRunning else { return }
        SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: false) { [weak self] content, error in
            guard let self = self, error == nil, let display = content?.displays.first else { return }
            let filter = SCContentFilter(display: display, excludingWindows: [])
            let cfg = SCStreamConfiguration()
            cfg.capturesAudio = true
            cfg.excludesCurrentProcessAudio = true
            cfg.sampleRate = 16000
            cfg.channelCount = 1
            cfg.width = 2
            cfg.height = 2
            cfg.minimumFrameInterval = CMTime(value: 1, timescale: 1)

            let scStream = SCStream(filter: filter, configuration: cfg, delegate: nil)
            do {
                try scStream.addStreamOutput(self, type: .audio, sampleHandlerQueue: self.audioQueue)
                scStream.startCapture { err in
                    if err == nil {
                        self.stream = scStream
                        self.isRunning = true
                    }
                }
            } catch {
                // System audio unavailable without Screen Recording permission
            }
        }
    }

    func stop() {
        guard isRunning else { return }
        isRunning = false
        stream?.stopCapture(completionHandler: nil)
        stream = nil
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of outputType: SCStreamOutputType) {
        guard outputType == .audio, CMSampleBufferDataIsReady(sampleBuffer) else { return }
        var blockBuffer: CMBlockBuffer?
        var audioBufferList = AudioBufferList()
        let status = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer,
            bufferListSizeNeededOut: nil,
            bufferListOut: &audioBufferList,
            bufferListSize: MemoryLayout<AudioBufferList>.size,
            blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil,
            flags: 0,
            blockBufferOut: &blockBuffer
        )
        guard status == noErr, let mData = audioBufferList.mBuffers.mData else { return }
        let byteCount = Int(audioBufferList.mBuffers.mDataByteSize)
        let floatCount = byteCount / MemoryLayout<Float>.size
        guard floatCount > 0 else { return }

        let floats = mData.bindMemory(to: Float.self, capacity: floatCount)
        var pcm16Data = Data(capacity: floatCount * 2)
        for i in 0..<floatCount {
            let clamped = max(-1.0, min(1.0, floats[i]))
            var int16Sample = Int16(clamped * 32767.0)
            withUnsafeBytes(of: &int16Sample) { pcm16Data.append(contentsOf: $0) }
        }
        self.onAudioChunk(pcm16Data.base64EncodedString())
    }
}
#endif

class SelfSignedTrustDelegate: NSObject, URLSessionDelegate, URLSessionWebSocketDelegate {
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        if challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
           let serverTrust = challenge.protectionSpace.serverTrust {
            completionHandler(.useCredential, URLCredential(trust: serverTrust))
            return
        }
        completionHandler(.performDefaultHandling, nil)
    }
}

// MARK: - Bonjour Hub Discovery (_cracker._tcp.)
class HubDiscoverer: NSObject, NetServiceBrowserDelegate, NetServiceDelegate {
    private let browserPrimary = NetServiceBrowser()
    private let browserLegacy = NetServiceBrowser()
    private var resolvingServices: [NetService] = []
    private let onFound: (String, Bool) -> Void
    private var isSearching = false

    init(onFound: @escaping (String, Bool) -> Void) {
        self.onFound = onFound
        super.init()
        self.browserPrimary.delegate = self
        self.browserLegacy.delegate = self
    }

    func start() {
        stop()
        isSearching = true
        browserPrimary.searchForServices(ofType: "_syslink._tcp.", inDomain: "local.")
        browserLegacy.searchForServices(ofType: "_cracker._tcp.", inDomain: "local.")
    }

    func stop() {
        if isSearching {
            browserPrimary.stop()
            browserLegacy.stop()
            isSearching = false
        }
        for svc in resolvingServices { svc.stop() }
        resolvingServices.removeAll()
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool) {
        service.delegate = self
        resolvingServices.append(service)
        service.resolve(withTimeout: 5.0)
    }

    func netServiceDidResolveAddress(_ sender: NetService) {
        defer { resolvingServices.removeAll { $0 === sender } }
        guard sender.port > 0, let addresses = sender.addresses else { return }

        var isSSL = false
        if let txtData = sender.txtRecordData() {
            let dict = NetService.dictionary(fromTXTRecord: txtData)
            if let protoData = dict["proto"],
               let proto = String(data: protoData, encoding: .utf8)?.lowercased(),
               proto == "https" {
                isSSL = true
            }
        }

        for addrData in addresses {
            if let ipv4 = extractIPv4(from: addrData) {
                let hostPort = "\(ipv4):\(sender.port)"
                stop()
                onFound(hostPort, isSSL)
                return
            }
        }
    }

    func netService(_ sender: NetService, didNotResolve errorDict: [String : NSNumber]) {
        resolvingServices.removeAll { $0 === sender }
    }

    private func extractIPv4(from data: Data) -> String? {
        return data.withUnsafeBytes { (ptr: UnsafeRawBufferPointer) -> String? in
            guard let base = ptr.baseAddress else { return nil }
            let sockaddrPtr = base.assumingMemoryBound(to: sockaddr.self)
            guard Int32(sockaddrPtr.pointee.sa_family) == AF_INET else { return nil }
            var sin = base.assumingMemoryBound(to: sockaddr_in.self).pointee
            var buffer = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
            if inet_ntop(AF_INET, &sin.sin_addr, &buffer, socklen_t(INET_ADDRSTRLEN)) != nil {
                return String(cString: buffer)
            }
            return nil
        }
    }
}

class OverlayAppDelegate: NSObject, NSApplicationDelegate {
    var window: OverlayWindow!
    var containerView: DraggableContainerView!
    var headerBar: DraggableHeaderView!
    var scrollView: NSScrollView!
    var textView: StealthTextView!
    var signalLabel: NSTextField!
    var codeButton: NSButton!
    var presenceLabel: NSTextField!
    var micButton: NSButton!
    var toggleButton: NSButton!
    var gripView: ResizeGripView!
    var webSocketTask: URLSessionWebSocketTask?

    var sessionCode: String = ""
    var explicitHost: Bool = false
    var serverHost: String = ""
    var clickThrough: Bool = false
    var autoGhost: Bool = false
    var headerless: Bool = false
    var quietMode: Bool = false
    var noCache: Bool = false
    var useSystemAudio: Bool = false
    var opacity: CGFloat = 0.88
    var autoStartMic: Bool = false
    var useSSL: Bool = true
    var hasToggledSSLRetry: Bool = false
    var hasConnectedSuccessfully: Bool = false
    var urlSessionDelegate = SelfSignedTrustDelegate()
    var micEngine: MicCaptureEngine?
    var sysAudioEngine: AnyObject?
    var pingTimer: Timer?
    var discoveryRetryTimer: Timer?
    var ghostHoverTimer: Timer?
    var wsFailCount: Int = 0
    var hubDiscoverer: HubDiscoverer?
    var registeredHotKeys: [EventHotKeyRef] = []

    var committedText: String = ""
    var activeDraftText: String = ""
    var committedIds: Set<String> = []
    var wingmanOnline: Bool = false
    var statusBannerText: String = "Searching for Wingman Hub on WiFi..."
    var autoGhostedByControl: Bool = false
    var ghostBeforeControl: Bool = false

    private var runtimeDirURL: URL {
        let dir = URL(fileURLWithPath: "/tmp/.sys-ui-\(getuid())", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return dir
    }

    private var configCacheURL: URL {
        return runtimeDirURL.appendingPathComponent("host.json")
    }

    private var activeSessionURL: URL {
        return runtimeDirURL.appendingPathComponent("session.json")
    }

    private func saveActiveSession(_ code: String, host: String, ssl: Bool) {
        guard !noCache, !code.isEmpty else { return }
        let payload: [String: Any] = [
            "session_code": code.uppercased(),
            "host": host,
            "ssl": ssl,
            "pid": Int(ProcessInfo.processInfo.processIdentifier),
            "updated_at": Date().timeIntervalSince1970,
        ]
        if let data = try? JSONSerialization.data(withJSONObject: payload) {
            try? data.write(to: activeSessionURL)
        }
    }

    private func clearActiveSession() {
        guard let data = try? Data(contentsOf: activeSessionURL),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let pid = dict["pid"] as? Int,
              pid == Int(ProcessInfo.processInfo.processIdentifier) else { return }
        try? FileManager.default.removeItem(at: activeSessionURL)
    }

    private func log(_ msg: String) {
        if !quietMode { print(msg) }
    }

    func updateContainerBackground() {
        let alpha = clickThrough ? max(0.38, opacity * 0.72) : opacity
        containerView.layer?.backgroundColor = NSColor(calibratedRed: 0.04, green: 0.07, blue: 0.13, alpha: alpha).cgColor
        containerView.layer?.borderColor = NSColor(white: 1.0, alpha: headerless ? 0.08 : 0.16).cgColor
    }

    func updateDisplayText() {
        let defaultPrompt: String
        if serverHost.isEmpty {
            defaultPrompt = statusBannerText
        } else if sessionCode.isEmpty {
            defaultPrompt = "Registering session with Wingman Hub (\(serverHost))..."
        } else if !wingmanOnline {
            defaultPrompt = "Overlay ready. Waiting for Wingman to connect...\nHotkeys: Ctrl+Opt+Space (Hide) • Ctrl+Opt+G (Ghost) • Ctrl+Opt+↑/↓ (Scroll) • Ctrl+Opt+H (Minimal)"
        } else {
            defaultPrompt = "Wingman connected! Live answers will stream here."
        }

        var fullText = ""
        if !committedText.isEmpty { fullText += committedText }
        if !activeDraftText.isEmpty {
            if !fullText.isEmpty && !fullText.hasSuffix("\n") { fullText += "\n\n" }
            fullText += "[LIVE] " + activeDraftText + " █"
        }
        if fullText.isEmpty { fullText = defaultPrompt }
        textView.string = fullText
        textView.scrollToEndOfDocument(nil)
    }

    func updateHeaderBadges() {
        codeButton.isHidden = true
        if wingmanOnline {
            presenceLabel.stringValue = "LIVE"
            presenceLabel.textColor = NSColor(calibratedRed: 0.2, green: 0.92, blue: 0.55, alpha: 1.0)
        } else if !sessionCode.isEmpty {
            presenceLabel.stringValue = "WAIT"
            presenceLabel.textColor = NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.22, alpha: 1.0)
        } else {
            presenceLabel.stringValue = "SCAN"
            presenceLabel.textColor = NSColor(calibratedRed: 0.60, green: 0.72, blue: 0.92, alpha: 1.0)
        }
    }

    func parseHostArgument(_ raw: String) -> (host: String, ssl: Bool?) {
        var cleaned = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        var detectedSSL: Bool? = nil
        if cleaned.lowercased().hasPrefix("https://") {
            detectedSSL = true
            cleaned = String(cleaned.dropFirst("https://".count))
        } else if cleaned.lowercased().hasPrefix("http://") {
            detectedSSL = false
            cleaned = String(cleaned.dropFirst("http://".count))
        } else if cleaned.lowercased().hasPrefix("wss://") {
            detectedSSL = true
            cleaned = String(cleaned.dropFirst("wss://".count))
        } else if cleaned.lowercased().hasPrefix("ws://") {
            detectedSSL = false
            cleaned = String(cleaned.dropFirst("ws://".count))
        }
        if let slashIdx = cleaned.firstIndex(of: "/") {
            cleaned = String(cleaned[..<slashIdx])
        }
        return (cleaned, detectedSSL)
    }

    func saveCachedHost(_ host: String, ssl: Bool) {
        guard !noCache else { return }
        let payload: [String: Any] = ["host": host, "ssl": ssl]
        if let data = try? JSONSerialization.data(withJSONObject: payload) {
            try? data.write(to: configCacheURL)
        }
    }

    func loadCachedHost() -> (host: String, ssl: Bool)? {
        guard !noCache else { return nil }
        guard let data = try? Data(contentsOf: configCacheURL),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let host = dict["host"] as? String, !host.isEmpty else {
            return nil
        }
        return (host, dict["ssl"] as? Bool ?? false)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let args = CommandLine.arguments
        for i in 0..<args.count {
            if (args[i] == "--session" || args[i] == "--runner-id") && i + 1 < args.count {
                sessionCode = args[i + 1].uppercased()
            } else if args[i] == "--no-ssl" {
                useSSL = false
            } else if args[i] == "--host" && i + 1 < args.count {
                let parsed = parseHostArgument(args[i + 1])
                serverHost = parsed.host
                explicitHost = true
                if let sslFlag = parsed.ssl { useSSL = sslFlag }
            } else if args[i] == "--opacity" && i + 1 < args.count {
                if let val = Double(args[i + 1]) { opacity = CGFloat(max(0.2, min(1.0, val))) }
            } else if args[i] == "--mic" {
                autoStartMic = true
            } else if args[i] == "--system-audio" {
                useSystemAudio = true
                autoStartMic = true
            } else if args[i] == "--auto-ghost" {
                autoGhost = true
            } else if args[i] == "--quiet" {
                quietMode = true
            } else if args[i] == "--no-cache" {
                noCache = true
            } else if args[i] == "--ssl" {
                useSSL = true
            }
        }

        NSApp.setActivationPolicy(.accessory)

        guard let screen = NSScreen.main else { return }
        let screenRect = screen.visibleFrame
        let width: CGFloat = min(840, screenRect.width * 0.72)
        let height: CGFloat = 260
        let x: CGFloat = (screenRect.width - width) / 2
        let y: CGFloat = screenRect.maxY - height - 15

        window = OverlayWindow(contentRect: NSRect(x: x, y: y, width: width, height: height))

        // Pure CoreAnimation translucent layer (zero NSVisualEffectView backdrop blur artifacts)
        containerView = DraggableContainerView(frame: NSRect(x: 0, y: 0, width: width, height: height))
        containerView.wantsLayer = true
        containerView.layer?.cornerRadius = 14
        containerView.layer?.borderWidth = 1.0
        containerView.layer?.masksToBounds = true
        containerView.autoresizingMask = [.width, .height]
        window.contentView = containerView

        setupUI(in: containerView)
        updateContainerBackground()
        window.orderFrontRegardless()

        micEngine = MicCaptureEngine { [weak self] base64Chunk in
            self?.sendAudioChunk(base64Chunk)
        }
        #if canImport(ScreenCaptureKit)
        if #available(macOS 13.0, *) {
            sysAudioEngine = SystemAudioCaptureEngine { [weak self] base64Chunk in
                self?.sendAudioChunk(base64Chunk)
            }
        }
        #endif

        if autoStartMic {
            toggleAudio()
        }

        setupCarbonHotkeys()
        updateHeaderBadges()
        updateDisplayText()

        pingTimer = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
            self?.sendPing()
        }

        log("==================================================")
        log(" [CRACKER] macOS Hardened Stealth Runner")
        log(" SharingType: .none | Pure CALayer | Zero Tooltips")
        log(" Hotkeys (Carbon, no Accessibility needed):")
        log("   Ctrl+Opt+Space : Hide/Show   | Ctrl+Opt+G : Ghost")
        log("   Ctrl+Opt+Up/Dn : Scroll      | Ctrl+Opt+H : Minimal")
        log("   Ctrl+Opt+M     : Audio On/Off| Ctrl+Opt+C : Clear")
        log("   Ctrl+Opt+1..5  : Quick Signals")
        log("==================================================")

        if sessionCode.isEmpty {
            let rawHost = ProcessInfo.processInfo.hostName.components(separatedBy: ".").first ?? "MAC"
            let cleanHost = rawHost.uppercased().replacingOccurrences(of: "[^A-Z0-9]+", with: "-", options: .regularExpression).trimmingCharacters(in: CharacterSet(charactersIn: "-"))
            let prefix = cleanHost.isEmpty ? "MAC" : String(cleanHost.prefix(16))
            sessionCode = "MACOS-\(prefix)-\(getuid())"
        }

        if explicitHost && !serverHost.isEmpty {
            startSessionWithHost(serverHost, ssl: useSSL)
        } else {
            beginDiscoveryFlow()
        }
    }

    func beginDiscoveryFlow() {
        hubDiscoverer = HubDiscoverer { [weak self] foundHost, isSSL in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.discoveryRetryTimer?.invalidate()
                self.discoveryRetryTimer = nil
                self.saveCachedHost(foundHost, ssl: isSSL)
                self.startSessionWithHost(foundHost, ssl: isSSL)
            }
        }
        hubDiscoverer?.start()

        discoveryRetryTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] timer in
            guard let self = self else { return }
            if !self.serverHost.isEmpty {
                timer.invalidate()
                return
            }
            if let cached = self.loadCachedHost() {
                self.hubDiscoverer?.stop()
                timer.invalidate()
                self.startSessionWithHost(cached.host, ssl: cached.ssl)
            } else {
                self.statusBannerText = "Searching for Wingman Hub on WiFi...\nStart Wingman Hub (./wingman.sh) or launch with ./runner.sh start --host <wingman-ip>:8420"
                self.updateDisplayText()
            }
        }
    }

    func startSessionWithHost(_ host: String, ssl: Bool) {
        self.serverHost = host
        self.useSSL = ssl
        self.wsFailCount = 0
        self.updateDisplayText()
        self.registerSessionWithHub(retriedTLS: false)
    }

    func registerSessionWithHub(retriedTLS: Bool) {
        let scheme = useSSL ? "https" : "http"
        guard let url = URL(string: "\(scheme)://\(serverHost)/api/sessions/register") else { return }

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.timeoutInterval = 5.0
        let shortHost = ProcessInfo.processInfo.hostName.components(separatedBy: ".").first ?? "macOS"
        let body: [String: Any] = [
            "runner_id": sessionCode,
            "runner_os": "macos",
            "runner_name": "\(shortHost) (macOS)",
            "protocol": scheme
        ]
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)

        let session = URLSession(configuration: .default, delegate: urlSessionDelegate, delegateQueue: OperationQueue.main)
        session.dataTask(with: request) { [weak self] data, response, error in
            guard let self = self else { return }
            if error != nil {
                if !retriedTLS {
                    self.useSSL.toggle()
                    self.registerSessionWithHub(retriedTLS: true)
                    return
                }
                if !self.explicitHost {
                    self.serverHost = ""
                    try? FileManager.default.removeItem(at: self.configCacheURL)
                    self.statusBannerText = "Unable to reach Wingman Hub. Searching WiFi again..."
                    self.updateHeaderBadges()
                    self.updateDisplayText()
                    self.beginDiscoveryFlow()
                } else {
                    self.statusBannerText = "Cannot reach Wingman Hub at \(self.serverHost).\nRetrying in 3s..."
                    self.updateDisplayText()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 3.0) {
                        self.registerSessionWithHub(retriedTLS: false)
                    }
                }
                return
            }

            guard let httpResp = response as? HTTPURLResponse,
                  (200...299).contains(httpResp.statusCode),
                  let data = data,
                  let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let code = dict["session_code"] as? String else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 3.0) {
                    self.registerSessionWithHub(retriedTLS: false)
                }
                return
            }

            self.sessionCode = code.uppercased()
            self.saveCachedHost(self.serverHost, ssl: self.useSSL)
            self.saveActiveSession(self.sessionCode, host: self.serverHost, ssl: self.useSSL)

            self.log("==================================================")
            self.log(" ✅ SESSION REGISTERED | CODE: \(self.sessionCode)")
            self.log("    Hub: \(scheme)://\(self.serverHost)")
            self.log("==================================================")

            self.updateHeaderBadges()
            self.updateDisplayText()
            self.connectWebSocket()
        }.resume()
    }

    func setupUI(in container: NSView) {
        let headerHeight: CGFloat = 28
        let topBarY = container.frame.height - headerHeight - 2

        headerBar = DraggableHeaderView(frame: NSRect(x: 0, y: topBarY, width: container.frame.width, height: headerHeight))
        headerBar.autoresizingMask = [.width, .minYMargin]
        container.addSubview(headerBar)

        codeButton = NSButton(title: "CODE: ----", target: self, action: #selector(copySessionCode))
        codeButton.frame = NSRect(x: 10, y: 4, width: 84, height: 20)
        codeButton.bezelStyle = .roundRect
        codeButton.font = NSFont.monospacedSystemFont(ofSize: 10.0, weight: .bold)
        codeButton.contentTintColor = NSColor(calibratedRed: 0.2, green: 0.92, blue: 0.55, alpha: 1.0)
        headerBar.addSubview(codeButton)

        presenceLabel = NSTextField(labelWithString: "SCAN")
        presenceLabel.frame = NSRect(x: 98, y: 4, width: 40, height: 18)
        presenceLabel.font = NSFont.monospacedSystemFont(ofSize: 9.5, weight: .bold)
        presenceLabel.textColor = NSColor(calibratedRed: 0.60, green: 0.72, blue: 0.92, alpha: 1.0)
        presenceLabel.isBezeled = false
        presenceLabel.isEditable = false
        presenceLabel.backgroundColor = .clear
        headerBar.addSubview(presenceLabel)

        micButton = NSButton(title: "AUD OFF", target: self, action: #selector(toggleAudio))
        micButton.frame = NSRect(x: 140, y: 4, width: 74, height: 20)
        micButton.bezelStyle = .roundRect
        micButton.font = NSFont.systemFont(ofSize: 9.0, weight: .semibold)
        if #available(macOS 11.0, *) {
            if let img = NSImage(systemSymbolName: "mic.slash", accessibilityDescription: nil) {
                let config = NSImage.SymbolConfiguration(pointSize: 9.0, weight: .semibold)
                micButton.image = img.withSymbolConfiguration(config)
                micButton.imagePosition = .imageLeading
            }
        }
        headerBar.addSubview(micButton)

        let sig1 = createSignalButton(title: "NO TEXT", symbolName: "exclamationmark.triangle", tag: 1, x: 218, width: 72)
        let sig2 = createSignalButton(title: "SLOWER", symbolName: "clock", tag: 2, x: 294, width: 68)
        let sig3 = createSignalButton(title: "REPEAT", symbolName: "arrow.clockwise", tag: 3, x: 366, width: 68)
        let sig4 = createSignalButton(title: "CODE", symbolName: "chevron.left.forwardslash.chevron.right", tag: 4, x: 438, width: 62)
        let sig5 = createSignalButton(title: "GOT IT", symbolName: "checkmark", tag: 5, x: 504, width: 66)
        headerBar.addSubview(sig1)
        headerBar.addSubview(sig2)
        headerBar.addSubview(sig3)
        headerBar.addSubview(sig4)
        headerBar.addSubview(sig5)

        toggleButton = NSButton(title: "Ghost", target: self, action: #selector(toggleClickThrough))
        toggleButton.frame = NSRect(x: headerBar.frame.width - 86, y: 4, width: 54, height: 20)
        toggleButton.bezelStyle = .roundRect
        toggleButton.font = NSFont.systemFont(ofSize: 9.0, weight: .bold)
        toggleButton.autoresizingMask = [.minXMargin]
        headerBar.addSubview(toggleButton)

        let closeButton = NSButton(title: "", target: self, action: #selector(quitApp))
        closeButton.frame = NSRect(x: headerBar.frame.width - 28, y: 4, width: 22, height: 20)
        closeButton.bezelStyle = .roundRect
        closeButton.autoresizingMask = [.minXMargin]
        if #available(macOS 11.0, *) {
            let config = NSImage.SymbolConfiguration(pointSize: 10.0, weight: .bold)
            closeButton.image = NSImage(systemSymbolName: "xmark", accessibilityDescription: nil)?.withSymbolConfiguration(config)
            closeButton.imagePosition = .imageOnly
        } else {
            closeButton.title = "X"
            closeButton.font = NSFont.systemFont(ofSize: 10, weight: .bold)
        }
        headerBar.addSubview(closeButton)

        let pillWidth: CGFloat = min(360, container.frame.width - 40)
        let pillX: CGFloat = (container.frame.width - pillWidth) / 2
        signalLabel = NSTextField(labelWithString: "")
        signalLabel.frame = NSRect(x: pillX, y: topBarY - 26, width: pillWidth, height: 22)
        signalLabel.font = NSFont.systemFont(ofSize: 11, weight: .bold)
        signalLabel.alignment = .center
        signalLabel.textColor = .white
        signalLabel.wantsLayer = true
        signalLabel.layer?.cornerRadius = 11
        signalLabel.layer?.borderWidth = 1.0
        signalLabel.layer?.borderColor = NSColor.clear.cgColor
        signalLabel.backgroundColor = .clear
        signalLabel.isBezeled = false
        signalLabel.isEditable = false
        signalLabel.isHidden = true
        signalLabel.autoresizingMask = [.minYMargin, .minXMargin, .maxXMargin]
        container.addSubview(signalLabel)

        let scrollRect = NSRect(x: 12, y: 10, width: container.frame.width - 24, height: container.frame.height - 44)
        scrollView = NSScrollView(frame: scrollRect)
        scrollView.drawsBackground = false
        // Hide scrollbar chrome to prevent cursor/hover artifacts; scroll via Ctrl+Opt+Up/Down or trackpad
        scrollView.hasVerticalScroller = false
        scrollView.autoresizingMask = [.width, .height]

        textView = StealthTextView(frame: scrollView.contentView.bounds)
        textView.isEditable = false
        textView.isSelectable = false
        textView.drawsBackground = false
        textView.textColor = NSColor(calibratedRed: 0.98, green: 0.98, blue: 0.98, alpha: 1.0)
        textView.font = NSFont.systemFont(ofSize: 15.5, weight: .medium)
        textView.string = ""
        textView.autoresizingMask = [.width]

        scrollView.documentView = textView
        container.addSubview(scrollView)

        gripView = ResizeGripView(frame: NSRect(x: container.frame.width - 16, y: 0, width: 16, height: 16))
        gripView.autoresizingMask = [.minXMargin, .maxYMargin]
        container.addSubview(gripView)
    }

    @objc func copySessionCode() {
        guard !sessionCode.isEmpty else { return }
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(sessionCode, forType: .string)
        codeButton.title = "COPIED!"
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
            self?.updateHeaderBadges()
        }
    }

    func createSignalButton(title: String, symbolName: String? = nil, tag: Int, x: CGFloat, width: CGFloat) -> NSButton {
        let btn = NSButton(title: title, target: self, action: #selector(handleSignalButtonClick(_:)))
        btn.tag = tag
        btn.frame = NSRect(x: x, y: 4, width: width, height: 20)
        btn.bezelStyle = .roundRect
        btn.font = NSFont.systemFont(ofSize: 9.0, weight: .bold)
        if let sym = symbolName, #available(macOS 11.0, *) {
            if let img = NSImage(systemSymbolName: sym, accessibilityDescription: nil) {
                let config = NSImage.SymbolConfiguration(pointSize: 9.0, weight: .semibold)
                btn.image = img.withSymbolConfiguration(config)
                btn.imagePosition = .imageLeading
            }
        }
        return btn
    }

    @objc func handleSignalButtonClick(_ sender: NSButton) {
        triggerSignalByIndex(sender.tag)
    }

    func triggerSignalByIndex(_ idx: Int) {
        switch idx {
        case 1:
            sendRunnerSignal(type: "CANNOT_SEE_TRANSCRIPTION", message: "Runner cannot see transcription! Please check microphone or reload.")
        case 2:
            sendRunnerSignal(type: "SPEAK_SLOWER", message: "Interviewer or candidate: Please speak slower and more clearly.")
        case 3:
            sendRunnerSignal(type: "REPEAT_LAST", message: "Could not catch that question, please repeat the last sentence.")
        case 4:
            sendRunnerSignal(type: "NEED_CODE_ONLY", message: "Interviewer wants direct code implementation now. Skip verbal theory.")
        case 5:
            sendRunnerSignal(type: "UNDERSTOOD", message: "Understood, candidate is speaking now.")
        default:
            break
        }
    }

    func sendRunnerSignal(type: String, message: String) {
        let payload: [String: Any] = [
            "type": "runner_signal",
            "signal_type": type,
            "message": message,
            "sender_role": "overlay",
            "sender_name": "Runner (macOS Overlay)",
            "timestamp": Date().timeIntervalSince1970
        ]
        if let data = try? JSONSerialization.data(withJSONObject: payload),
           let jsonStr = String(data: data, encoding: .utf8) {
            webSocketTask?.send(.string(jsonStr)) { _ in }
        }
        flashStatusFeedback("SENT")
    }

    func flashStatusFeedback(_ text: String) {
        presenceLabel.stringValue = text
        presenceLabel.textColor = NSColor(calibratedRed: 0.4, green: 0.9, blue: 1.0, alpha: 1.0)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) { [weak self] in
            self?.updateHeaderBadges()
        }
    }

    private var isAnyAudioActive: Bool {
        if micEngine?.active == true { return true }
        #if canImport(ScreenCaptureKit)
        if #available(macOS 13.0, *), let sys = sysAudioEngine as? SystemAudioCaptureEngine, sys.active {
            return true
        }
        #endif
        return false
    }

    @objc func toggleAudio() {
        if isAnyAudioActive {
            micEngine?.stop()
            #if canImport(ScreenCaptureKit)
            if #available(macOS 13.0, *), let sys = sysAudioEngine as? SystemAudioCaptureEngine {
                sys.stop()
            }
            #endif
            micButton.title = "AUD OFF"
            micButton.contentTintColor = nil
            if #available(macOS 11.0, *) {
                let config = NSImage.SymbolConfiguration(pointSize: 9.0, weight: .semibold)
                micButton.image = NSImage(systemSymbolName: "mic.slash", accessibilityDescription: nil)?.withSymbolConfiguration(config)
            }
        } else {
            micEngine?.start()
            #if canImport(ScreenCaptureKit)
            if useSystemAudio, #available(macOS 13.0, *), let sys = sysAudioEngine as? SystemAudioCaptureEngine {
                sys.start()
            }
            #endif
            micButton.title = useSystemAudio ? "SYS+MIC" : "MIC ON"
            micButton.contentTintColor = NSColor(calibratedRed: 0.2, green: 0.9, blue: 0.5, alpha: 1.0)
            if #available(macOS 11.0, *) {
                let config = NSImage.SymbolConfiguration(pointSize: 9.0, weight: .semibold)
                micButton.image = NSImage(systemSymbolName: "mic.fill", accessibilityDescription: nil)?.withSymbolConfiguration(config)
            }
        }
    }

    private func updateGhostMouseRegion() {
        guard clickThrough, let win = window, win.isVisible else {
            window?.ignoresMouseEvents = false
            return
        }
        if headerless {
            window.ignoresMouseEvents = true
            return
        }
        // Keep the top 38px header bar mouse-accessible for dragging & buttons; body below is click-through
        let frame = win.frame
        let topStrip = NSRect(x: frame.minX, y: frame.maxY - 38, width: frame.width, height: 38)
        let mouse = NSEvent.mouseLocation
        let inHeader = topStrip.contains(mouse)
        let isDraggingHeader = (!win.ignoresMouseEvents && NSEvent.pressedMouseButtons != 0)
        win.ignoresMouseEvents = !(inHeader || isDraggingHeader)
    }

    @objc func toggleClickThrough() {
        clickThrough.toggle()
        if clickThrough {
            toggleButton.title = "Ghost ON"
            toggleButton.contentTintColor = NSColor(calibratedRed: 0.95, green: 0.70, blue: 0.20, alpha: 1.0)
            ghostHoverTimer?.invalidate()
            ghostHoverTimer = Timer.scheduledTimer(withTimeInterval: 0.03, repeats: true) { [weak self] _ in
                self?.updateGhostMouseRegion()
            }
            updateGhostMouseRegion()
        } else {
            ghostHoverTimer?.invalidate()
            ghostHoverTimer = nil
            window.ignoresMouseEvents = false
            toggleButton.title = "Ghost"
            toggleButton.contentTintColor = nil
        }
        updateContainerBackground()
    }

    func toggleHeaderlessMode() {
        headerless.toggle()
        headerBar.isHidden = headerless
        gripView.isHidden = headerless
        let h = containerView.frame.height
        let w = containerView.frame.width
        scrollView.frame = headerless
            ? NSRect(x: 12, y: 8, width: w - 24, height: h - 16)
            : NSRect(x: 12, y: 10, width: w - 24, height: h - 44)
        updateContainerBackground()
    }

    func scrollTextBy(deltaY: CGFloat) {
        let clipView = scrollView.contentView
        var origin = clipView.bounds.origin
        let maxY = max(0, textView.frame.height - clipView.bounds.height)
        origin.y = max(0, min(maxY, origin.y + deltaY))
        clipView.scroll(to: origin)
        scrollView.reflectScrolledClipView(clipView)
    }

    func clearVisibleText() {
        committedText = ""
        activeDraftText = ""
        updateDisplayText()
    }

    @objc func quitApp() {
        clearActiveSession()
        micEngine?.stop()
        #if canImport(ScreenCaptureKit)
        if #available(macOS 13.0, *), let sys = sysAudioEngine as? SystemAudioCaptureEngine {
            sys.stop()
        }
        #endif
        for hk in registeredHotKeys { UnregisterEventHotKey(hk) }
        registeredHotKeys.removeAll()
        pingTimer?.invalidate()
        discoveryRetryTimer?.invalidate()
        hubDiscoverer?.stop()
        webSocketTask?.cancel(with: .normalClosure, reason: nil)
        NSApp.terminate(nil)
    }

    // MARK: - Carbon Global Hotkeys (Zero Accessibility permission needed, consumes keys)
    func setupCarbonHotkeys() {
        gHotkeyDelegate = self
        var eventType = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), carbonHotkeyCallback, 1, &eventType, nil, nil)

        let modifiers: UInt32 = UInt32(controlKey | optionKey)
        let bindings: [(UInt32, UInt32)] = [
            (1, 49),  // Ctrl+Opt+Space -> Hide/Show
            (2, 5),   // Ctrl+Opt+G     -> Ghost Click-Through
            (3, 126), // Ctrl+Opt+Up    -> Scroll Up
            (4, 125), // Ctrl+Opt+Down  -> Scroll Down
            (5, 46),  // Ctrl+Opt+M     -> Toggle Audio
            (6, 4),   // Ctrl+Opt+H     -> Toggle Headerless Minimal
            (7, 8),   // Ctrl+Opt+C     -> Clear Text
            (11, 18), // Ctrl+Opt+1     -> Signal 1 (NO TEXT)
            (12, 19), // Ctrl+Opt+2     -> Signal 2 (SLOWER)
            (13, 20), // Ctrl+Opt+3     -> Signal 3 (REPEAT)
            (14, 21), // Ctrl+Opt+4     -> Signal 4 (CODE)
            (15, 23), // Ctrl+Opt+5     -> Signal 5 (GOT IT)
        ]

        let sig: OSType = 0x53554948 // 'SUIH'
        for (id, keyCode) in bindings {
            var hkRef: EventHotKeyRef?
            let hkID = EventHotKeyID(signature: sig, id: id)
            if RegisterEventHotKey(keyCode, modifiers, hkID, GetApplicationEventTarget(), 0, &hkRef) == noErr,
               let ref = hkRef {
                registeredHotKeys.append(ref)
            }
        }
    }

    func handleGlobalHotkey(id: UInt32) {
        switch id {
        case 1: toggleVisibility()
        case 2: toggleClickThrough()
        case 3: scrollTextBy(deltaY: -120)
        case 4: scrollTextBy(deltaY: 120)
        case 5: toggleAudio()
        case 6: toggleHeaderlessMode()
        case 7: clearVisibleText()
        case 11...15: triggerSignalByIndex(Int(id - 10))
        default: break
        }
    }

    @objc func toggleVisibility() {
        if window.isVisible {
            window.orderOut(nil)
        } else {
            window.orderFrontRegardless()
        }
    }

    func connectWebSocket() {
        guard !serverHost.isEmpty, !sessionCode.isEmpty else { return }
        let scheme = useSSL ? "wss" : "ws"
        let shortHost = ProcessInfo.processInfo.hostName.components(separatedBy: ".").first ?? "macOS"
        let hostName = "\(shortHost) (macOS)"
        let encodedName = hostName.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "macOS"
        guard let url = URL(string: "\(scheme)://\(serverHost)/ws/\(sessionCode)/overlay?name=\(encodedName)&os=macos") else { return }
        let session = URLSession(configuration: .default, delegate: urlSessionDelegate, delegateQueue: OperationQueue.main)
        webSocketTask = session.webSocketTask(with: url)
        webSocketTask?.resume()
        receiveMessage()
    }

    func sendPing() {
        guard let task = webSocketTask, task.state == .running else { return }
        let pingMsg = "{\"type\": \"ping\", \"time\": \(Date().timeIntervalSince1970)}"
        task.send(.string(pingMsg)) { _ in }
    }

    func sendAudioChunk(_ base64Data: String) {
        guard let task = webSocketTask, task.state == .running else { return }
        let jsonDict: [String: Any] = ["type": "audio_chunk", "data": base64Data]
        if let jsonData = try? JSONSerialization.data(withJSONObject: jsonDict),
           let jsonStr = String(data: jsonData, encoding: .utf8) {
            task.send(.string(jsonStr)) { _ in }
        }
    }

    func receiveMessage() {
        webSocketTask?.receive { [weak self] result in
            guard let self = self else { return }
            switch result {
            case .success(let message):
                self.hasConnectedSuccessfully = true
                self.hasToggledSSLRetry = false
                self.wsFailCount = 0
                switch message {
                case .string(let text):
                    self.handleIncomingJSON(text)
                case .data(let data):
                    if let text = String(data: data, encoding: .utf8) {
                        self.handleIncomingJSON(text)
                    }
                @unknown default:
                    break
                }
                self.receiveMessage()
            case .failure:
                self.wsFailCount += 1
                if !self.hasConnectedSuccessfully && !self.hasToggledSSLRetry {
                    self.hasToggledSSLRetry = true
                    self.useSSL.toggle()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
                        self.connectWebSocket()
                    }
                    return
                }
                if !self.explicitHost && self.wsFailCount >= 2 {
                    self.wsFailCount = 0
                    self.serverHost = ""
                    try? FileManager.default.removeItem(at: self.configCacheURL)
                    self.statusBannerText = "Searching for Wingman Hub on WiFi..."
                    self.updateDisplayText()
                    self.beginDiscoveryFlow()
                    return
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) {
                    self.connectWebSocket()
                }
            }
        }
    }

    private func appendCommittedAnswer(_ item: [String: Any]) {
        let answerText = (item["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let msgId = item["id"] as? String ?? ""
        let ansType = item["answer_type"] as? String ?? "text"

        guard !answerText.isEmpty else { return }
        if !msgId.isEmpty && committedIds.contains(msgId) { return }
        if !msgId.isEmpty { committedIds.insert(msgId) }

        let prefix = (ansType == "code" ? "[CODE]:\n" : (ansType == "approach" ? "[APPROACH]:\n" : ""))
        if !committedText.isEmpty && !committedText.hasSuffix("\n") { committedText += "\n\n" }
        committedText += prefix + answerText + "\n\n"
    }

    private func updateWingmanPresence(from roster: [[String: Any]]?) {
        guard let roster = roster else { return }
        let wasOnline = wingmanOnline
        wingmanOnline = roster.contains { ($0["role"] as? String ?? "") == "wingman" }
        updateHeaderBadges()
        if !wasOnline && wingmanOnline && autoGhost && !clickThrough {
            toggleClickThrough()
        }
    }

    func handleIncomingJSON(_ jsonStr: String) {
        guard let data = jsonStr.data(using: .utf8),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }

        let type = dict["type"] as? String ?? ""

        DispatchQueue.main.async {
            if type == "welcome" {
                self.updateWingmanPresence(from: dict["roster"] as? [[String: Any]])
                if let history = dict["history"] as? [[String: Any]] {
                    for item in history { self.appendCommittedAnswer(item) }
                }
                self.updateDisplayText()
            } else if type == "roster_update" {
                self.updateWingmanPresence(from: dict["roster"] as? [[String: Any]])
                self.updateDisplayText()
            } else if type == "stream_draft" {
                let streamText = (dict["text"] as? String ?? "")
                let isFinal = dict["is_final"] as? Bool ?? false
                self.activeDraftText = (isFinal || streamText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) ? "" : streamText
                self.updateDisplayText()
            } else if type == "new_answer" {
                self.activeDraftText = ""
                self.appendCommittedAnswer(dict)
                self.updateDisplayText()
            } else if type == "signal_alert" {
                let signalType = dict["signal_type"] as? String ?? "ALERT"
                let message = dict["message"] as? String ?? ""
                let cleanType = signalType.replacingOccurrences(of: "_", with: " ")
                let displayTxt = message.isEmpty ? "[ALERT] \(cleanType)" : "[ALERT] \(cleanType): \(message)"

                self.signalLabel.isHidden = false
                self.signalLabel.stringValue = displayTxt

                if signalType == "DONT_ANSWER" || signalType == "DANGER_WRONG_TRACK" {
                    self.signalLabel.layer?.backgroundColor = NSColor(calibratedRed: 0.86, green: 0.15, blue: 0.15, alpha: 0.95).cgColor
                    self.signalLabel.layer?.borderColor = NSColor(calibratedRed: 0.95, green: 0.35, blue: 0.35, alpha: 1.0).cgColor
                } else if signalType == "ASK_CLARIFICATION" || signalType.contains("CLARIF") {
                    self.signalLabel.layer?.backgroundColor = NSColor(calibratedRed: 0.85, green: 0.50, blue: 0.05, alpha: 0.95).cgColor
                    self.signalLabel.layer?.borderColor = NSColor(calibratedRed: 0.98, green: 0.70, blue: 0.20, alpha: 1.0).cgColor
                } else {
                    self.signalLabel.layer?.backgroundColor = NSColor(calibratedRed: 0.15, green: 0.40, blue: 0.88, alpha: 0.95).cgColor
                    self.signalLabel.layer?.borderColor = NSColor(calibratedRed: 0.35, green: 0.60, blue: 0.98, alpha: 1.0).cgColor
                }

                DispatchQueue.main.asyncAfter(deadline: .now() + 8.0) {
                    self.signalLabel.isHidden = true
                }
            } else if type == "remote_control_state" {
                let active = dict["active"] as? Bool ?? false
                if active {
                    if !self.autoGhostedByControl {
                        self.ghostBeforeControl = self.clickThrough
                        self.autoGhostedByControl = true
                    }
                    if !self.clickThrough {
                        self.toggleClickThrough()
                    }
                } else if self.autoGhostedByControl {
                    self.autoGhostedByControl = false
                    if self.clickThrough != self.ghostBeforeControl {
                        self.toggleClickThrough()
                    }
                }
            }
        }
    }
}

let app = NSApplication.shared
let delegate = OverlayAppDelegate()
app.delegate = delegate
app.run()
