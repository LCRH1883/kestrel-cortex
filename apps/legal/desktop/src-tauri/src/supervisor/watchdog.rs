//! The watchdog: notices what stopped, writes down how, and starts it again.

use super::postgres::{is_postgres_ready, pg_tool};
use super::processes::{describe_exit, stop_leftover_group};
use super::{PgJob, RuntimeSupervisor};
use crate::config::{load_or_create_secrets, DesktopSecrets};
use crate::launchd;
use std::path::Path;
use std::time::Duration;

/// How many watchdog restarts may fail in a row before the window shows the recovery screen (about 30 s).
pub const MAX_FAILED_HEALS: u32 = 3;

impl RuntimeSupervisor {
    /// The watchdog, called every few seconds while the app runs. Whatever stopped (the database, the local server,
    /// the background worker) is started again, and the log says what stopped and how ("[watchdog] …", shown in
    /// Settings → Diagnostics). Returns false once restarting has failed MAX_FAILED_HEALS times in a row: the
    /// window then shows the recovery screen.
    pub fn heal(&mut self) -> bool {
        if self.config.dev_url.is_some() || self.server_url.is_none() {
            return true;
        }
        // Start the worker only after the server's current address is known.
        let ok = self.heal_database() && self.heal_server() && self.heal_worker();
        if ok {
            self.heal_share(); // Its troubles are its own and never count here.
            self.failed_heals = 0;
        } else {
            self.failed_heals += 1;
        }
        self.failed_heals < MAX_FAILED_HEALS
    }

    fn secrets(&self) -> Option<DesktopSecrets> {
        match load_or_create_secrets(&self.config.data_dir) {
            Ok(s) => Some(s),
            Err(e) => {
                self.append_log(&format!("[watchdog] Could not read the desktop secrets: {e}"));
                None
            }
        }
    }

    fn heal_database(&mut self) -> bool {
        if !self.pg_started {
            return true;
        }
        let Some(pg_bin) = self.pg_bin_dir.clone() else {
            return true;
        };
        if let Some(job) = self.pg_job.clone() {
            if let Some(state) = launchd::print(&job.domain, &job.label) {
                return self.heal_database_job(&pg_bin, job, state);
            }
            self.pg_job = None;
        }
        let stopped = match self.postgres.as_mut() {
            Some(child) => match child.try_wait() {
                Ok(Some(status)) => Some(describe_exit(&status)),
                _ => None,
            },
            // A database this app found already running (not its child): ask it.
            None => {
                let pg_isready = pg_tool(&pg_bin, "pg_isready");
                if is_postgres_ready(&pg_isready, &self.config) {
                    None
                } else {
                    std::thread::sleep(Duration::from_secs(3));
                    (!is_postgres_ready(&pg_isready, &self.config)).then(|| "not answering".to_string())
                }
            }
        };
        let Some(how) = stopped else {
            return true;
        };
        self.postgres = None;
        self.remove_pid_file("postgres.pid");
        self.append_log(&format!("[watchdog] The database stopped ({how}); starting it again."));
        let Some(secrets) = self.secrets() else {
            return false;
        };
        match self.start_bundled_postgres(&pg_bin, &secrets) {
            Ok(()) => {
                self.append_log("[watchdog] The database is running again.");
                true
            }
            Err(e) => {
                self.append_log(&format!("[watchdog] Could not restart the database: {}", e.message));
                false
            }
        }
    }

    /// The database runs as a launchd job: launchd restarts it by itself. Note each restart in the log, with the
    /// system's record of who stopped it ("exited due to SIGKILL | sent by …").
    fn heal_database_job(&mut self, pg_bin: &Path, job: PgJob, state: launchd::JobState) -> bool {
        let pg_isready = pg_tool(pg_bin, "pg_isready");
        if state.runs > job.runs {
            let how = job
                .pid
                .and_then(|pid| launchd::exit_reason(&job.label, pid))
                .or(state.last_stop.clone())
                .unwrap_or_else(|| "stopped".into());
            self.append_log(&format!("[watchdog] The database stopped ({how}); launchd started it again."));
            match state.pid {
                Some(pid) => self.write_pid_file("postgres.pid", pid),
                None => self.remove_pid_file("postgres.pid"),
            }
            self.pg_job = Some(PgJob { runs: state.runs, pid: state.pid, ..job });
        }
        if is_postgres_ready(&pg_isready, &self.config) {
            return true;
        }
        // Starting up (crash recovery) or between launchd's retries: give it a moment before counting a failure.
        std::thread::sleep(Duration::from_secs(3));
        if is_postgres_ready(&pg_isready, &self.config) {
            self.append_log("[watchdog] The database is running again.");
            return true;
        }
        if self.failed_heals == 0 {
            let how = state.last_stop.unwrap_or_else(|| "not answering".into());
            self.append_log(&format!("[watchdog] The database is not answering ({how}); launchd keeps trying."));
        }
        false
    }

    fn heal_server(&mut self) -> bool {
        let how = match self.django.as_mut().map(|c| c.try_wait()) {
            Some(Ok(Some(status))) => describe_exit(&status),
            Some(_) => return true,
            None => "not running".to_string(),
        };
        if let Some(old) = self.django.take() {
            stop_leftover_group(old.id());
        }
        self.remove_pid_file("django.pid");
        self.append_log(&format!("[watchdog] The local server stopped ({how}); starting it again on port {}.", self.port));
        let Some(secrets) = self.secrets() else {
            return false;
        };
        // On another port, the window is sent there.
        let started = self.start_django_on_any_port(&secrets);
        match started.and_then(|ready| self.verify_health_live(&ready.url).map(|_| ready)) {
            Ok(ready) => {
                self.adopt_server_url(ready.url);
                self.append_log("[watchdog] The local server is running again.");
                true
            }
            Err(e) => {
                // A child that failed its health check must not count as live on the next poll.
                self.stop_django();
                self.append_log(&format!("[watchdog] Could not restart the local server: {}", e.message));
                false
            }
        }
    }

    fn adopt_server_url(&mut self, url: String) {
        if self.server_url.as_ref() != Some(&url) {
            // AGENT_MCP_URL is inherited at spawn. heal_worker will bind a new worker to this URL.
            self.stop_worker();
            self.server_url = Some(url);
        }
    }

    fn heal_worker(&mut self) -> bool {
        let how = match self.worker.as_mut().map(|c| c.try_wait()) {
            Some(Ok(Some(status))) => describe_exit(&status),
            Some(_) => return true,
            None => "not running".to_string(),
        };
        if let Some(old) = self.worker.take() {
            // The worker's helper processes outlive it when it is killed; stop them before starting a new one.
            stop_leftover_group(old.id());
        }
        self.remove_pid_file("worker.pid");
        self.append_log(&format!("[watchdog] The background worker stopped ({how}); starting it again."));
        let (Some(secrets), Some(url)) = (self.secrets(), self.server_url.clone()) else {
            return false;
        };
        match self.start_worker(&secrets, &url) {
            Ok(()) => true,
            Err(e) => {
                self.append_log(&format!("[watchdog] Could not restart the background worker: {}", e.message));
                false
            }
        }
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use crate::config::DesktopConfig;
    use std::fs;
    use std::time::Instant;
    use tempfile::tempdir;

    #[cfg(unix)]
    #[test]
    fn worker_tracks_changed_server_port_only() {
        let tmp = tempdir().unwrap();
        let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
        cfg.data_dir = tmp.path().to_owned();
        cfg.backend_dir = tmp.path().to_owned();
        cfg.python_bin = "/bin/sh".into();
        RuntimeSupervisor::prepare_directories(tmp.path()).unwrap();
        // A stand-in worker reports the address it inherited without running Django or a database.
        fs::write(
            tmp.path().join("manage.py"),
            "echo \"$AGENT_MCP_URL\" > worker-url\nexec /bin/sleep 60\n",
        )
        .unwrap();
        let mut sup = RuntimeSupervisor::new(cfg);
        let first = "http://127.0.0.1:4200";
        sup.adopt_server_url(first.into());
        assert!(sup.heal_worker());
        let pid = sup.worker.as_ref().unwrap().id();
        sup.adopt_server_url(first.into());
        assert!(sup.heal_worker());
        assert_eq!(sup.worker.as_ref().unwrap().id(), pid);
        sup.adopt_server_url("http://127.0.0.1:4300".into());
        assert!(sup.heal_worker());
        assert_ne!(sup.worker.as_ref().unwrap().id(), pid);
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            let url = fs::read_to_string(tmp.path().join("worker-url")).unwrap_or_default();
            if url.trim() == "http://127.0.0.1:4300/mcp" {
                break;
            }
            assert!(Instant::now() < deadline, "worker still using {url}");
            std::thread::sleep(Duration::from_millis(20));
        }
    }
}
