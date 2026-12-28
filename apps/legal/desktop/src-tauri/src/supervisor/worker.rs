//! The background worker (`manage.py qcluster`): its start and its stop.

use super::processes::terminate_child;
use super::{RuntimeSupervisor, StartupError};
use crate::config::DesktopSecrets;
use std::fs::OpenOptions;
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::process::Stdio;

impl RuntimeSupervisor {
    pub(super) fn start_worker(&mut self, secrets: &DesktopSecrets, base_url: &str) -> Result<(), StartupError> {
        self.append_log("Starting background worker (manage.py qcluster)...");
        let log_file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.config.logs_dir().join("worker.log"))
            .map_err(|e| StartupError {
                message: format!("Could not open worker log file: {e}"),
                releases_url: None,
            })?;
        let err_file = log_file.try_clone().map_err(|e| StartupError {
            message: format!("Could not clone worker log handle: {e}"),
            releases_url: None,
        })?;

        let mut cmd = self.django_command(secrets);
        cmd.env("AGENT_MCP_URL", format!("{}/mcp", base_url.trim_end_matches('/')))
            .arg("manage.py")
            .arg("qcluster")
            .stdout(Stdio::from(log_file))
            .stderr(Stdio::from(err_file));
        #[cfg(unix)]
        cmd.process_group(0);

        let child = cmd.spawn().map_err(|e| {
            self.append_log(&format!("Failed to start qcluster worker: {e}"));
            StartupError {
                message: "Could not start the background worker.".into(),
                releases_url: None,
            }
        })?;
        self.write_pid_file("worker.pid", child.id());
        self.worker = Some(child);
        Ok(())
    }

    pub(super) fn stop_worker(&mut self) {
        if let Some(mut worker) = self.worker.take() {
            self.append_log("Stopping background worker...");
            terminate_child(&mut worker);
            self.remove_pid_file("worker.pid");
        }
    }
}
