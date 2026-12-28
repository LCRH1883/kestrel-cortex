import AppKit
import WebKit

@MainActor
final class WorkspaceApp: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    private let title = "Kestrel Cortex OSINT"
    private let runtime = LocalRuntime()
    private let browser = WKWebView()
    private let maintenance = WorkspaceMaintenance()
    private let downloads = WorkspaceDownloads()
    private var window: NSWindow!
    private var origin: URL?
    private var connecting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        makeMenu()
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 800),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = title
        window.minSize = NSSize(width: 660, height: 440)
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("InvestigationWorkspace")
        browser.navigationDelegate = self
        browser.uiDelegate = self
        downloads.window = window
        maintenance.attach(to: browser, window: window, runtime: runtime,
                           origin: { [weak self] in self?.origin },
                           busy: { [weak self] in self?.showStatus($0, detail: $1) },
                           done: { [weak self] in self?.reopen(reload: $0) })
        browser.allowsBackForwardNavigationGestures = true
        browser.configuration.preferences.isElementFullscreenEnabled = true  // for videos
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        connect()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    @objc private func connect() {
        guard !connecting else { return }
        connecting = true
        showStatus("Opening your workspace…", detail: "Connecting to the local OSINT service.")
        Task {
            defer { connecting = false }
            do {
                let base = try await runtime.connect()
                origin = base
                window.contentView = browser
                browser.load(URLRequest(url: base))
            } catch {
                origin = nil
                showStatus("Couldn’t open the workspace", detail: error.localizedDescription, allowRetry: true)
            }
        }
    }

    private func reopen(reload: Bool) {
        if reload || origin == nil { connect() } else { window.contentView = browser }
    }

    private func showStatus(_ heading: String, detail: String, allowRetry: Bool = false) {
        let container = NSView()
        let label = NSTextField(labelWithString: heading)
        label.font = .boldSystemFont(ofSize: 22)
        let note = NSTextField(wrappingLabelWithString: detail)
        note.alignment = .center
        note.textColor = .secondaryLabelColor
        note.isSelectable = true
        let stack = NSStackView(views: [label, note])
        stack.orientation = .vertical
        stack.spacing = 14
        if allowRetry {
            stack.addArrangedSubview(NSButton(title: "Try again", target: self, action: #selector(connect)))
        } else {
            let progress = NSProgressIndicator()
            progress.style = .spinning
            progress.controlSize = .small
            progress.startAnimation(nil)
            stack.addArrangedSubview(progress)
        }
        container.addSubview(stack)
        stack.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: container.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            stack.widthAnchor.constraint(equalTo: container.widthAnchor, multiplier: 0.75),
            note.widthAnchor.constraint(lessThanOrEqualTo: stack.widthAnchor),
        ])
        window.contentView = container
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let target = action.request.url, let origin else { decisionHandler(.cancel); return }
        if target.scheme == origin.scheme, target.host == origin.host, target.port == origin.port,
           target.user == nil, target.password == nil {
            if action.shouldPerformDownload {
                decisionHandler(isDownloadURL(target) ? .download : .cancel)
            } else if action.targetFrame == nil {
                decisionHandler(.cancel)
                if action.navigationType == .linkActivated { webView.load(action.request) }
            } else {
                decisionHandler(.allow)
            }
            return
        }
        decisionHandler(.cancel)
        guard action.navigationType == .linkActivated, action.sourceFrame.isMainFrame,
              let scheme = target.scheme?.lowercased(), ["https", "http"].contains(scheme),
              target.host != nil, target.user == nil, target.password == nil else { return }
        NSWorkspace.shared.open(target)
    }

    private func isDownloadURL(_ url: URL?) -> Bool {
        guard let url, let origin else { return false }
        return url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
            && url.user == nil && url.password == nil
            && (url.path.hasPrefix("/api/investigations/") || url.path == "/api/browser-capture/helper.zip")
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let http = response.response as? HTTPURLResponse,
           http.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") == true {
            decisionHandler(isDownloadURL(http.url) && http.statusCode == 200 ? .download : .cancel)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = downloads
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = downloads
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard frame.isMainFrame, let origin, frame.securityOrigin.protocol == origin.scheme,
              frame.securityOrigin.host == origin.host, frame.securityOrigin.port == origin.port else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = !parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled {
            showStatus("Couldn’t load the workspace", detail: error.localizedDescription, allowRetry: true)
        }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        showStatus("The workspace window stopped", detail: "Reconnect to reopen your saved investigation.", allowRetry: true)
    }

    private func makeMenu() {
        let menu = NSMenu()
        let app = NSMenu()
        app.addItem(withTitle: "Quit \(title)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let file = NSMenu(title: "File")
        for (title, action) in [("Back Up…", #selector(WorkspaceMaintenance.backUp)),
                                ("Restore a Backup…", #selector(WorkspaceMaintenance.restore)),
                                ("Reset Password…", #selector(WorkspaceMaintenance.resetPassword))] {
            file.addItem(withTitle: title, action: action, keyEquivalent: "").target = maintenance
        }
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        for child in [app, file, edit, windowMenu] {
            let item = NSMenuItem()
            item.submenu = child
            menu.addItem(item)
        }
        NSApp.mainMenu = menu
        NSApp.windowsMenu = windowMenu
    }
}

@main
enum Application {
    @MainActor static func main() {
        let app = NSApplication.shared
        let delegate = WorkspaceApp()
        app.setActivationPolicy(.regular)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
