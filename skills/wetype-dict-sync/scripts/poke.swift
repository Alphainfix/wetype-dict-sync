// Wakes the current input method once: opens a text input context so the input method gets an "activate" call,
// which makes a freshly started WeType engine create an input session (and run its sync check).
//   poke quiet   - no window, no focus change: just activates a text input context in this process
//   poke window  - small window that takes keyboard focus for a moment, then gives it back
//   poke source  - only prints which keyboard input source is selected right now
import AppKit
import Carbon

/// The view that holds keyboard focus while the window is up. It keeps nothing: text and marked text that the
/// input method sends in that moment (keys typed just then) are dropped.
final class Sink: NSView, NSTextInputClient {
    override var acceptsFirstResponder: Bool { true }
    func insertText(_ string: Any, replacementRange: NSRange) {}
    func setMarkedText(_ string: Any, selectedRange: NSRange, replacementRange: NSRange) {}
    func unmarkText() {}
    func selectedRange() -> NSRange { NSRange(location: 0, length: 0) }
    func markedRange() -> NSRange { NSRange(location: NSNotFound, length: 0) }
    func hasMarkedText() -> Bool { false }
    func attributedSubstring(forProposedRange range: NSRange, actualRange: NSRangePointer?) -> NSAttributedString? { nil }
    func validAttributesForMarkedText() -> [NSAttributedString.Key] { [] }
    func firstRect(forCharacterRange range: NSRange, actualRange: NSRangePointer?) -> NSRect { .zero }
    func characterIndex(for point: NSPoint) -> Int { 0 }
}

final class KeyWindow: NSWindow {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }
}

func current() -> String {
    let s = TISCopyCurrentKeyboardInputSource().takeRetainedValue()
    guard let p = TISGetInputSourceProperty(s, kTISPropertyInputSourceID) else { return "?" }
    return Unmanaged<CFString>.fromOpaque(p).takeUnretainedValue() as String
}

/// Runs the application's event loop for a while (activation and key-window changes only arrive this way).
func pump(_ seconds: Double, until done: (() -> Bool)? = nil) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end {
        if let e = NSApp.nextEvent(matching: .any, until: Date().addingTimeInterval(0.03), inMode: .default, dequeue: true) {
            NSApp.sendEvent(e)
        }
        if let done = done, done() { return }
    }
}

let mode = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "quiet"
let hold = Double(CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : "1.2") ?? 1.2
print("mode", mode, "| current source", current())
if mode == "source" {
    exit(0)
}
let app = NSApplication.shared
if mode == "window" {
    app.setActivationPolicy(.accessory)
    let win = KeyWindow(contentRect: NSRect(x: 0, y: 0, width: 4, height: 4), styleMask: [.borderless], backing: .buffered, defer: false)
    win.alphaValue = 0.02
    win.level = .floating
    let v = Sink(frame: NSRect(x: 0, y: 0, width: 4, height: 4))
    win.contentView = v
    let prior = NSWorkspace.shared.frontmostApplication
    app.finishLaunching()
    app.activate(ignoringOtherApps: true)
    win.makeKeyAndOrderFront(nil)
    win.makeFirstResponder(v)
    pump(1.5, until: { app.isActive && win.isKeyWindow })
    print("key window", win.isKeyWindow, "| app active", app.isActive, "| first responder is sink", win.firstResponder === v)
    pump(hold)
    win.orderOut(nil)
    prior?.activate(options: [])
    pump(0.25)
} else {
    app.setActivationPolicy(.prohibited)
    let v = Sink(frame: NSRect(x: 0, y: 0, width: 4, height: 4))
    let ctx = NSTextInputContext(client: v)
    ctx.activate()
    RunLoop.current.run(until: Date().addingTimeInterval(hold))
    ctx.deactivate()
    RunLoop.current.run(until: Date().addingTimeInterval(0.1))
}
print("done")
