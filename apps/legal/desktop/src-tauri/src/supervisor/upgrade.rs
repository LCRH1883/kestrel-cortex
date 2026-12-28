//! The database upgrade before each start, the backup before an update, and putting back an unfinished upgrade.

use super::{restore, RuntimeSupervisor, StartupError};
use crate::config::{load_or_create_secrets, DesktopSecrets, RELEASES_URL};

/// `manage.py upgrade` found a restore of a backup that did not finish and could not put it right.
const RESTORE_UNFINISHED: i32 = 7;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UpgradeOutcome {
    Ok,
    NewerDatabase { message: String },
    Failed { code: i32, message: String },
}

impl RuntimeSupervisor {
    /// Only on an explicit user action from the recovery screen, never automatically: start the bundled
    /// database, run `manage.py upgrade --restore-pending`, stop the database again and describe the result.
    /// The user then chooses Restart.
    pub fn restore_pending_upgrade(&mut self) -> Result<String, StartupError> {
        if self.config.dev_url.is_some() {
            return Err(StartupError {
                message: "Restoring is not available in development mode.".into(),
                releases_url: None,
            });
        }
        Self::prepare_directories(&self.config.data_dir).map_err(|e| StartupError {
            message: format!("Could not prepare local data folder: {e}"),
            releases_url: None,
        })?;
        let secrets = load_or_create_secrets(&self.config.data_dir).map_err(|e| StartupError {
            message: format!("Could not initialize local desktop secrets: {e}"),
            releases_url: None,
        })?;
        self.stop();
        self.cleanup_stale_processes();
        if let Some(pg_bin) = self.pg_bin_dir.clone() {
            self.start_bundled_postgres(&pg_bin, &secrets)?;
        }
        self.append_log("Restoring the database from the unfinished upgrade (asked from the window)...");
        let output = self
            .django_command(&secrets)
            .args(["manage.py", "upgrade", "--restore-pending"])
            .output();
        self.stop();
        let output = output.map_err(|e| {
            self.append_log(&format!("Failed to execute manage.py upgrade --restore-pending: {e}"));
            StartupError {
                message: "Could not run the restore. Nothing was changed.".into(),
                releases_url: None,
            }
        })?;
        let code = output.status.code().unwrap_or(1);
        for (name, text) in [("stdout", &output.stdout), ("stderr", &output.stderr)] {
            let text = String::from_utf8_lossy(text);
            if !text.trim().is_empty() {
                self.append_log(&format!("restore {name}: {}", text.trim()));
            }
        }
        let retained = crate::desktop_updates::retained_previous_bundle(&self.config.data_dir);
        let outcome = classify_restore_exit(code).map(|message| match (code, retained) {
            (2, Some(path)) => format!(
                "{message} The previous version was kept at {}. Quit Cortex Case and open that copy \
to keep working.",
                path.display()
            ),
            _ => message,
        });
        if matches!(code, 2 | 4 | 5) {
            self.restore_available = false;
        }
        outcome.map_err(|message| StartupError {
            message,
            releases_url: Some(RELEASES_URL.into()),
        })
    }

    pub fn backup_for_update(&self) -> Result<(), String> {
        let secrets = load_or_create_secrets(&self.config.data_dir)
            .map_err(|_| "Could not start backup. Nothing was installed.")?;
        let output = self.django_command(&secrets).args(["manage.py", "backup"]).output();
        if !output.is_ok_and(|result| result.status.success()) {
            return Err("Backup failed. Check free space before trying again. Nothing was installed.".into());
        }
        Ok(())
    }

    pub(super) fn run_database_upgrade(&mut self, secrets: &DesktopSecrets) -> Result<(), StartupError> {
        self.append_log("Running manage.py upgrade before server startup...");
        let mut cmd = self.django_command(secrets);
        cmd.arg("manage.py").arg("upgrade");

        let output = cmd.output().map_err(|e| {
            self.append_log(&format!("Failed to execute manage.py upgrade: {e}"));
            StartupError {
                message: "Could not run the database upgrade check.".into(),
                releases_url: Some(RELEASES_URL.into()),
            }
        })?;

        let code = output.status.code().unwrap_or(1);
        self.restore_available = code == 6;
        let stdout = String::from_utf8_lossy(&output.stdout);
        let stderr = String::from_utf8_lossy(&output.stderr);
        if !stdout.trim().is_empty() {
            self.append_log(&format!("upgrade stdout: {}", stdout.trim()));
        }
        if !stderr.trim().is_empty() {
            self.append_log(&format!("upgrade stderr: {}", stderr.trim()));
        }

        if code == RESTORE_UNFINISHED {
            return Err(restore::unfinished_restore());
        }
        match classify_upgrade_exit(code) {
            UpgradeOutcome::Ok => Ok(()),
            UpgradeOutcome::NewerDatabase { message } => Err(StartupError {
                message,
                releases_url: Some(RELEASES_URL.into()),
            }),
            UpgradeOutcome::Failed { message, .. } => Err(StartupError {
                message,
                releases_url: Some(RELEASES_URL.into()),
            }),
        }
    }
}

/// Classify `manage.py upgrade` exit codes into plain-language outcomes.
pub fn classify_upgrade_exit(code: i32) -> UpgradeOutcome {
    match code {
        0 => UpgradeOutcome::Ok,
        3 => UpgradeOutcome::NewerDatabase {
            message: "This database was used by a newer version. Install the latest version.".into(),
        },
        other => UpgradeOutcome::Failed {
            code: other,
            message: "Database upgrade failed. Keep the app closed and preserve the logs and backups for review.".into(),
        },
    }
}

/// Plain-language result of `manage.py upgrade --restore-pending`: Ok for 2 (restored) and 4 (nothing to
/// restore), Err otherwise (5: the restore point is unusable and the database was left as it is).
pub fn classify_restore_exit(code: i32) -> Result<String, String> {
    match code {
        2 => Ok("Your data was restored to how it was before the update. Nothing was lost. This version \
could not upgrade it: install the previous version from GitHub Releases or wait for a fixed update, and \
save a support file. Restart Cortex Case will try the upgrade again."
            .into()),
        4 => Ok("There was no unfinished upgrade to restore. Nothing was changed.".into()),
        5 => Err("The restore point could not be used, so your database was left exactly as it is. Keep \
Cortex Case closed, save a support file and keep the data folder; nothing has been deleted."
            .into()),
        other => Err(format!(
            "The restore did not finish (exit {other}). Keep Cortex Case closed and save a support file."
        )),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::DesktopConfig;
    use tempfile::tempdir;

    #[test]
    fn classify_upgrade_exit_maps_exit_codes_cleanly() {
        assert_eq!(classify_upgrade_exit(0), UpgradeOutcome::Ok);
        assert_eq!(
            classify_upgrade_exit(3),
            UpgradeOutcome::NewerDatabase {
                message: "This database was used by a newer version. Install the latest version.".into()
            }
        );
        for code in [2, 5, 6] {
            assert_eq!(
                classify_upgrade_exit(code),
                UpgradeOutcome::Failed {
                    code,
                    message: "Database upgrade failed. Keep the app closed and preserve the logs and backups for review.".into()
                }
            );
        }
    }

    #[test]
    fn classify_restore_exit_reports_restored_nothing_and_unusable() {
        assert!(classify_restore_exit(2).unwrap().contains("restored to how it was before the update"));
        assert!(classify_restore_exit(4).unwrap().contains("no unfinished upgrade"));
        assert!(classify_restore_exit(5).unwrap_err().contains("left exactly as it is"));
        assert!(classify_restore_exit(1).unwrap_err().contains("exit 1"));
    }

    #[test]
    fn restore_is_offered_only_after_a_failed_upgrade_and_not_in_dev_mode() {
        let dir = tempdir().unwrap();
        let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
        cfg.data_dir = dir.path().join("data");
        cfg.dev_url = Some("http://127.0.0.1:4242".into());
        let mut sup = RuntimeSupervisor::new(cfg);
        assert!(!sup.restore_available());
        assert!(sup.restore_pending_upgrade().is_err());
        assert!(!dir.path().join("data").exists()); // nothing was prepared or run
    }
}
