//! The desktop app's own services: the database, the local server and the background worker. This file starts and stops
//! them in order; each part's work is in its own file under `supervisor/`.

use crate::config::{ensure_private_dir, load_or_create_secrets, DesktopConfig};
use crate::{launchd, plain_path};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Child;
use std::time::{Duration, Instant};

mod django_command;
mod postgres;
mod processes;
mod restore;
mod server;
mod share;
mod upgrade;
mod watchdog;
mod worker;

pub use postgres::{pg_hba_text, pg_isready_args};
pub use processes::describe_exit;
pub use restore::{RestoreOutcome, RestoreRequest, RestoreState};
pub use server::{parse_ready_line, ReadyLine};
pub use upgrade::{classify_restore_exit, classify_upgrade_exit, UpgradeOutcome};
pub use watchdog::MAX_FAILED_HEALS;
#[cfg(unix)]
pub(crate) use processes::background_command;

use postgres::{pg_command, pg_tool};
use processes::terminate_child;

const REQUIRED_SUBDIRS: &[&str] = &[
    "vault",
    "vault/tmp",
    "backups",
    "agent-data",
    "restore-points",
    "logs",
    "db",
];

#[derive(Debug, Clone)]
pub struct StartupError {
    pub message: String,
    pub releases_url: Option<String>,
}

#[derive(Debug, Clone)]
struct PgJob {
    domain: String,
    label: String,
    /// launchd's start count and process when last seen: a higher count means launchd restarted it.
    runs: u32,
    pid: Option<u32>,
}

pub struct RuntimeSupervisor {
    config: DesktopConfig,
    worker: Option<Child>,
    django: Option<Child>,
    /// The database when this app started it: its own child, so the watchdog sees the moment it stops.
    postgres: Option<Child>,
    pg_started: bool,
    /// On macOS: the launchd job that runs the database (it restarts it and logs who stopped it).
    pg_job: Option<PgJob>,
    /// The local server's port, kept across restarts so open windows keep working.
    port: u16,
    /// Restarts that failed in a row; at MAX_FAILED_HEALS the window shows the recovery screen.
    failed_heals: u32,
    pg_bin_dir: Option<PathBuf>,
    pg_data_dir: PathBuf,
    server_url: Option<String>,
    /// The second server, for other computers on the network.
    share: share::Share,
    /// The last `manage.py upgrade` exited 6: the recovery screen may offer `upgrade --restore-pending`.
    restore_available: bool,
}

impl RuntimeSupervisor {
    pub fn new(mut config: DesktopConfig) -> Self {
        for dir in [&mut config.pg_bin_dir, &mut config.tools_dir].into_iter().flatten() {
            *dir = plain_path::plain(dir);
        }
        let pg_data_dir = config.db_dir();
        let pg_bin_dir = config.pg_bin_dir.clone();
        let share = share::Share::new(crate::network::Host::new(&config.data_dir));
        Self {
            config,
            worker: None,
            django: None,
            postgres: None,
            pg_started: false,
            pg_job: None,
            port: 0,
            failed_heals: 0,
            pg_bin_dir,
            pg_data_dir,
            server_url: None,
            share,
            restore_available: false,
        }
    }

    /// True after an upgrade failed with exit 6 and before a restore settled it.
    pub fn restore_available(&self) -> bool {
        self.restore_available
    }

    pub fn server_url(&self) -> Option<&str> {
        self.server_url.as_deref()
    }

    /// Ensure all required data subdirectories exist with `0700` permissions on Unix.
    pub fn prepare_directories(data_dir: &Path) -> Result<(), String> {
        ensure_private_dir(data_dir)?;
        for sub in REQUIRED_SUBDIRS {
            ensure_private_dir(&data_dir.join(sub))?;
        }
        Ok(())
    }

    /// Start the desktop runtime (or attach directly to `CASEORG_DESKTOP_DEV_URL` in dev override mode).
    pub fn start(&mut self) -> Result<String, StartupError> {
        Self::prepare_directories(&self.config.data_dir).map_err(|e| StartupError {
            message: format!("Could not prepare local data folder: {e}"),
            releases_url: None,
        })?;

        if let Some(dev_url) = self.config.dev_url.clone() {
            self.append_log(&format!("Dev override active; using {dev_url}"));
            self.server_url = Some(dev_url.clone());
            return Ok(dev_url);
        }

        let secrets = load_or_create_secrets(&self.config.data_dir).map_err(|e| StartupError {
            message: format!("Could not initialize local desktop secrets: {e}"),
            releases_url: None,
        })?;

        self.cleanup_stale_processes();

        if let Some(pg_bin) = self.pg_bin_dir.clone() {
            self.start_bundled_postgres(&pg_bin, &secrets)?;
        }

        self.run_database_upgrade(&secrets)?;
        if self.port == 0 {
            self.port = self.remembered_port();
        }
        let ready = self.start_django_on_any_port(&secrets)?;
        self.verify_health_live(&ready.url)?;
        self.start_worker(&secrets, &ready.url)?;

        self.server_url = Some(ready.url.clone());
        self.start_share();
        Ok(ready.url)
    }

    /// The recovery button: stop everything and start it again. Returns the server address.
    pub fn restart_all(&mut self) -> Result<String, StartupError> {
        self.append_log("[watchdog] Restarting all services (asked from the window).");
        self.stop();
        self.failed_heals = 0;
        self.start()
    }

    /// Cleanly stop worker -> Django -> bundled PostgreSQL so no orphan processes remain.
    pub fn stop(&mut self) {
        self.server_url = None;
        self.stop_share();
        self.stop_worker();
        self.stop_django();
        if self.pg_started {
            if let Some(pg_bin) = &self.pg_bin_dir {
                self.append_log("Stopping bundled PostgreSQL...");
                let pg_ctl = pg_tool(pg_bin, "pg_ctl");
                let _ = pg_command(&pg_ctl)
                    .arg("-D")
                    .arg(&self.pg_data_dir)
                    .arg("-m")
                    .arg("fast")
                    .arg("-w")
                    .arg("stop")
                    .output();
            }
            if let Some(job) = self.pg_job.take() {
                // Shut down cleanly above (exit 0, so launchd leaves it stopped); now remove the job itself.
                launchd::bootout(&job.domain, &job.label);
                let _ = fs::remove_file(self.config.data_dir.join("postgres-job.plist"));
                self.remove_pid_file("postgres.pid");
            }
            if let Some(mut pg) = self.postgres.take() {
                let deadline = Instant::now() + Duration::from_secs(10);
                while Instant::now() < deadline {
                    if let Ok(Some(_)) = pg.try_wait() {
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
                terminate_child(&mut pg);
                self.remove_pid_file("postgres.pid");
            }
            self.pg_started = false;
        }
    }

    fn append_log(&self, line: &str) {
        let log_path = self.config.logs_dir().join("desktop.log");
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(log_path) {
            let stamp = chrono::Utc::now().to_rfc3339();
            let _ = writeln!(f, "[{stamp}] {line}");
        }
    }
}

impl Drop for RuntimeSupervisor {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn prepare_directories_creates_required_private_folders() {
        let tmp = tempdir().unwrap();
        RuntimeSupervisor::prepare_directories(tmp.path()).unwrap();
        for sub in REQUIRED_SUBDIRS {
            let p = tmp.path().join(sub);
            assert!(p.is_dir(), "expected {} to exist", p.display());
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let mode = fs::metadata(&p).unwrap().permissions().mode() & 0o777;
                assert_eq!(mode, 0o700);
            }
        }
    }
}
