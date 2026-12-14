import SwiftUI
import AppKit

@main struct CortexUpdater: App {
    var body: some Scene {
        Window("Cortex Case Updater", id: "updater") {
            Dashboard()
        }
        .windowResizability(.contentSize)
    }
}

private struct Release: Decodable {
    let status, sha, target, ci: String
    let available: Bool?

    static func checked(at url: URL) -> Release? {
        guard let data = try? Data(contentsOf: url),
              let result = try? JSONDecoder().decode(Release.self, from: data),
              result.status == "done", result.available == true, result.ci == "success",
              result.sha.range(of: "^[a-f0-9]{40}$", options: .regularExpression) != nil else { return nil }
        return result
    }
}

struct Dashboard: View {
    @State private var busy = false
    @State private var release: Release?
    @State private var confirmUpdate = false
    @State private var confirmRestart = false
    @State private var messages = ""
    @State private var failed = false
    private let root = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Cortex Case Updater")

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(nsImage: NSWorkspace.shared.icon(forFile: "/Applications/Cortex Case.app"))
                    .resizable().frame(width: 54, height: 54)
                VStack(alignment: .leading, spacing: 4) {
                    Text("Cortex Case").font(.title.bold())
                    Text("Desktop and TrueNAS updates").foregroundStyle(.secondary)
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
            }
            ScrollViewReader { proxy in
                ScrollView {
                    Text(messages).font(.system(size: 13)).lineSpacing(5)
                        .foregroundStyle(failed ? Color.orange : Color.primary)
                        .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                    Color.clear.frame(height: 1).id("end")
                }.onChange(of: messages) { _, _ in proxy.scrollTo("end", anchor: .bottom) }
            }.padding(14).frame(height: 182)
                .background(.background, in: RoundedRectangle(cornerRadius: 10))
            HStack {
                Button("Check for Updates") { start("check") }
                Spacer()
                Button("Update Everything") { confirmUpdate = true }
                    .disabled(release == nil)
                    .buttonStyle(.borderedProminent)
            }.controlSize(.large).disabled(busy)
            Divider()
            HStack {
                Button("Create Backup") { start("backup") }.disabled(busy)
                Button("Restart Server") { confirmRestart = true }.disabled(busy)
                Spacer()
                Button("View Update Logs") {
                    NSWorkspace.shared.open(root.appendingPathComponent("history.log"))
                }
            }
        }
        .frame(width: 490).padding(24)
        .onAppear { if messages.isEmpty { start("check") } }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            if !busy && !confirmUpdate && !confirmRestart { start("check") }
        }
        .alert("Restart Cortex Case on TrueNAS?", isPresented: $confirmRestart) {
            Button("Cancel", role: .cancel) {}
            Button("Restart Server") { start("restart") }
        } message: {
            Text("Save changes and finish imports. The server will be briefly unavailable.")
        }
        .alert("Install \(release?.target ?? "") on both systems?", isPresented: $confirmUpdate,
               presenting: release) { checked in
            Button("Cancel", role: .cancel) {}
            Button("Update Everything") { start("update", revision: checked.sha) }
        } message: { _ in
            Text("Save your work and finish imports first. The server will be briefly unavailable. Keep this Mac awake until verification finishes.")
        }
    }

    private func start(_ action: String, revision: String? = nil) {
        guard !busy, ["check","backup","update","restart"].contains(action) else { return }
        guard action != "update" || revision != nil else { return }
        busy = true
        release = nil
        failed = false
        messages = ["check":"Checking both installations…", "backup":"Creating verified backups…",
                    "update":"Checking the release and preparing both installations…", "restart":"Restarting TrueNAS services…"][action]!
        let dir = root
        DispatchQueue.global(qos: .userInitiated).async {
            let process = Process()
            let pipe = Pipe()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/caffeinate")
            let receipt = dir.appendingPathComponent("recovery.json")
            var arguments = [action]
            if action == "check" {
                try? FileManager.default.removeItem(at: receipt)
                arguments = ["--recovery-check"]
            } else if let revision {
                arguments = ["--panel", "update", revision]
            }
            process.arguments = ["-i", dir.appendingPathComponent("operate").path] + arguments
            process.standardOutput = pipe
            process.standardError = FileHandle.nullDevice
            do {
                try process.run()
                while true {
                    let data = pipe.fileHandleForReading.availableData
                    if data.isEmpty { break }
                    let text = String(decoding: data, as: UTF8.self)
                    DispatchQueue.main.async { messages += "\n" + text.trimmingCharacters(in: .newlines) }
                }
                process.waitUntilExit()
                let error = process.terminationStatus != 0
                let checked = action == "check" && !error ? Release.checked(at: receipt) : nil
                DispatchQueue.main.async {
                    release = checked
                    busy = false
                    failed = error
                    if error && !messages.contains("\n") {
                        messages += "\nCould not complete the operation. Check the update log."
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    messages = "Could not launch the updater. Check the local installation."
                    failed = true
                    busy = false
                }
            }
        }
    }
}
