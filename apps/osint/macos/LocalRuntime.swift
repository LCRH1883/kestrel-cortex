import Foundation

struct RuntimeError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

actor LocalRuntime {
    func backUp(to file: URL, password: String) throws -> String {
        // The Save panel already asked before replacing an existing file.
        try command(installed(), "backup-encrypted", file.path, "--replace", input: password + "\n")
    }

    func restore(from file: URL, password: String) throws -> String {
        if password.isEmpty { return try command(installed(), "restore", file.path) }
        return try command(installed(), "restore-encrypted", file.path, input: password + "\n")
    }

    func transfer(_ file: URL, investigation: Int?, password: String) throws -> String {
        if let investigation {
            return try command(installed(), "export-investigation", file.path, String(investigation),
                               "--replace", input: password + "\n")
        }
        return try command(installed(), "import-investigation", file.path, input: password + "\n")
    }

    func resetPassword(_ password: String) throws -> String {
        try command(installed(), "reset-password", input: password + "\n")
    }

    private func installed() throws -> URL {
        guard let path = Bundle.main.object(forInfoDictionaryKey: "KSRuntimeDirectory") as? String,
              path.hasPrefix("/") else {
            throw RuntimeError(message: "The app has no installed runtime. Run the OSINT installer again.")
        }
        let helper = URL(fileURLWithPath: path, isDirectory: true).appendingPathComponent("osint")
        guard FileManager.default.isExecutableFile(atPath: helper.path) else {
            throw RuntimeError(message: "The OSINT runtime is missing at \(helper.path). Run its installer again.")
        }
        return helper
    }

    func connect() async throws -> URL {
        let helper = try installed()
        if let running = try? address(helper), await isReady(running) {
            return running
        }
        _ = try command(helper, "start")
        let started = try address(helper)
        guard await isReady(started) else {
            throw RuntimeError(message: "The local OSINT service did not report ready. Check Docker and try again.")
        }
        return started
    }

    private func address(_ helper: URL) throws -> URL {
        let output = try command(helper, "url")
        guard let last = output.split(separator: "\n").last,
              let url = URL(string: String(last)), url.scheme == "http",
              url.host == "127.0.0.1", let port = url.port, (1...65535).contains(port),
              url.path.isEmpty || url.path == "/", url.user == nil, url.password == nil,
              url.query == nil, url.fragment == nil else {
            throw RuntimeError(message: "The runtime returned an invalid local address.")
        }
        return url
    }

    private func isReady(_ base: URL) async -> Bool {
        struct Health: Decodable { let ok: Bool; let product: String }
        let session = URLSession(configuration: .ephemeral, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let request = URLRequest(url: base.appendingPathComponent("api/health/ready"),
                                 cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 4)
        guard let (data, response) = try? await session.data(for: request),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let health = try? JSONDecoder().decode(Health.self, from: data) else { return false }
        return health.ok && health.product == "osint"
    }

    private func command(_ executable: URL, _ arguments: String..., input: String? = nil) throws -> String {
        let process = Process()
        let pipe = Pipe()
        process.executableURL = executable
        process.arguments = arguments
        process.standardOutput = pipe
        process.standardError = pipe
        let entry = Pipe()
        process.standardInput = input == nil ? FileHandle.nullDevice : entry
        try process.run()
        if let input {
            try entry.fileHandleForWriting.write(contentsOf: Data(input.utf8))
            try entry.fileHandleForWriting.close()
        }
        let output = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            let details = String(output.suffix(800)).replacingOccurrences(of: "CommandError: ", with: "")
                .trimmingCharacters(in: .whitespacesAndNewlines)
            throw RuntimeError(message: details.isEmpty ? "The OSINT runtime did not respond. Check that Docker is running." : details)
        }
        return output
    }
}
