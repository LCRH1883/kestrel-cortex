import AppKit
import LocalAuthentication
import UniformTypeIdentifiers
import WebKit

/// Backup, restore and password recovery. The page can ask for a task, and the user confirms it in a native panel.
@MainActor
final class WorkspaceMaintenance: NSObject, WKScriptMessageHandler, NSMenuItemValidation {
    private weak var window: NSWindow?
    private var runtime: LocalRuntime?
    private var origin: () -> URL? = { nil }
    private var busy: (String, String) -> Void = { _, _ in }
    private var done: (Bool) -> Void = { _ in }
    private var working = false

    func attach(to browser: WKWebView, window: NSWindow, runtime: LocalRuntime, origin: @escaping () -> URL?,
                busy: @escaping (String, String) -> Void, done: @escaping (Bool) -> Void) {
        self.window = window
        self.runtime = runtime
        self.origin = origin
        self.busy = busy
        self.done = done
        browser.configuration.userContentController.add(self, name: "workspace")
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool { !working && window?.attachedSheet == nil }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        // Archived pages are shown in frames and must never reach these tasks.
        guard message.frameInfo.isMainFrame, let base = origin(), !working, window?.attachedSheet == nil,
              message.frameInfo.securityOrigin.protocol == base.scheme,
              message.frameInfo.securityOrigin.host == base.host,
              message.frameInfo.securityOrigin.port == base.port else { return }
        switch message.body as? String {
        case "backup": backUp()
        case "restore": restore()
        case "password": resetPassword()
        case "import": transfer(nil)
        case let task? where task.hasPrefix("export:"):
            if let id = Int(task.dropFirst(7)), id > 0 { transfer(id) }
        default: break
        }
    }

    private func transfer(_ id: Int?) {
        guard let window else { return }
        let panel: NSSavePanel = id == nil ? NSOpenPanel() : NSSavePanel()
        if let id {
            panel.nameFieldStringValue = "Investigation-\(id).osinttransfer"
            panel.message = "Export investigation #\(id), including private evidence, for your own use. Set a separate password of at least 12 characters."
        } else {
            panel.message = "Choose a trusted OSINT transfer and enter its password. This adds a separate investigation."
            (panel as? NSOpenPanel)?.canChooseDirectories = false
            (panel as? NSOpenPanel)?.isAccessoryViewDisclosed = true
        }
        if let type = UTType(filenameExtension: "osinttransfer") { panel.allowedContentTypes = [type] }
        let fields = self.passwordFields(confirm: id != nil)
        panel.accessoryView = fields.view
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let file = panel.url else { return }
            let password = fields.first.stringValue
            guard (id == nil || password == fields.second.stringValue), password.count >= 12,
                  password.utf8.count <= 1024, !password.contains(where: \.isNewline) else {
                self.show("Check the password", "Use at least 12 characters. Repeat the same password when exporting.")
                return
            }
            self.run("Transferring investigation…", "Verifying preserved files.", "Transfer complete", reload: id == nil) {
                try await $0.transfer(file, investigation: id, password: password)
            }
        }
    }

    private func passwordFields(confirm: Bool) -> (view: NSView, first: NSSecureTextField, second: NSSecureTextField) {
        let first = NSSecureTextField(frame: NSRect(x: 0, y: confirm ? 32 : 0, width: 300, height: 24))
        let second = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
        first.placeholderString = "Password"
        second.placeholderString = "Repeat password"
        let fields = NSView(frame: NSRect(x: 0, y: 0, width: 300, height: confirm ? 56 : 24))
        fields.addSubview(first)
        if confirm {
            first.nextKeyView = second
            fields.addSubview(second)
        }
        return (fields, first, second)
    }

    @objc func backUp() {
        guard let window else { return }
        let panel = NSSavePanel()
        let day = DateFormatter()
        day.locale = Locale(identifier: "en_US_POSIX")
        day.dateFormat = "yyyy-MM-dd"
        panel.nameFieldStringValue = "OSINT backup \(day.string(from: Date())).osintbackup"
        panel.message = "Set a backup password of at least 12 characters. Keep it safe. It cannot be recovered."
        let (fields, password, confirmation) = passwordFields(confirm: true)
        panel.accessoryView = fields
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let target = panel.url else { return }
            let secret = password.stringValue
            guard secret == confirmation.stringValue, secret.count >= 12, secret.utf8.count <= 1024,
                  !secret.contains(where: \.isNewline) else {
                self.show("Backup not saved", "Enter matching passwords of at least 12 characters and up to 1024 bytes.")
                return
            }
            self.run("Backing up…", "Copying your investigations and checking the finished file.", "Backup saved", reload: false) {
                try await $0.backUp(to: target, password: secret)
            }
        }
    }

    @objc func restore() {
        guard let window else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.message = "Choose an OSINT backup."
        panel.prompt = "Choose"
        if let type = UTType(filenameExtension: "osintbackup") { panel.allowedContentTypes = [type] }
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let source = panel.url else { return }
            panel.orderOut(nil)
            let alert = NSAlert()
            alert.alertStyle = .warning
            alert.messageText = "Replace this workspace with the backup?"
            alert.informativeText = "All investigations and the account will be replaced by those in "
                + "“\(source.lastPathComponent)”. OSINT saves a copy of the current workspace first."
            let password = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
            password.placeholderString = "Backup password"
            alert.informativeText += " Leave the password blank for older unencrypted backups."
            alert.accessoryView = password
            alert.addButton(withTitle: "Restore")
            alert.addButton(withTitle: "Cancel")
            alert.beginSheetModal(for: window) { answer in
                guard answer == .alertFirstButtonReturn else { return }
                let secret = password.stringValue
                guard !secret.contains(where: \.isNewline), secret.utf8.count <= 1024 else {
                    self.show("Invalid password", "Use a single line of up to 1024 bytes.")
                    return
                }
                self.run("Restoring…", "Checking the backup and saving the current workspace first. Keep OSINT open.",
                         "Workspace restored") { try await $0.restore(from: source, password: secret) }
            }
        }
    }

    @objc func resetPassword() {
        // Anyone at an unlocked Mac could open this menu, so ask for the Mac owner first.
        let context = LAContext()
        var problem: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &problem) else {
            show("Couldn’t confirm it’s you", problem?.localizedDescription ?? "Set a password for this Mac and try again.")
            return
        }
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "set a new OSINT password") { allowed, _ in
            guard allowed else { return }
            Task { @MainActor in self.askForPassword() }
        }
    }

    private func askForPassword() {
        guard let window else { return }
        let first = NSSecureTextField(frame: NSRect(x: 0, y: 32, width: 260, height: 24))
        let second = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        first.placeholderString = "New password"
        second.placeholderString = "Repeat new password"
        first.nextKeyView = second
        let fields = NSView(frame: NSRect(x: 0, y: 0, width: 260, height: 56))
        fields.addSubview(first)
        fields.addSubview(second)
        let alert = NSAlert()
        alert.messageText = "Set a new OSINT password"
        alert.informativeText = "Use at least 8 characters. Your investigations stay as they are."
        alert.accessoryView = fields
        alert.addButton(withTitle: "Set Password")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = first
        alert.beginSheetModal(for: window) { answer in
            guard answer == .alertFirstButtonReturn else { return }
            let password = first.stringValue
            guard password == second.stringValue else {
                self.show("The passwords do not match", "Your password was not changed.")
                return
            }
            guard !password.contains(where: \.isNewline) else { return }
            self.run("Setting your password…", "", "Password changed") { try await $0.resetPassword(password) }
        }
    }

    private func run(_ heading: String, _ detail: String, _ finished: String,
                     reload: Bool = true, task: @escaping (LocalRuntime) async throws -> String) {
        guard let runtime, !working else { return }
        working = true
        busy(heading, detail)
        Task {
            do {
                let output = try await task(runtime)
                show(finished, output)
            } catch { show("That didn’t finish", error.localizedDescription) }
            working = false
            done(reload)
        }
    }

    private func show(_ heading: String, _ detail: String) {
        guard let window else { return }
        let alert = NSAlert()
        alert.messageText = heading
        alert.informativeText = String(detail.suffix(900)).trimmingCharacters(in: .whitespacesAndNewlines)
        alert.beginSheetModal(for: window)
    }
}
