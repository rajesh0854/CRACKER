import Cocoa
import Foundation
import CoreGraphics
import CoreMedia
import CoreVideo
import VideoToolbox
import Carbon
import ImageIO
import UniformTypeIdentifiers
#if canImport(ScreenCaptureKit)
import ScreenCaptureKit
#endif

// ==============================================================================
// CRACKER Standalone Stealth Screen Agent (macOS) — DisplayServicesHelper
// - Zero-window, zero-Dock, zero-MenuBar background agent (.prohibited policy)
// - Auto-attaches to active Stealth Overlay (~/.cracker-runner-session.json)
//   OR auto-discovers Wingman Hub via Bonjour (_cracker._tcp.) & registers standalone
// - Armed Standby by default (zero ScreenCaptureKit stream / zero macOS indicator
//   until Wingman clicks Accept)
// - Dual-Engine capture:
//     1) Hardware H.264 Annex-B via ScreenCaptureKit + VideoToolbox (0 B-frames)
//     2) Universal JPEG fallback via CoreGraphics / CGImageDestination
// - Explicitly excludes SystemUIHelper overlay windows from capture
// - CoreGraphics CGEvent remote mouse/scroll/keyboard injector with Retina logical
//   coordinate mapping, stuck-key watchdog, local mouse priority, NSPasteboard sync,
//   and Ghost-Type keystroke injection
// - Carbon Global Hotkeys:
//     Ctrl+Opt+Shift+S : Pause/Resume Share
//     Ctrl+Opt+Shift+K : Panic Revoke Control
//     Ctrl+Opt+Shift+Q : Quit Agent
// ==============================================================================

let SCREEN_MAGIC: UInt8 = 0x53 // 'S'
let CODEC_H264: UInt8 = 1
let CODEC_JPEG: UInt8 = 2
let CODEC_TILE_BATCH: UInt8 = 4
let FLAG_KEYFRAME: UInt8 = 0x01
let FLAG_CURSOR_INCLUDED: UInt8 = 0x02
let TILE_SIZE: Int = 128

struct ROIRect {
    let nx: Double
    let ny: Double
    let nw: Double
    let nh: Double
}

struct DisplayDescriptor {
    let id: Int
    let displayID: CGDirectDisplayID
    let name: String
    let pixelWidth: Int
    let pixelHeight: Int
    let logicalWidth: Int
    let logicalHeight: Int
    let scale: Double
    let originX: Double
    let originY: Double
    let isPrimary: Bool

    func toDict() -> [String: Any] {
        return [
            "id": id,
            "name": name,
            "width": pixelWidth,
            "height": pixelHeight,
            "logical_width": logicalWidth,
            "logical_height": logicalHeight,
            "scale": scale,
            "origin_x": Int(originX),
            "origin_y": Int(originY),
            "primary": isPrimary,
        ]
    }
}

struct StreamPreset {
    let maxWidth: Int
    let fallbackMaxWidth: Int
    let fps: Int
    let bitrateBps: Int
    let jpegQuality: CGFloat
    let grayscale: Bool

    static func forName(_ name: String) -> StreamPreset {
        switch name.lowercased() {
        case "bw", "low_bw":
            return StreamPreset(maxWidth: 1366, fallbackMaxWidth: 1366, fps: 25, bitrateBps: 950_000, jpegQuality: 0.62, grayscale: true)
        case "crisp":
            return StreamPreset(maxWidth: 1920, fallbackMaxWidth: 1440, fps: 20, bitrateBps: 3_000_000, jpegQuality: 0.78, grayscale: false)
        default: // "smooth"
            return StreamPreset(maxWidth: 1280, fallbackMaxWidth: 1280, fps: 25, bitrateBps: 2_000_000, jpegQuality: 0.66, grayscale: false)
        }
    }
}

func packScreenFrame(
    codec: UInt8,
    flags: UInt8,
    displayIdx: UInt8,
    width: UInt16,
    height: UInt16,
    seq: UInt32,
    tsMs: UInt32,
    payload: Data
) -> Data {
    var data = Data(capacity: 16 + payload.count)
    data.append(SCREEN_MAGIC)
    data.append(codec)
    data.append(flags)
    data.append(displayIdx)
    var w = width.littleEndian
    var h = height.littleEndian
    var s = seq.littleEndian
    var t = tsMs.littleEndian
    withUnsafeBytes(of: &w) { data.append(contentsOf: $0) }
    withUnsafeBytes(of: &h) { data.append(contentsOf: $0) }
    withUnsafeBytes(of: &s) { data.append(contentsOf: $0) }
    withUnsafeBytes(of: &t) { data.append(contentsOf: $0) }
    data.append(payload)
    return data
}

func enumerateMacDisplays() -> [DisplayDescriptor] {
    var displayCount: UInt32 = 0
    var activeIDs = [CGDirectDisplayID](repeating: 0, count: 16)
    CGGetActiveDisplayList(16, &activeIDs, &displayCount)
    let mainID = CGMainDisplayID()
    var result: [DisplayDescriptor] = []

    for i in 0..<Int(displayCount) {
        let did = activeIDs[i]
        let bounds = CGDisplayBounds(did)
        let mode = CGDisplayCopyDisplayMode(did)
        let pixW = mode?.pixelWidth ?? Int(bounds.width)
        let pixH = mode?.pixelHeight ?? Int(bounds.height)
        let scale = bounds.width > 0 ? Double(pixW) / Double(bounds.width) : 1.0
        result.append(DisplayDescriptor(
            id: i,
            displayID: did,
            name: did == mainID ? "Built-in / Primary" : "Display \(i + 1)",
            pixelWidth: pixW,
            pixelHeight: pixH,
            logicalWidth: Int(bounds.width),
            logicalHeight: Int(bounds.height),
            scale: scale,
            originX: Double(bounds.origin.x),
            originY: Double(bounds.origin.y),
            isPrimary: did == mainID
        ))
    }

    if result.isEmpty {
        let b = CGDisplayBounds(mainID)
        result.append(DisplayDescriptor(
            id: 0,
            displayID: mainID,
            name: "Primary",
            pixelWidth: Int(b.width),
            pixelHeight: Int(b.height),
            logicalWidth: Int(b.width),
            logicalHeight: Int(b.height),
            scale: 1.0,
            originX: 0,
            originY: 0,
            isPrimary: true
        ))
    }
    return result
}

// MARK: - Complete DOM KeyboardEvent.code -> macOS CGKeyCode Map
let DOM_CODE_TO_MAC_KEYCODE: [String: CGKeyCode] = [
    "KeyA": 0x00, "KeyS": 0x01, "KeyD": 0x02, "KeyF": 0x03, "KeyH": 0x04,
    "KeyG": 0x05, "KeyZ": 0x06, "KeyX": 0x07, "KeyC": 0x08, "KeyV": 0x09,
    "KeyB": 0x0B, "KeyQ": 0x0C, "KeyW": 0x0D, "KeyE": 0x0E, "KeyR": 0x0F,
    "KeyY": 0x10, "KeyT": 0x11, "Digit1": 0x12, "Digit2": 0x13, "Digit3": 0x14,
    "Digit4": 0x15, "Digit6": 0x16, "Digit5": 0x17, "Equal": 0x18, "Digit9": 0x19,
    "Digit7": 0x1A, "Minus": 0x1B, "Digit8": 0x1C, "Digit0": 0x1D, "BracketRight": 0x1E,
    "KeyO": 0x1F, "KeyU": 0x20, "BracketLeft": 0x21, "KeyI": 0x22, "KeyP": 0x23,
    "Enter": 0x24, "KeyL": 0x25, "KeyJ": 0x26, "Quote": 0x27, "KeyK": 0x28,
    "Semicolon": 0x29, "Backslash": 0x2A, "Comma": 0x2B, "Slash": 0x2C, "KeyN": 0x2D,
    "KeyM": 0x2E, "Period": 0x2F, "Tab": 0x30, "Space": 0x31, "Backquote": 0x32,
    "Backspace": 0x33, "Escape": 0x35,
    "MetaRight": 0x36, "MetaLeft": 0x37,
    "ShiftLeft": 0x38, "CapsLock": 0x39, "AltLeft": 0x3A, "ControlLeft": 0x3B,
    "ShiftRight": 0x3C, "AltRight": 0x3D, "ControlRight": 0x3E,
    "F1": 0x7A, "F2": 0x78, "F3": 0x63, "F4": 0x76, "F5": 0x60, "F6": 0x61,
    "F7": 0x62, "F8": 0x64, "F9": 0x65, "F10": 0x6D, "F11": 0x67, "F12": 0x6F,
    "Home": 0x73, "PageUp": 0x74, "Delete": 0x75, "End": 0x77, "PageDown": 0x79,
    "ArrowLeft": 0x7B, "ArrowRight": 0x7C, "ArrowDown": 0x7D, "ArrowUp": 0x7E,
    "NumpadEnter": 0x4C,
]

// MARK: - CoreGraphics Remote Input Injector (Retina-safe + Stuck-Key Watchdog + Ghost-Type)
class MacInputInjector {
    private let eventSource = CGEventSource(stateID: .hidSystemState)
    private let queue = DispatchQueue(label: "com.displayservices.input", qos: .userInteractive)
    private var pressedKeys: Set<CGKeyCode> = []
    private var pressedButtons: Set<String> = []
    private var activeFlags: CGEventFlags = []
    private var lastInjectedPoint: CGPoint? = nil
    private var lastInjectedTs: TimeInterval = 0
    private var yieldUntil: TimeInterval = 0
    private var yieldActive: Bool = false
    private var ghostTypeCancelled: Bool = false
    private var lastClickTs: TimeInterval = 0
    private var lastClickPt: CGPoint = .zero
    private var lastClickBtn: String = ""
    private var clickCount: Int64 = 1

    let localPriority: Bool
    let onLocalYield: (Bool) -> Void

    init(localPriority: Bool = true, onLocalYield: @escaping (Bool) -> Void) {
        self.localPriority = localPriority
        self.onLocalYield = onLocalYield
    }

    var accessibilityGranted: Bool {
        if AXIsProcessTrusted() { return true }
        if #available(macOS 10.15, *) {
            if CGPreflightPostEventAccess() { return true }
        }
        return false
    }

    func requestAccessibilityPrompt() {
        let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        _ = AXIsProcessTrustedWithOptions(opts)
        if #available(macOS 10.15, *) {
            _ = CGRequestPostEventAccess()
        }
    }

    private func mapLogicalPoint(nx: Double, ny: Double, display: DisplayDescriptor, roi: ROIRect? = nil) -> CGPoint {
        var cx = max(0.0, min(1.0, nx))
        var cy = max(0.0, min(1.0, ny))
        if let r = roi {
            cx = r.nx + cx * r.nw
            cy = r.ny + cy * r.nh
        }
        let x = display.originX + cx * Double(max(1, display.logicalWidth - 1))
        let y = display.originY + cy * Double(max(1, display.logicalHeight - 1))
        return CGPoint(x: x, y: y)
    }

    private func checkLocalPriority() -> Bool {
        guard localPriority else { return false }
        let now = Date().timeIntervalSince1970
        if now < yieldUntil { return true }
        if yieldActive {
            yieldActive = false
            onLocalYield(false)
        }
        let dt = now - lastInjectedTs
        if let last = lastInjectedPoint, dt > 0.18 && dt < 2.0,
           let cur = CGEvent(source: nil)?.location {
            let dx = abs(cur.x - last.x)
            let dy = abs(cur.y - last.y)
            if dx > 60 || dy > 60 {
                yieldUntil = now + 0.35
                yieldActive = true
                lastInjectedPoint = nil
                onLocalYield(true)
                return true
            }
        }
        return false
    }

    func handleInput(_ msg: [String: Any], display: DisplayDescriptor, roi: ROIRect? = nil) {
        queue.async { [weak self] in
            self?.handleInputSync(msg, display: display, roi: roi)
        }
    }

    private func handleInputSync(_ msg: [String: Any], display: DisplayDescriptor, roi: ROIRect?) {
        let kind = msg["kind"] as? String ?? ""

        if kind == "mouse_move" {
            if checkLocalPriority() { return }
            let nx = msg["nx"] as? Double ?? 0
            let ny = msg["ny"] as? Double ?? 0
            let pt = mapLogicalPoint(nx: nx, ny: ny, display: display, roi: roi)
            let evType: CGEventType
            let btn: CGMouseButton
            if pressedButtons.contains("left") {
                evType = .leftMouseDragged
                btn = .left
            } else if pressedButtons.contains("right") {
                evType = .rightMouseDragged
                btn = .right
            } else if pressedButtons.contains("middle") {
                evType = .otherMouseDragged
                btn = .center
            } else {
                evType = .mouseMoved
                btn = .left
            }
            if let ev = CGEvent(mouseEventSource: eventSource, mouseType: evType, mouseCursorPosition: pt, mouseButton: btn) {
                ev.flags = activeFlags
                ev.post(tap: .cghidEventTap)
                lastInjectedPoint = pt
                lastInjectedTs = Date().timeIntervalSince1970
            }
        } else if kind == "mouse_click" {
            let nx = msg["nx"] as? Double ?? 0
            let ny = msg["ny"] as? Double ?? 0
            let button = (msg["button"] as? String ?? "left").lowercased()
            let isDown = (msg["action"] as? String ?? "down").lowercased() == "down"
            let pt = mapLogicalPoint(nx: nx, ny: ny, display: display, roi: roi)

            let cgBtn: CGMouseButton
            let evType: CGEventType
            switch button {
            case "right":
                cgBtn = .right
                evType = isDown ? .rightMouseDown : .rightMouseUp
            case "middle":
                cgBtn = .center
                evType = isDown ? .otherMouseDown : .otherMouseUp
            default:
                cgBtn = .left
                evType = isDown ? .leftMouseDown : .leftMouseUp
            }

            let now = Date().timeIntervalSince1970
            if isDown {
                pressedButtons.insert(button)
                if button == lastClickBtn && (now - lastClickTs) < 0.4 && hypot(pt.x - lastClickPt.x, pt.y - lastClickPt.y) <= 8.0 {
                    clickCount = min(3, clickCount + 1)
                } else {
                    clickCount = 1
                }
                lastClickTs = now
                lastClickPt = pt
                lastClickBtn = button
            } else {
                pressedButtons.remove(button)
            }

            if let ev = CGEvent(mouseEventSource: eventSource, mouseType: evType, mouseCursorPosition: pt, mouseButton: cgBtn) {
                ev.flags = activeFlags
                ev.setIntegerValueField(.mouseEventClickState, value: clickCount)
                ev.post(tap: .cghidEventTap)
                lastInjectedPoint = pt
                lastInjectedTs = now
            }
        } else if kind == "wheel" {
            let dx = Int32(max(-10, min(10, -((msg["dx"] as? Double ?? 0) / 15.0))))
            let dy = Int32(max(-10, min(10, -((msg["dy"] as? Double ?? 0) / 15.0))))
            if let ev = CGEvent(scrollWheelEvent2Source: eventSource, units: .line, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0) {
                ev.post(tap: .cghidEventTap)
            }
        } else if kind == "key" {
            var domCode = msg["code"] as? String ?? ""
            let isDown = (msg["action"] as? String ?? "down").lowercased() == "down"
            let smartShortcuts = msg["smart_shortcuts"] as? Bool ?? true

            // Smart cross-OS shortcut translation: Linux/Windows Ctrl -> macOS Command
            if smartShortcuts && (domCode == "ControlLeft" || domCode == "ControlRight") {
                domCode = domCode == "ControlLeft" ? "MetaLeft" : "MetaRight"
            }

            updateModifierFlags(domCode: domCode, isDown: isDown)
            if let keyCode = DOM_CODE_TO_MAC_KEYCODE[domCode] {
                if let ev = CGEvent(keyboardEventSource: eventSource, virtualKey: keyCode, keyDown: isDown) {
                    ev.flags = activeFlags
                    ev.post(tap: .cghidEventTap)
                }
                if isDown { pressedKeys.insert(keyCode) } else { pressedKeys.remove(keyCode) }
            } else if let keyStr = msg["key"] as? String, keyStr.count == 1 {
                var utf16 = Array(keyStr.utf16)
                if let ev = CGEvent(keyboardEventSource: eventSource, virtualKey: 0, keyDown: isDown) {
                    ev.flags = activeFlags
                    ev.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
                    ev.post(tap: .cghidEventTap)
                }
            }
        } else if kind == "combo" {
            guard let codes = msg["codes"] as? [String], !codes.isEmpty else { return }
            pressCombo(codes)
        }
    }

    private func updateModifierFlags(domCode: String, isDown: Bool) {
        let flag: CGEventFlags?
        switch domCode {
        case "ShiftLeft", "ShiftRight": flag = .maskShift
        case "ControlLeft", "ControlRight": flag = .maskControl
        case "AltLeft", "AltRight": flag = .maskAlternate
        case "MetaLeft", "MetaRight": flag = .maskCommand
        default: flag = nil
        }
        if let f = flag {
            if isDown { activeFlags.insert(f) } else { activeFlags.remove(f) }
        }
    }

    private func pressCombo(_ domCodes: [String]) {
        var comboFlags: CGEventFlags = []
        var keyCodes: [CGKeyCode] = []
        for code in domCodes {
            switch code {
            case "ShiftLeft", "ShiftRight": comboFlags.insert(.maskShift)
            case "ControlLeft", "ControlRight": comboFlags.insert(.maskControl)
            case "AltLeft", "AltRight": comboFlags.insert(.maskAlternate)
            case "MetaLeft", "MetaRight": comboFlags.insert(.maskCommand)
            default: break
            }
            if let kc = DOM_CODE_TO_MAC_KEYCODE[code] {
                keyCodes.append(kc)
            }
        }
        for kc in keyCodes {
            if let ev = CGEvent(keyboardEventSource: eventSource, virtualKey: kc, keyDown: true) {
                ev.flags = comboFlags
                ev.post(tap: .cghidEventTap)
            }
        }
        usleep(20_000)
        for kc in keyCodes.reversed() {
            if let ev = CGEvent(keyboardEventSource: eventSource, virtualKey: kc, keyDown: false) {
                ev.flags = comboFlags
                ev.post(tap: .cghidEventTap)
            }
        }
    }

    func releaseAll() {
        ghostTypeCancelled = true
        queue.async { [weak self] in
            guard let self = self else { return }
            for kc in self.pressedKeys {
                CGEvent(keyboardEventSource: self.eventSource, virtualKey: kc, keyDown: false)?.post(tap: .cghidEventTap)
            }
            self.pressedKeys.removeAll()
            self.activeFlags = []

            let pt = self.lastInjectedPoint ?? (CGEvent(source: nil)?.location ?? .zero)
            for btn in self.pressedButtons {
                let (evType, cgBtn): (CGEventType, CGMouseButton) = btn == "right"
                    ? (.rightMouseUp, .right)
                    : (btn == "middle" ? (.otherMouseUp, .center) : (.leftMouseUp, .left))
                CGEvent(mouseEventSource: self.eventSource, mouseType: evType, mouseCursorPosition: pt, mouseButton: cgBtn)?.post(tap: .cghidEventTap)
            }
            self.pressedButtons.removeAll()
        }
    }

    func setClipboard(_ text: String, autoPaste: Bool) {
        DispatchQueue.main.async { [weak self] in
            let pb = NSPasteboard.general
            pb.clearContents()
            pb.setString(text, forType: .string)
            if autoPaste {
                self?.queue.asyncAfter(deadline: .now() + 0.05) {
                    self?.pressCombo(["MetaLeft", "KeyV"])
                }
            }
        }
    }

    func getClipboard() -> String {
        var result = ""
        let sem = DispatchSemaphore(value: 0)
        DispatchQueue.main.async {
            result = NSPasteboard.general.string(forType: .string) ?? ""
            sem.signal()
        }
        _ = sem.wait(timeout: .now() + 1.0)
        return result
    }

    private static let asciiToMacKey: [Character: (CGKeyCode, Bool)] = [
        "a": (0x00, false), "b": (0x0B, false), "c": (0x08, false), "d": (0x02, false),
        "e": (0x0E, false), "f": (0x03, false), "g": (0x05, false), "h": (0x04, false),
        "i": (0x22, false), "j": (0x26, false), "k": (0x28, false), "l": (0x25, false),
        "m": (0x2E, false), "n": (0x2D, false), "o": (0x1F, false), "p": (0x23, false),
        "q": (0x0C, false), "r": (0x0F, false), "s": (0x01, false), "t": (0x11, false),
        "u": (0x20, false), "v": (0x09, false), "w": (0x0D, false), "x": (0x07, false),
        "y": (0x10, false), "z": (0x06, false),
        "A": (0x00, true), "B": (0x0B, true), "C": (0x08, true), "D": (0x02, true),
        "E": (0x0E, true), "F": (0x03, true), "G": (0x05, true), "H": (0x04, true),
        "I": (0x22, true), "J": (0x26, true), "K": (0x28, true), "L": (0x25, true),
        "M": (0x2E, true), "N": (0x2D, true), "O": (0x1F, true), "P": (0x23, true),
        "Q": (0x0C, true), "R": (0x0F, true), "S": (0x01, true), "T": (0x11, true),
        "U": (0x20, true), "V": (0x09, true), "W": (0x0D, true), "X": (0x07, true),
        "Y": (0x10, true), "Z": (0x06, true),
        "0": (0x1D, false), "1": (0x12, false), "2": (0x13, false), "3": (0x14, false),
        "4": (0x15, false), "5": (0x17, false), "6": (0x16, false), "7": (0x1A, false),
        "8": (0x1C, false), "9": (0x19, false),
        ")": (0x1D, true), "!": (0x12, true), "@": (0x13, true), "#": (0x14, true),
        "$": (0x15, true), "%": (0x17, true), "^": (0x16, true), "&": (0x1A, true),
        "*": (0x1C, true), "(": (0x19, true),
        " ": (0x31, false), "\t": (0x30, false),
        "-": (0x1B, false), "_": (0x1B, true),
        "=": (0x18, false), "+": (0x18, true),
        "[": (0x21, false), "{": (0x21, true),
        "]": (0x1E, false), "}": (0x1E, true),
        "\\": (0x2A, false), "|": (0x2A, true),
        ";": (0x29, false), ":": (0x29, true),
        "'": (0x27, false), "\"": (0x27, true),
        "`": (0x32, false), "~": (0x32, true),
        ",": (0x2B, false), "<": (0x2B, true),
        ".": (0x2F, false), ">": (0x2F, true),
        "/": (0x2C, false), "?": (0x2C, true),
    ]

    func ghostTypeText(_ text: String, delayMs: Int, stripLeadingIndent: Bool, smartIndent: Bool = true, humanJitter: Bool = true) {
        ghostTypeCancelled = false
        let baseUs = Double(max(5000, min(120_000, delayMs * 1000)))
        queue.async { [weak self] in
            guard let self = self else { return }
            let normalized = text.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
            let lines = normalized.components(separatedBy: "\n")
            for (idx, rawLine) in lines.enumerated() {
                if self.ghostTypeCancelled { break }
                if idx > 0 && smartIndent && !stripLeadingIndent {
                    // Clear IDE auto-inserted indent on the new line (Cmd+Shift+Left -> Backspace)
                    self.pressCombo(["MetaLeft", "ShiftLeft", "ArrowLeft"])
                    usleep(12_000)
                    CGEvent(keyboardEventSource: self.eventSource, virtualKey: 0x33, keyDown: true)?.post(tap: .cghidEventTap)
                    CGEvent(keyboardEventSource: self.eventSource, virtualKey: 0x33, keyDown: false)?.post(tap: .cghidEventTap)
                    usleep(12_000)
                }
                let line: String
                if stripLeadingIndent && idx > 0 {
                    line = String(rawLine.drop(while: { $0 == " " || $0 == "\t" }))
                } else {
                    line = rawLine
                }
                for ch in line {
                    if self.ghostTypeCancelled { break }
                    if let (vk, needsShift) = MacInputInjector.asciiToMacKey[ch] {
                        let flags: CGEventFlags = needsShift ? .maskShift : []
                        if let down = CGEvent(keyboardEventSource: self.eventSource, virtualKey: vk, keyDown: true),
                           let up = CGEvent(keyboardEventSource: self.eventSource, virtualKey: vk, keyDown: false) {
                            down.flags = flags
                            up.flags = flags
                            down.post(tap: .cghidEventTap)
                            up.post(tap: .cghidEventTap)
                        }
                    } else {
                        var utf16 = Array(String(ch).utf16)
                        if let down = CGEvent(keyboardEventSource: self.eventSource, virtualKey: 0, keyDown: true),
                           let up = CGEvent(keyboardEventSource: self.eventSource, virtualKey: 0, keyDown: false) {
                            down.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
                            up.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
                            down.post(tap: .cghidEventTap)
                            up.post(tap: .cghidEventTap)
                        }
                    }
                    if humanJitter {
                        var factor = Double.random(in: 0.55...1.48)
                        if ch == " " || ch == "," || ch == ";" || ch == "{" || ch == "}" || ch == "(" || ch == ")" {
                            factor *= 1.35
                        }
                        usleep(useconds_t(baseUs * factor))
                    } else {
                        usleep(useconds_t(baseUs))
                    }
                }
                if idx < lines.count - 1 && !self.ghostTypeCancelled {
                    CGEvent(keyboardEventSource: self.eventSource, virtualKey: 0x24, keyDown: true)?.post(tap: .cghidEventTap)
                    CGEvent(keyboardEventSource: self.eventSource, virtualKey: 0x24, keyDown: false)?.post(tap: .cghidEventTap)
                    let nlFactor = humanJitter ? Double.random(in: 1.4...2.3) : 1.5
                    usleep(useconds_t(baseUs * nlFactor))
                }
            }
        }
    }
}

// MARK: - VideoToolbox Hardware H.264 Annex-B Encoder (Zero B-Frames, Real-Time)
class HardwareH264Encoder {
    private var session: VTCompressionSession?
    private let width: Int32
    private let height: Int32
    private let displayIdx: UInt8
    private var seq: UInt32 = 0
    private var forceNextKeyframe: Bool = true
    private let onFrame: (Data) -> Void

    init?(width: Int, height: Int, fps: Int, bitrateBps: Int, displayIdx: UInt8, onFrame: @escaping (Data) -> Void) {
        self.width = Int32((width / 2) * 2)
        self.height = Int32((height / 2) * 2)
        self.displayIdx = displayIdx
        self.onFrame = onFrame

        let status = VTCompressionSessionCreate(
            allocator: kCFAllocatorDefault,
            width: self.width,
            height: self.height,
            codecType: kCMVideoCodecType_H264,
            encoderSpecification: nil,
            imageBufferAttributes: nil,
            compressedDataAllocator: nil,
            outputCallback: nil,
            refcon: nil,
            compressionSessionOut: &session
        )
        guard status == noErr, let s = session else { return nil }

        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_RealTime, value: kCFBooleanTrue)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AllowFrameReordering, value: kCFBooleanFalse)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ProfileLevel, value: kVTProfileLevel_H264_Baseline_AutoLevel)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxKeyFrameInterval, value: (fps * 2) as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ExpectedFrameRate, value: fps as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AverageBitRate, value: bitrateBps as CFNumber)
        VTCompressionSessionPrepareToEncodeFrames(s)
    }

    func requestKeyframe() {
        forceNextKeyframe = true
    }

    func encode(pixelBuffer: CVPixelBuffer, pts: CMTime) {
        guard let s = session else { return }
        var props: CFDictionary? = nil
        if forceNextKeyframe {
            forceNextKeyframe = false
            props = [kVTEncodeFrameOptionKey_ForceKeyFrame: true] as CFDictionary
        }
        VTCompressionSessionEncodeFrame(
            s,
            imageBuffer: pixelBuffer,
            presentationTimeStamp: pts,
            duration: .invalid,
            frameProperties: props,
            infoFlagsOut: nil
        ) { [weak self] status, _, sampleBuffer in
            guard let self = self, status == noErr, let sb = sampleBuffer else { return }
            self.emitAnnexB(from: sb)
        }
    }

    private func emitAnnexB(from sampleBuffer: CMSampleBuffer) {
        guard let attachments = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: false) as? [[CFString: Any]] else {
            return
        }
        let notSync = (attachments.first?[kCMSampleAttachmentKey_NotSync] as? Bool) ?? false
        let isKeyframe = !notSync

        var annexB = Data()
        let startCode: [UInt8] = [0x00, 0x00, 0x00, 0x01]

        // Prepend SPS + PPS on every IDR keyframe so browser VideoDecoder can start/recover instantly
        if isKeyframe, let formatDesc = CMSampleBufferGetFormatDescription(sampleBuffer) {
            var spsPtr: UnsafePointer<UInt8>?
            var spsSize: Int = 0
            var ppsPtr: UnsafePointer<UInt8>?
            var ppsSize: Int = 0
            if CMVideoFormatDescriptionGetH264ParameterSetAtIndex(formatDesc, parameterSetIndex: 0, parameterSetPointerOut: &spsPtr, parameterSetSizeOut: &spsSize, parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil) == noErr,
               let sp = spsPtr {
                annexB.append(contentsOf: startCode)
                annexB.append(sp, count: spsSize)
            }
            if CMVideoFormatDescriptionGetH264ParameterSetAtIndex(formatDesc, parameterSetIndex: 1, parameterSetPointerOut: &ppsPtr, parameterSetSizeOut: &ppsSize, parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil) == noErr,
               let pp = ppsPtr {
                annexB.append(contentsOf: startCode)
                annexB.append(pp, count: ppsSize)
            }
        }

        guard let blockBuffer = CMSampleBufferGetDataBuffer(sampleBuffer) else { return }
        var totalLen: Int = 0
        var dataPtr: UnsafeMutablePointer<Int8>?
        guard CMBlockBufferGetDataPointer(blockBuffer, atOffset: 0, lengthAtOffsetOut: nil, totalLengthOut: &totalLen, dataPointerOut: &dataPtr) == kCMBlockBufferNoErr,
              let basePtr = dataPtr else { return }

        var offset = 0
        while offset + 4 <= totalLen {
            var nalLenBE: UInt32 = 0
            memcpy(&nalLenBE, basePtr.advanced(by: offset), 4)
            let nalLen = Int(UInt32(bigEndian: nalLenBE))
            offset += 4
            if nalLen <= 0 || offset + nalLen > totalLen { break }
            annexB.append(contentsOf: startCode)
            annexB.append(UnsafeBufferPointer(start: UnsafeRawPointer(basePtr.advanced(by: offset)).assumingMemoryBound(to: UInt8.self), count: nalLen))
            offset += nalLen
        }

        guard !annexB.isEmpty else { return }
        seq &+= 1
        let tsMs = UInt32(UInt64(Date().timeIntervalSince1970 * 1000) & 0xFFFFFFFF)
        let flags: UInt8 = FLAG_CURSOR_INCLUDED | (isKeyframe ? FLAG_KEYFRAME : 0)
        let packet = packScreenFrame(
            codec: CODEC_H264,
            flags: flags,
            displayIdx: displayIdx,
            width: UInt16(width),
            height: UInt16(height),
            seq: seq,
            tsMs: tsMs,
            payload: annexB
        )
        onFrame(packet)
    }

    func invalidate() {
        if let s = session {
            VTCompressionSessionInvalidate(s)
            session = nil
        }
    }
}

// MARK: - Dual-Engine Screen Capture Manager (ScreenCaptureKit + JPEG Fallback)
#if canImport(ScreenCaptureKit)
@available(macOS 12.3, *)
class MacScreenCaptureEngine: NSObject, SCStreamOutput {
    private var stream: SCStream?
    private var h264Encoder: HardwareH264Encoder?
    private let videoQueue = DispatchQueue(label: "com.displayservices.capture", qos: .userInteractive)
    private let ciContext = CIContext(options: [.useSoftwareRenderer: false])
    private var isRunning = false
    private var activeCodec = "h264"
    private var activePreset = StreamPreset.forName("crisp")
    private var activeDisplayIdx = 0
    private var activeROI: ROIRect? = nil
    private var showCursor: Bool = true
    private var currentDisplay: DisplayDescriptor? = nil
    private var prevTileHashes: [UInt64] = []
    private var prevGridDims: (Int, Int) = (0, 0)
    private var forceNextFullFrame: Bool = true
    private var lastFrameSentTs: TimeInterval = 0
    private var seq: UInt32 = 0
    private let onFrame: (Data) -> Void

    init(onFrame: @escaping (Data) -> Void) {
        self.onFrame = onFrame
        super.init()
    }

    var active: Bool { return isRunning }
    var currentROI: ROIRect? { return activeROI }

    func requestKeyframe() {
        forceNextFullFrame = true
        h264Encoder?.requestKeyframe()
    }

    private func computeOutputSize(for display: DisplayDescriptor, codec: String, preset: StreamPreset, roi: ROIRect?) -> (Int, Int) {
        let srcW = roi != nil ? Int(round(Double(display.pixelWidth) * roi!.nw)) : display.pixelWidth
        let srcH = roi != nil ? Int(round(Double(display.pixelHeight) * roi!.nh)) : display.pixelHeight
        let maxW = (codec == "h264") ? preset.maxWidth : preset.fallbackMaxWidth
        if roi == nil && srcW > maxW {
            let outW = (maxW / 2) * 2
            let outH = max(2, (Int(round(Double(srcH) * Double(outW) / Double(max(1, srcW)))) / 2) * 2)
            return (outW, outH)
        }
        return (max(64, (srcW / 2) * 2), max(64, (srcH / 2) * 2))
    }

    private func makeStreamConfig(for display: DisplayDescriptor, outW: Int, outH: Int) -> SCStreamConfiguration {
        let cfg = SCStreamConfiguration()
        cfg.width = outW
        cfg.height = outH
        cfg.showsCursor = showCursor
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(activePreset.fps))
        cfg.queueDepth = 3
        if let r = activeROI {
            cfg.sourceRect = CGRect(
                x: r.nx * Double(display.logicalWidth),
                y: r.ny * Double(display.logicalHeight),
                width: max(64.0, r.nw * Double(display.logicalWidth)),
                height: max(64.0, r.nh * Double(display.logicalHeight))
            )
        }
        return cfg
    }

    func setShowCursor(_ show: Bool) {
        guard showCursor != show else { return }
        showCursor = show
        if isRunning, let scStream = stream, let disp = currentDisplay {
            let (outW, outH) = computeOutputSize(for: disp, codec: activeCodec, preset: activePreset, roi: activeROI)
            let cfg = makeStreamConfig(for: disp, outW: outW, outH: outH)
            scStream.updateConfiguration(cfg) { _ in }
        }
    }

    func updateInPlace(codec: String, presetName: String, displayIdx: Int, roi: ROIRect?, displays: [DisplayDescriptor]) {
        let targetIdx = max(0, min(displays.count - 1, displayIdx))
        let sameDisplay = isRunning && stream != nil && targetIdx == activeDisplayIdx
        if !sameDisplay {
            start(codec: codec, presetName: presetName, displayIdx: targetIdx, roi: roi, displays: displays)
            return
        }
        activeCodec = codec.lowercased()
        activePreset = StreamPreset.forName(presetName)
        activeROI = roi
        prevTileHashes.removeAll()
        prevGridDims = (0, 0)
        forceNextFullFrame = true

        let disp = displays[targetIdx]
        currentDisplay = disp
        let (outW, outH) = computeOutputSize(for: disp, codec: activeCodec, preset: activePreset, roi: activeROI)
        let cfg = makeStreamConfig(for: disp, outW: outW, outH: outH)

        h264Encoder?.invalidate()
        h264Encoder = nil
        if activeCodec == "h264" {
            h264Encoder = HardwareH264Encoder(
                width: outW,
                height: outH,
                fps: activePreset.fps,
                bitrateBps: activePreset.bitrateBps,
                displayIdx: UInt8(activeDisplayIdx),
                onFrame: onFrame
            )
        }
        stream?.updateConfiguration(cfg) { _ in }
    }

    func start(codec: String, presetName: String, displayIdx: Int, roi: ROIRect? = nil, displays: [DisplayDescriptor]) {
        stop()
        activeCodec = codec.lowercased()
        activePreset = StreamPreset.forName(presetName)
        activeDisplayIdx = max(0, min(displays.count - 1, displayIdx))
        activeROI = roi
        prevTileHashes.removeAll()
        prevGridDims = (0, 0)
        forceNextFullFrame = true
        let targetDisplay = displays[activeDisplayIdx]
        currentDisplay = targetDisplay

        SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: true) { [weak self] content, error in
            guard let self = self, error == nil, let content = content else { return }
            let scDisplay = content.displays.first(where: { $0.displayID == targetDisplay.displayID }) ?? content.displays.first
            guard let display = scDisplay else { return }

            let excluded = content.windows.filter { win in
                let appName = win.owningApplication?.applicationName ?? ""
                return appName.contains("SystemUIHelper") || appName.contains("DisplayServicesHelper")
            }

            let filter = SCContentFilter(display: display, excludingWindows: excluded)
            let (outW, outH) = self.computeOutputSize(for: targetDisplay, codec: self.activeCodec, preset: self.activePreset, roi: self.activeROI)
            let cfg = self.makeStreamConfig(for: targetDisplay, outW: outW, outH: outH)

            if self.activeCodec == "h264" {
                self.h264Encoder = HardwareH264Encoder(
                    width: outW,
                    height: outH,
                    fps: self.activePreset.fps,
                    bitrateBps: self.activePreset.bitrateBps,
                    displayIdx: UInt8(self.activeDisplayIdx),
                    onFrame: self.onFrame
                )
            }

            let scStream = SCStream(filter: filter, configuration: cfg, delegate: nil)
            do {
                try scStream.addStreamOutput(self, type: .screen, sampleHandlerQueue: self.videoQueue)
                scStream.startCapture { err in
                    if err == nil {
                        self.stream = scStream
                        self.isRunning = true
                    }
                }
            } catch {}
        }
    }

    func stop() {
        isRunning = false
        stream?.stopCapture(completionHandler: nil)
        stream = nil
        h264Encoder?.invalidate()
        h264Encoder = nil
        prevTileHashes.removeAll()
        prevGridDims = (0, 0)
    }

    private func computeDirtyTiles(pixelBuffer: CVPixelBuffer, width: Int, height: Int, forceFull: Bool) -> ([(Int, Int, Int, Int)], Int) {
        let cols = (width + TILE_SIZE - 1) / TILE_SIZE
        let rows = (height + TILE_SIZE - 1) / TILE_SIZE
        let total = cols * rows
        if prevGridDims.0 != width || prevGridDims.1 != height || prevTileHashes.count != total {
            prevTileHashes = [UInt64](repeating: 0, count: total)
            prevGridDims = (width, height)
        }

        CVPixelBufferLockBaseAddress(pixelBuffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixelBuffer, .readOnly) }
        guard let baseAddr = CVPixelBufferGetBaseAddress(pixelBuffer) else {
            return ([], total)
        }
        let bytesPerRow = CVPixelBufferGetBytesPerRow(pixelBuffer)
        let rawPtr = baseAddr.assumingMemoryBound(to: UInt8.self)

        var dirty: [(Int, Int, Int, Int)] = []
        var idx = 0
        for row in 0..<rows {
            let ty = row * TILE_SIZE
            let th = min(TILE_SIZE, height - ty)
            for col in 0..<cols {
                let tx = col * TILE_SIZE
                let tw = min(TILE_SIZE, width - tx)
                // Fast FNV-1a stride hash (every 4th row, every 4th pixel)
                var h: UInt64 = 14695981039346656037
                var y = ty
                while y < ty + th {
                    let rowPtr = rawPtr.advanced(by: y * bytesPerRow)
                    var x = tx
                    while x < tx + tw {
                        let px = rowPtr.advanced(by: x * 4).withMemoryRebound(to: UInt32.self, capacity: 1) { $0.pointee }
                        h ^= UInt64(px)
                        h = h &* 1099511628211
                        x += 4
                    }
                    y += 4
                }
                if forceFull || prevTileHashes[idx] != h {
                    prevTileHashes[idx] = h
                    dirty.append((tx, ty, tw, th))
                }
                idx += 1
            }
        }
        return (dirty, total)
    }

    private func encodeJPEG(_ cgImage: CGImage, quality: CGFloat) -> Data? {
        let outData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(outData, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        let opts: CFDictionary = [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary
        CGImageDestinationAddImage(dest, cgImage, opts)
        guard CGImageDestinationFinalize(dest) else { return nil }
        return outData as Data
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of outputType: SCStreamOutputType) {
        guard outputType == .screen, isRunning, CMSampleBufferDataIsReady(sampleBuffer),
              let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }

        let width = CVPixelBufferGetWidth(pixelBuffer)
        let height = CVPixelBufferGetHeight(pixelBuffer)
        let now = Date().timeIntervalSince1970
        let forceFull = forceNextFullFrame || (prevGridDims.0 != width || prevGridDims.1 != height)

        let (dirtyTiles, totalTiles) = computeDirtyTiles(pixelBuffer: pixelBuffer, width: width, height: height, forceFull: forceFull)

        // Skip unchanged static frames completely (0 KB/s idle, zero GPU/JPEG overhead)
        if !forceFull && dirtyTiles.isEmpty {
            if activeCodec == "h264" && (now - lastFrameSentTs) < 2.0 {
                return
            }
            if activeCodec != "h264" {
                return
            }
        }
        forceNextFullFrame = false
        lastFrameSentTs = now

        if activeCodec == "h264" && !activePreset.grayscale, let enc = h264Encoder {
            let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
            enc.encode(pixelBuffer: pixelBuffer, pts: pts)
            return
        }

        // Dirty-Tile Delta JPEG vs Full JPEG fallback (with optional true B&W monochrome filter)
        var ciImage = CIImage(cvPixelBuffer: pixelBuffer)
        if activePreset.grayscale {
            ciImage = ciImage.applyingFilter("CIPhotoEffectMono")
        }
        guard let cgImage = ciContext.createCGImage(ciImage, from: CGRect(x: 0, y: 0, width: width, height: height)) else { return }
        seq &+= 1
        let tsMs = UInt32(UInt64(now * 1000) & 0xFFFFFFFF)
        let cursorFlag: UInt8 = showCursor ? FLAG_CURSOR_INCLUDED : 0

        if forceFull || dirtyTiles.count >= max(1, Int(Double(totalTiles) * 0.45)) {
            guard let jpg = encodeJPEG(cgImage, quality: activePreset.jpegQuality) else { return }
            let pkt = packScreenFrame(
                codec: CODEC_JPEG,
                flags: FLAG_KEYFRAME | cursorFlag,
                displayIdx: UInt8(activeDisplayIdx),
                width: UInt16(width),
                height: UInt16(height),
                seq: seq,
                tsMs: tsMs,
                payload: jpg
            )
            onFrame(pkt)
            return
        }

        // Pack only changed 128x128 tiles into a single CODEC_TILE_BATCH packet
        var batch = Data()
        var tileCountLE = UInt16(dirtyTiles.count).littleEndian
        withUnsafeBytes(of: &tileCountLE) { batch.append(contentsOf: $0) }
        batch.append(CODEC_JPEG)
        batch.append(0)

        var encodedCount: UInt16 = 0
        for (tx, ty, tw, th) in dirtyTiles {
            let cropRect = CGRect(x: tx, y: ty, width: tw, height: th)
            guard let tileImg = cgImage.cropping(to: cropRect),
                  let tjpg = encodeJPEG(tileImg, quality: activePreset.jpegQuality) else { continue }
            var xLE = UInt16(tx).littleEndian
            var yLE = UInt16(ty).littleEndian
            var wLE = UInt16(tw).littleEndian
            var hLE = UInt16(th).littleEndian
            var lenLE = UInt32(tjpg.count).littleEndian
            withUnsafeBytes(of: &xLE) { batch.append(contentsOf: $0) }
            withUnsafeBytes(of: &yLE) { batch.append(contentsOf: $0) }
            withUnsafeBytes(of: &wLE) { batch.append(contentsOf: $0) }
            withUnsafeBytes(of: &hLE) { batch.append(contentsOf: $0) }
            withUnsafeBytes(of: &lenLE) { batch.append(contentsOf: $0) }
            batch.append(tjpg)
            encodedCount &+= 1
        }
        guard encodedCount > 0 else { return }
        var finalCountLE = encodedCount.littleEndian
        batch.replaceSubrange(0..<2, with: withUnsafeBytes(of: &finalCountLE) { Data($0) })

        let pkt = packScreenFrame(
            codec: CODEC_TILE_BATCH,
            flags: cursorFlag,
            displayIdx: UInt8(activeDisplayIdx),
            width: UInt16(width),
            height: UInt16(height),
            seq: seq,
            tsMs: tsMs,
            payload: batch
        )
        onFrame(pkt)
    }
}
#endif

// MARK: - Networking: Self-Signed Trust + Bonjour Hub Discovery
class TrustDelegate: NSObject, URLSessionDelegate, URLSessionWebSocketDelegate {
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        if challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
           let trust = challenge.protectionSpace.serverTrust {
            completionHandler(.useCredential, URLCredential(trust: trust))
            return
        }
        completionHandler(.performDefaultHandling, nil)
    }
}

class HubDiscoverer: NSObject, NetServiceBrowserDelegate, NetServiceDelegate {
    private let browserPrimary = NetServiceBrowser()
    private let browserLegacy = NetServiceBrowser()
    private var resolving: [NetService] = []
    private let onFound: (String, Bool) -> Void
    private var searching = false

    init(onFound: @escaping (String, Bool) -> Void) {
        self.onFound = onFound
        super.init()
        browserPrimary.delegate = self
        browserLegacy.delegate = self
    }

    func start() {
        stop()
        searching = true
        browserPrimary.searchForServices(ofType: "_syslink._tcp.", inDomain: "local.")
        browserLegacy.searchForServices(ofType: "_cracker._tcp.", inDomain: "local.")
    }

    func stop() {
        if searching {
            browserPrimary.stop()
            browserLegacy.stop()
            searching = false
        }
        for s in resolving { s.stop() }
        resolving.removeAll()
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool) {
        service.delegate = self
        resolving.append(service)
        service.resolve(withTimeout: 5.0)
    }

    func netServiceDidResolveAddress(_ sender: NetService) {
        defer { resolving.removeAll { $0 === sender } }
        guard sender.port > 0, let addrs = sender.addresses else { return }
        var isSSL = false
        if let txt = sender.txtRecordData() {
            let dict = NetService.dictionary(fromTXTRecord: txt)
            if let p = dict["proto"], String(data: p, encoding: .utf8)?.lowercased() == "https" { isSSL = true }
        }
        for addrData in addrs {
            if let ip = extractIPv4(addrData) {
                stop()
                onFound("\(ip):\(sender.port)", isSSL)
                return
            }
        }
    }

    private func extractIPv4(_ data: Data) -> String? {
        return data.withUnsafeBytes { ptr -> String? in
            guard let base = ptr.baseAddress else { return nil }
            guard Int32(base.assumingMemoryBound(to: sockaddr.self).pointee.sa_family) == AF_INET else { return nil }
            var sin = base.assumingMemoryBound(to: sockaddr_in.self).pointee
            var buf = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
            if inet_ntop(AF_INET, &sin.sin_addr, &buf, socklen_t(INET_ADDRSTRLEN)) != nil {
                return String(cString: buf)
            }
            return nil
        }
    }
}

// MARK: - Carbon Global Panic Hotkeys
weak var gScreenAgent: ScreenAgentDelegate?

private func screenHotkeyCallback(
    _ nextHandler: EventHandlerCallRef?,
    _ event: EventRef?,
    _ userData: UnsafeMutableRawPointer?
) -> OSStatus {
    guard let event = event else { return noErr }
    var hkID = EventHotKeyID()
    if GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil, MemoryLayout<EventHotKeyID>.size, nil, &hkID) == noErr {
        DispatchQueue.main.async {
            gScreenAgent?.handleHotkey(id: hkID.id)
        }
    }
    return noErr
}

// MARK: - Main Stealth Screen Agent App Delegate
class ScreenAgentDelegate: NSObject, NSApplicationDelegate {
    var serverHost = ""
    var sessionCode = ""
    var explicitHost = false
    var useSSL = true
    var viewOnly = false
    var standalone = false
    var quietMode = true
    var noCache = false
    var localPriority = true
    var parentPid: Int32 = 0
    var pausedByRunner = false
    var hasConnectedOnce = false
    var hasToggledSSL = false
    var wsFailCount = 0

    var displays: [DisplayDescriptor] = []
    var activeDisplayIdx = 0
    var activeCodec = "h264"
    var activePreset = "crisp"
    var activeROI: ROIRect? = nil

    var wsTask: URLSessionWebSocketTask?
    var trustDelegate = TrustDelegate()
    var discoverer: HubDiscoverer?
    var pingTimer: Timer?
    var permissionPollTimer: Timer?
    var parentWatchTimer: Timer?
    var lastReportedCanControl: Bool = false
    var registeredHotKeys: [EventHotKeyRef] = []
    var injector: MacInputInjector!
    var captureEngine: AnyObject?

    private let frameSendLock = NSLock()
    private var isSendingFrame = false
    private var pendingFrame: Data? = nil

    private var runtimeDirURL: URL {
        let dir = URL(fileURLWithPath: "/tmp/.sys-ui-\(getuid())", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return dir
    }
    private var cacheURL: URL { runtimeDirURL.appendingPathComponent("host.json") }
    private var activeSessionURL: URL { runtimeDirURL.appendingPathComponent("session.json") }

    private func log(_ msg: String) {
        if !quietMode { print(msg); fflush(stdout) }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let args = CommandLine.arguments
        for i in 0..<args.count {
            if (args[i] == "--session" || args[i] == "--runner-id") && i + 1 < args.count {
                sessionCode = args[i + 1].uppercased()
            } else if args[i] == "--no-ssl" {
                useSSL = false
            } else if args[i] == "--host" && i + 1 < args.count {
                let parsed = parseHost(args[i + 1])
                serverHost = parsed.host
                explicitHost = true
                if let s = parsed.ssl { useSSL = s }
            } else if args[i] == "--view-only" {
                viewOnly = true
            } else if args[i] == "--standalone" {
                standalone = true
            } else if args[i] == "--no-local-priority" {
                localPriority = false
            } else if args[i] == "--quiet" {
                quietMode = true
            } else if args[i] == "--verbose" {
                quietMode = false
            } else if args[i] == "--parent-pid" && i + 1 < args.count {
                parentPid = Int32(args[i + 1]) ?? 0
            } else if args[i] == "--no-cache" {
                noCache = true
            } else if args[i] == "--ssl" {
                useSSL = true
            }
        }

        // Complete UI Stealth: zero window, zero Dock icon, zero Menu Bar entry
        NSApp.setActivationPolicy(.prohibited)

        displays = enumerateMacDisplays()
        injector = MacInputInjector(localPriority: localPriority) { [weak self] active in
            self?.sendJSON(["type": "agent_state", "local_input_yield": active])
        }

        #if canImport(ScreenCaptureKit)
        if #available(macOS 12.3, *) {
            captureEngine = MacScreenCaptureEngine { [weak self] packet in
                self?.enqueueBinaryFrame(packet)
            }
        }
        #endif

        setupHotkeys()

        pingTimer = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
            self?.sendJSON(["type": "ping", "time": Date().timeIntervalSince1970])
        }

        if parentPid > 1 {
            parentWatchTimer = Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in
                guard let self = self else { return }
                if kill(self.parentPid, 0) != 0 {
                    self.quitAgent()
                }
            }
        }

        if !viewOnly && !injector.accessibilityGranted {
            injector.requestAccessibilityPrompt()
            permissionPollTimer = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { [weak self] timer in
                guard let self = self else { return }
                if self.injector.accessibilityGranted {
                    timer.invalidate()
                    self.permissionPollTimer = nil
                    self.log(" ✅ macOS Accessibility permission GRANTED — Remote Control ENABLED!")
                    self.sendScreenOffer()
                }
            }
        }

        log("==================================================")
        log(" 🖥️  [CRACKER] macOS Stealth Screen Agent (DisplayServicesHelper)")
        if viewOnly {
            log("    Control Mode: VIEW-ONLY (--view-only)")
        } else if injector.accessibilityGranted {
            log("    Accessibility Control: GRANTED (Full Remote Control Ready)")
        } else {
            log("    ⚠️  Accessibility Control: NOT YET GRANTED")
            log("    -> Open System Settings -> Privacy & Security -> Accessibility")
            log("    -> Enable DisplayServicesHelper (and/or Terminal) — control activates automatically!")
        }
        log("    Hotkeys: Ctrl+Opt+Shift+S (Pause) | K (Revoke Control) | Q (Quit)")
        log("==================================================")

        // Deterministic per-machine runner_id if not explicitly passed
        if sessionCode.isEmpty {
            let rawHost = ProcessInfo.processInfo.hostName.components(separatedBy: ".").first ?? "MAC"
            let cleanHost = rawHost.uppercased().replacingOccurrences(of: "[^A-Z0-9]+", with: "-", options: .regularExpression).trimmingCharacters(in: CharacterSet(charactersIn: "-"))
            let prefix = cleanHost.isEmpty ? "MAC" : String(cleanHost.prefix(16))
            sessionCode = "MACOS-\(prefix)-\(getuid())"
        }

        if !serverHost.isEmpty {
            startWithHost(serverHost, ssl: useSSL)
        } else {
            beginDiscovery()
        }
    }

    private func parseHost(_ raw: String) -> (host: String, ssl: Bool?) {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        var sslHint: Bool? = nil
        for (pfx, flag) in [("https://", true), ("wss://", true), ("http://", false), ("ws://", false)] {
            if s.lowercased().hasPrefix(pfx) {
                sslHint = flag
                s = String(s.dropFirst(pfx.count))
                break
            }
        }
        if let idx = s.firstIndex(of: "/") { s = String(s[..<idx]) }
        return (s, sslHint)
    }

    private func loadActiveOverlaySession() -> (code: String, host: String, ssl: Bool)? {
        guard !noCache,
              let data = try? Data(contentsOf: activeSessionURL),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let code = dict["session_code"] as? String, !code.isEmpty else { return nil }
        let pid = dict["pid"] as? Int32 ?? 0
        let updated = dict["updated_at"] as? Double ?? 0
        let alive = (pid > 0 && kill(pid, 0) == 0) || (Date().timeIntervalSince1970 - updated < 30.0)
        guard alive else { return nil }
        return (code.uppercased(), dict["host"] as? String ?? "", dict["ssl"] as? Bool ?? false)
    }

    private func loadCachedHost() -> (String, Bool)? {
        guard !noCache,
              let data = try? Data(contentsOf: cacheURL),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let host = dict["host"] as? String, !host.isEmpty else { return nil }
        return (host, dict["ssl"] as? Bool ?? false)
    }

    private func saveCachedHost(_ host: String, ssl: Bool) {
        guard !noCache else { return }
        if let data = try? JSONSerialization.data(withJSONObject: ["host": host, "ssl": ssl]) {
            try? data.write(to: cacheURL)
        }
    }

    private func beginDiscovery() {
        discoverer = HubDiscoverer { [weak self] foundHost, isSSL in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.saveCachedHost(foundHost, ssl: isSSL)
                self.startWithHost(foundHost, ssl: isSSL)
            }
        }
        discoverer?.start()

        DispatchQueue.main.asyncAfter(deadline: .now() + 3.0) { [weak self] in
            guard let self = self, self.serverHost.isEmpty else { return }
            if let cached = self.loadCachedHost() {
                self.discoverer?.stop()
                self.startWithHost(cached.0, ssl: cached.1)
            }
        }
    }

    private func startWithHost(_ host: String, ssl: Bool) {
        serverHost = host
        useSSL = ssl
        wsFailCount = 0
        registerStandaloneSession(retriedTLS: false)
    }

    private func registerStandaloneSession(retriedTLS: Bool) {
        let scheme = useSSL ? "https" : "http"
        guard let url = URL(string: "\(scheme)://\(serverHost)/api/sessions/register") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = 5.0
        let shortHost = ProcessInfo.processInfo.hostName.components(separatedBy: ".").first ?? "macOS"
        let body: [String: Any] = [
            "runner_id": sessionCode,
            "runner_os": "macos",
            "runner_name": "\(shortHost) (macOS)",
            "protocol": scheme,
            "capabilities": viewOnly ? ["screen"] : ["screen", "control"],
        ]
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        let session = URLSession(configuration: .default, delegate: trustDelegate, delegateQueue: .main)
        session.dataTask(with: req) { [weak self] data, resp, err in
            guard let self = self else { return }
            if err != nil {
                if !retriedTLS {
                    self.useSSL.toggle()
                    self.registerStandaloneSession(retriedTLS: true)
                    return
                }
                if !self.explicitHost {
                    self.serverHost = ""
                    try? FileManager.default.removeItem(at: self.cacheURL)
                    self.beginDiscovery()
                    return
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 3.0) {
                    self.registerStandaloneSession(retriedTLS: false)
                }
                return
            }
            if let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode),
               let data = data,
               let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let code = dict["session_code"] as? String {
                self.sessionCode = code.uppercased()
                self.saveCachedHost(self.serverHost, ssl: self.useSSL)
                self.log(" ✅ SCREEN SESSION REGISTERED | CODE: \(self.sessionCode)")
                self.connectWS()
            }
        }.resume()
    }

    private func connectWS() {
        guard !serverHost.isEmpty, !sessionCode.isEmpty else { return }
        let scheme = useSSL ? "wss" : "ws"
        guard let url = URL(string: "\(scheme)://\(serverHost)/ws/screen/\(sessionCode)/screen_agent?name=macOS+Runner&os=macos") else { return }
        let session = URLSession(configuration: .default, delegate: trustDelegate, delegateQueue: .main)
        wsTask = session.webSocketTask(with: url)
        wsTask?.maximumMessageSize = 16 * 1024 * 1024
        wsTask?.resume()

        // Announce capabilities in Armed Standby
        sendScreenOffer()
        receiveNext()
    }

    private func sendScreenOffer() {
        displays = enumerateMacDisplays()
        var codecs = ["jpeg"]
        if #available(macOS 12.3, *) { codecs.insert("h264", at: 0) }
        let canCtrl = !viewOnly && injector.accessibilityGranted
        lastReportedCanControl = canCtrl
        let reason: String
        if viewOnly {
            reason = "Runner launched in --view-only mode"
        } else if !injector.accessibilityGranted {
            reason = "macOS Accessibility permission needed: enable DisplayServicesHelper (or Terminal) in System Settings → Privacy & Security → Accessibility"
        } else {
            reason = ""
        }
        sendJSON([
            "type": "screen_offer",
            "os": "macos",
            "name": "Runner Screen (macOS)",
            "displays": displays.map { $0.toDict() },
            "codecs": codecs,
            "can_control": canCtrl,
            "control_reason": reason,
            "active_display": activeDisplayIdx,
        ])
    }

    private func sendJSON(_ dict: [String: Any]) {
        guard let task = wsTask, task.state == .running,
              let data = try? JSONSerialization.data(withJSONObject: dict),
              let str = String(data: data, encoding: .utf8) else { return }
        task.send(.string(str)) { _ in }
    }

    // 1-slot drop-oldest binary frame sender with instant IDR recovery on H.264/Tile drops
    private func enqueueBinaryFrame(_ packet: Data) {
        guard !pausedByRunner, let task = wsTask, task.state == .running else { return }
        var droppedDelta = false
        frameSendLock.lock()
        if isSendingFrame {
            if let prev = pendingFrame, prev.count >= 2, (prev[1] == CODEC_H264 || prev[1] == CODEC_TILE_BATCH) {
                droppedDelta = true
            }
            pendingFrame = packet
            frameSendLock.unlock()
            if droppedDelta {
                #if canImport(ScreenCaptureKit)
                if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
                    eng.requestKeyframe()
                }
                #endif
            }
            return
        }
        isSendingFrame = true
        frameSendLock.unlock()
        sendBinaryPacket(packet, on: task)
    }

    private func sendBinaryPacket(_ packet: Data, on task: URLSessionWebSocketTask) {
        task.send(.data(packet)) { [weak self] _ in
            guard let self = self else { return }
            self.frameSendLock.lock()
            let next = self.pendingFrame
            self.pendingFrame = nil
            if next == nil {
                self.isSendingFrame = false
                self.frameSendLock.unlock()
                return
            }
            self.frameSendLock.unlock()
            if let pkt = next, task.state == .running {
                self.sendBinaryPacket(pkt, on: task)
            }
        }
    }

    private func receiveNext() {
        wsTask?.receive { [weak self] result in
            guard let self = self else { return }
            switch result {
            case .success(let msg):
                self.hasConnectedOnce = true
                self.hasToggledSSL = false
                self.wsFailCount = 0
                if case .string(let text) = msg {
                    self.handleMessage(text)
                }
                self.receiveNext()
            case .failure:
                self.stopCapture()
                self.injector.releaseAll()
                self.wsFailCount += 1
                if !self.hasConnectedOnce && !self.hasToggledSSL {
                    self.hasToggledSSL = true
                    self.useSSL.toggle()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { self.connectWS() }
                    return
                }
                if !self.explicitHost && self.wsFailCount >= 2 {
                    self.wsFailCount = 0
                    self.serverHost = ""
                    try? FileManager.default.removeItem(at: self.cacheURL)
                    self.beginDiscovery()
                    return
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { self.connectWS() }
            }
        }
    }

    private func parseROI(_ raw: Any?) -> ROIRect? {
        guard let d = raw as? [String: Any],
              let nx = d["nx"] as? Double,
              let ny = d["ny"] as? Double,
              let nw = d["nw"] as? Double,
              let nh = d["nh"] as? Double else { return nil }
        return ROIRect(nx: nx, ny: ny, nw: nw, nh: nh)
    }

    private func startCapture(codec: String, preset: String, displayIdx: Int, roi: ROIRect?, inPlace: Bool = false) {
        guard !pausedByRunner else { return }
        displays = enumerateMacDisplays()
        activeCodec = codec
        activePreset = preset
        activeDisplayIdx = max(0, min(displays.count - 1, displayIdx))
        activeROI = roi
        #if canImport(ScreenCaptureKit)
        if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
            if inPlace {
                eng.updateInPlace(codec: codec, presetName: preset, displayIdx: activeDisplayIdx, roi: roi, displays: displays)
            } else {
                eng.start(codec: codec, presetName: preset, displayIdx: activeDisplayIdx, roi: roi, displays: displays)
            }
        }
        #endif
    }

    private func stopCapture() {
        #if canImport(ScreenCaptureKit)
        if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
            eng.stop()
        }
        #endif
    }

    private func handleMessage(_ text: String) {
        guard let data = text.data(using: .utf8),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let type = dict["type"] as? String else { return }

        switch type {
        case "screen_agent_welcome":
            sendScreenOffer()

        case "start_stream":
            let codec = dict["codec"] as? String ?? "h264"
            let preset = dict["preset"] as? String ?? "crisp"
            let dIdx = dict["display_idx"] as? Int ?? 0
            let roi = parseROI(dict["roi"])
            startCapture(codec: codec, preset: preset, displayIdx: dIdx, roi: roi, inPlace: false)

        case "stop_stream":
            stopCapture()
            injector.releaseAll()
            #if canImport(ScreenCaptureKit)
            if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
                eng.setShowCursor(true)
            }
            #endif

        case "configure_stream":
            let codec = dict["codec"] as? String ?? activeCodec
            let preset = dict["preset"] as? String ?? activePreset
            let dIdx = dict["display_idx"] as? Int ?? activeDisplayIdx
            let roi: ROIRect? = dict.keys.contains("roi") ? parseROI(dict["roi"]) : activeROI
            startCapture(codec: codec, preset: preset, displayIdx: dIdx, roi: roi, inPlace: true)

        case "request_keyframe":
            #if canImport(ScreenCaptureKit)
            if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
                eng.requestKeyframe()
            }
            #endif

        case "control_granted":
            // Hide redundant captured cursor while Wingman uses 0ms local hardware cursor
            #if canImport(ScreenCaptureKit)
            if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
                eng.setShowCursor(false)
            }
            #endif

        case "control_revoked", "release_all_keys":
            injector.releaseAll()
            if type == "control_revoked" {
                #if canImport(ScreenCaptureKit)
                if #available(macOS 12.3, *), let eng = captureEngine as? MacScreenCaptureEngine {
                    eng.setShowCursor(true)
                }
                #endif
            }

        case "input":
            guard !viewOnly && !pausedByRunner && !displays.isEmpty else { return }
            let disp = displays[max(0, min(displays.count - 1, activeDisplayIdx))]
            injector.handleInput(dict, display: disp, roi: activeROI)

        case "clipboard_set":
            guard !viewOnly && !pausedByRunner else { return }
            let txt = dict["text"] as? String ?? ""
            let paste = dict["auto_paste"] as? Bool ?? false
            injector.setClipboard(txt, autoPaste: paste)

        case "clipboard_get":
            sendJSON(["type": "clipboard_data", "text": injector.getClipboard()])

        case "ghost_type":
            guard !viewOnly && !pausedByRunner else { return }
            let txt = dict["text"] as? String ?? ""
            let delayMs = dict["delay_ms"] as? Int ?? 24
            let strip = dict["strip_leading_indent"] as? Bool ?? false
            let smartIndent = dict["smart_indent"] as? Bool ?? true
            let humanJitter = dict["human_jitter"] as? Bool ?? true
            injector.ghostTypeText(txt, delayMs: delayMs, stripLeadingIndent: strip, smartIndent: smartIndent, humanJitter: humanJitter)

        default:
            break
        }
    }

    private func setupHotkeys() {
        gScreenAgent = self
        var eventType = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), screenHotkeyCallback, 1, &eventType, nil, nil)
        let mods = UInt32(controlKey | optionKey | shiftKey)
        let bindings: [(UInt32, UInt32)] = [
            (1, 1),  // Ctrl+Opt+Shift+S -> Pause / Resume
            (2, 40), // Ctrl+Opt+Shift+K -> Revoke Control
            (3, 12), // Ctrl+Opt+Shift+Q -> Quit Agent
        ]
        let sig: OSType = 0x44534850 // 'DSHP'
        for (id, keyCode) in bindings {
            var ref: EventHotKeyRef?
            if RegisterEventHotKey(keyCode, mods, EventHotKeyID(signature: sig, id: id), GetApplicationEventTarget(), 0, &ref) == noErr,
               let r = ref {
                registeredHotKeys.append(r)
            }
        }
    }

    func handleHotkey(id: UInt32) {
        switch id {
        case 1:
            pausedByRunner.toggle()
            if pausedByRunner {
                stopCapture()
                injector.releaseAll()
            }
            sendJSON(["type": "agent_state", "paused_by_runner": pausedByRunner, "streaming": !pausedByRunner])
        case 2:
            injector.releaseAll()
            sendJSON(["type": "runner_revoke_control"])
        case 3:
            quitAgent()
        default:
            break
        }
    }

    func quitAgent() {
        stopCapture()
        injector.releaseAll()
        for hk in registeredHotKeys { UnregisterEventHotKey(hk) }
        pingTimer?.invalidate()
        permissionPollTimer?.invalidate()
        parentWatchTimer?.invalidate()
        discoverer?.stop()
        wsTask?.cancel(with: .normalClosure, reason: nil)
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = ScreenAgentDelegate()
app.delegate = delegate
app.run()
