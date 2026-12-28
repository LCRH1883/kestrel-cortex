import AppKit
import WebKit

/// Keep an in-progress transfer away from the file selected in the Save panel.
@MainActor
final class WorkspaceDownloads: NSObject, WKDownloadDelegate {
    weak var window: NSWindow?

    private struct Transfer {
        let stage: URL
        let target: URL
        let replace: Bool
        var partial: URL { stage.appendingPathComponent("download") }
    }
    private var transfers: [ObjectIdentifier: Transfer] = [:]

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        guard let window, let http = response as? HTTPURLResponse, http.statusCode == 200,
              http.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") == true,
              http.url == download.originalRequest?.url else {
            completionHandler(nil)
            showError("The file is unavailable. Refresh the workspace and check its source permissions.")
            return
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        panel.canCreateDirectories = true
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let target = panel.url else { completionHandler(nil); return }
            do {
                let stage = try FileManager.default.url(for: .itemReplacementDirectory,
                    in: .userDomainMask, appropriateFor: target, create: true)
                let transfer = Transfer(stage: stage, target: target, replace: FileManager.default.fileExists(atPath: target.path))
                self.transfers[ObjectIdentifier(download)] = transfer
                completionHandler(transfer.partial)
            } catch {
                completionHandler(nil)
                self.showError(error.localizedDescription)
            }
        }
    }

    func download(_ download: WKDownload, willPerformHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest, decisionHandler: @escaping (WKDownload.RedirectPolicy) -> Void) {
        decisionHandler(.cancel)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let transfer = transfers.removeValue(forKey: ObjectIdentifier(download)) else { return }
        defer { try? FileManager.default.removeItem(at: transfer.stage) }
        do {
            if transfer.replace {
                _ = try FileManager.default.replaceItemAt(transfer.target, withItemAt: transfer.partial)
            } else {
                try FileManager.default.moveItem(at: transfer.partial, to: transfer.target)
            }
        } catch { showError(error.localizedDescription) }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if let transfer = transfers.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: transfer.stage)
            showError(error.localizedDescription)
        }
    }

    private func showError(_ detail: String) {
        guard let window else { return }
        let alert = NSAlert()
        alert.messageText = "Couldn’t save the file"
        alert.informativeText = detail
        alert.beginSheetModal(for: window)
    }
}
