//! The local web server (`manage.py serve_desktop`): its port, its start, its health check and its stop.

use super::processes::terminate_child;
use super::{RuntimeSupervisor, StartupError};
use crate::config::DesktopSecrets;
use crate::last_port;
use serde::Deserialize;
use std::fs::OpenOptions;
use std::io::{BufRead, BufReader};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::process::Stdio;
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
pub struct ReadyLine {
    pub status: String,
    pub url: String,
    pub port: u16,
}

impl RuntimeSupervisor {
    /// The last port, when it is still free; otherwise 0 (any free port).
    pub(super) fn remembered_port(&self) -> u16 {
        let port = last_port::load(&self.config.data_dir);
        if port != 0 && !last_port::is_free(port) {
            self.append_log(&format!("Port {port} is used by another program; taking a free one."));
            return 0;
        }
        port
    }

    /// Start the server on `self.port`; if that fails (the port may have been taken meanwhile), on any free one.
    pub(super) fn start_django_on_any_port(&mut self, secrets: &DesktopSecrets) -> Result<ReadyLine, StartupError> {
        let first = self.start_django(secrets);
        match first {
            Err(e) if self.port != 0 => {
                self.append_log(&format!("{}; trying another port.", e.message));
                self.port = 0;
                self.start_django(secrets)
            }
            other => other,
        }
    }

    fn start_django(&mut self, secrets: &DesktopSecrets) -> Result<ReadyLine, StartupError> {
        self.append_log(&format!("Starting local Django server (manage.py serve_desktop --port {})...", self.port));
        let stderr_log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.config.logs_dir().join("django.log"))
            .map_err(|e| StartupError {
                message: format!("Could not open desktop log file: {e}"),
                releases_url: None,
            })?;

        let mut cmd = self.django_command(secrets);
        cmd.arg("manage.py")
            .arg("serve_desktop")
            .arg("--port")
            .arg(self.port.to_string())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(stderr_log));
        #[cfg(unix)]
        cmd.process_group(0);

        let mut child = cmd.spawn().map_err(|e| {
            self.append_log(&format!("Failed to spawn Django server: {e}"));
            StartupError {
                message: "Could not start the local Cortex Case server.".into(),
                releases_url: None,
            }
        })?;

        let stdout = child.stdout.take().ok_or_else(|| StartupError {
            message: "Local server did not expose a readiness stream.".into(),
            releases_url: None,
        })?;

        let mut reader = BufReader::new(stdout);
        let mut line = String::new();
        let deadline = Instant::now() + Duration::from_secs(30);

        loop {
            line.clear();
            match reader.read_line(&mut line) {
                Ok(0) => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(StartupError {
                        message: "The local server exited before becoming ready. Check logs for details.".into(),
                        releases_url: None,
                    });
                }
                Ok(_) => {
                    if let Ok(ready) = parse_ready_line(&line) {
                        self.append_log(&format!("Django ready on {}", ready.url));
                        self.port = ready.port;
                        if let Err(e) = last_port::save(&self.config.data_dir, ready.port) {
                            self.append_log(&format!("Could not remember the server's port: {e}"));
                        }
                        self.write_pid_file("django.pid", child.id());
                        self.django = Some(child);
                        return Ok(ready);
                    }
                }
                Err(e) => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(StartupError {
                        message: format!("Error reading server readiness line: {e}"),
                        releases_url: None,
                    });
                }
            }
            if Instant::now() > deadline {
                let _ = child.kill();
                let _ = child.wait();
                return Err(StartupError {
                    message: "Timed out waiting for the local server to start.".into(),
                    releases_url: None,
                });
            }
        }
    }

    pub(super) fn verify_health_live(&self, base_url: &str) -> Result<(), StartupError> {
        let url = format!("{}/api/health/live", base_url.trim_end_matches('/'));
        let deadline = Instant::now() + Duration::from_secs(15);
        while Instant::now() < deadline {
            if let Ok(resp) = ureq::get(&url).call() {
                if resp.status() == 200 {
                    self.append_log("Health check /api/health/live passed.");
                    return Ok(());
                }
            }
            std::thread::sleep(Duration::from_millis(200));
        }
        Err(StartupError {
            message: "The local server started but did not respond to health checks.".into(),
            releases_url: None,
        })
    }

    pub(super) fn stop_django(&mut self) {
        if let Some(mut django) = self.django.take() {
            self.append_log("Stopping local Django server...");
            terminate_child(&mut django);
            self.remove_pid_file("django.pid");
        }
    }
}

/// Parse the single JSON readiness line emitted by `manage.py serve_desktop`.
pub fn parse_ready_line(raw: &str) -> Result<ReadyLine, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("Empty readiness line".into());
    }
    let parsed: ReadyLine =
        serde_json::from_str(trimmed).map_err(|e| format!("Invalid readiness JSON: {e}"))?;
    if parsed.status != "ready" {
        return Err(format!("Unexpected readiness status: {}", parsed.status));
    }
    if !parsed.url.starts_with("http://127.0.0.1:") && !parsed.url.starts_with("http://localhost:") {
        return Err(format!("Refusing non-loopback server URL: {}", parsed.url));
    }
    if parsed.port == 0 {
        return Err("Server reported port 0".into());
    }
    Ok(parsed)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(unix)]
    use crate::config::{load_or_create_secrets, DesktopConfig};
    #[cfg(unix)]
    use std::fs;
    #[cfg(unix)]
    use tempfile::tempdir;

    #[test]
    fn parse_ready_line_accepts_valid_loopback_json() {
        let line = r#"{"status":"ready","url":"http://127.0.0.1:41234","port":41234}"#;
        let parsed = parse_ready_line(line).unwrap();
        assert_eq!(parsed.status, "ready");
        assert_eq!(parsed.url, "http://127.0.0.1:41234");
        assert_eq!(parsed.port, 41234);
    }

    #[test]
    fn parse_ready_line_rejects_non_loopback_and_malformed() {
        assert!(parse_ready_line("not json").is_err());
        assert!(parse_ready_line(r#"{"status":"ready","url":"https://evil.example","port":443}"#).is_err());
        assert!(parse_ready_line(r#"{"status":"starting","url":"http://127.0.0.1:8000","port":8000}"#).is_err());
        assert!(parse_ready_line(r#"{"status":"ready","url":"http://127.0.0.1:0","port":0}"#).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn the_server_keeps_its_port_and_moves_when_it_is_taken() {
        use std::net::TcpListener;
        let tmp = tempdir().unwrap();
        let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
        cfg.data_dir = tmp.path().to_owned();
        cfg.backend_dir = tmp.path().to_owned();
        cfg.python_bin = "/bin/sh".into();
        RuntimeSupervisor::prepare_directories(tmp.path()).unwrap();
        // A stand-in server: $3 is the port asked for; 0 gets 45999, and a port named in `refuse` fails as a bind would.
        fs::write(
            tmp.path().join("manage.py"),
            "p=$3; [ \"$p\" = \"$(cat refuse 2>/dev/null)\" ] && exit 1; [ \"$p\" = 0 ] && p=45999\n\
echo \"{\\\"status\\\":\\\"ready\\\",\\\"url\\\":\\\"http://127.0.0.1:$p\\\",\\\"port\\\":$p}\"\nexec /bin/sleep 60\n",
        )
        .unwrap();
        let secrets = load_or_create_secrets(tmp.path()).unwrap();
        // One app start: a new supervisor that knows only what the data folder says.
        let start = || {
            let mut sup = RuntimeSupervisor::new(cfg.clone());
            sup.port = sup.remembered_port();
            let port = sup.start_django_on_any_port(&secrets).unwrap().port;
            sup.stop_django();
            port
        };
        let free = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        assert_eq!(start(), 45999, "nothing remembered: any port");
        last_port::save(tmp.path(), free).unwrap();
        assert_eq!(start(), free);
        assert_eq!(start(), free, "the same address after a restart");

        fs::write(tmp.path().join("refuse"), free.to_string()).unwrap();
        assert_eq!(start(), 45999, "taken between the check and the start");
        assert_eq!(last_port::load(tmp.path()), 45999);

        last_port::save(tmp.path(), free).unwrap();
        fs::remove_file(tmp.path().join("refuse")).unwrap();
        let _other = TcpListener::bind(("127.0.0.1", free)).unwrap();
        assert_eq!(start(), 45999, "taken before the start");
    }
}
