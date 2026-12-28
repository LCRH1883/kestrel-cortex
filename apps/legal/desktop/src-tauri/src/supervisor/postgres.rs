//! The bundled database: create it, start it (on macOS as a launchd job) and ask whether it answers.

use super::processes::{background_command, default_utf8_locale, describe_exit, terminate_child};
use super::{PgJob, RuntimeSupervisor, StartupError};
use crate::config::{DesktopConfig, DesktopSecrets};
use crate::{launchd, plain_path};
use std::fs::{self, OpenOptions};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

impl RuntimeSupervisor {
    pub(super) fn start_bundled_postgres(
        &mut self,
        pg_bin: &Path,
        secrets: &DesktopSecrets,
    ) -> Result<(), StartupError> {
        // Not in new(): the folder must exist to have a short name.
        self.pg_data_dir = plain_path::plain(&self.config.db_dir());
        let initdb = pg_tool(pg_bin, "initdb");
        let pg_ctl = pg_tool(pg_bin, "pg_ctl");
        let pg_isready = pg_tool(pg_bin, "pg_isready");

        if !self.pg_data_dir.join("PG_VERSION").is_file() {
            self.append_log("Initializing bundled PostgreSQL database cluster...");
            let pw_file = self.config.data_dir.join(".pg-init-pw");
            fs::write(&pw_file, secrets.postgres_password.as_bytes()).map_err(|e| StartupError {
                message: format!("Could not prepare PostgreSQL initialization: {e}"),
                releases_url: None,
            })?;
            let mut init_cmd = pg_command(&initdb);
            init_cmd
                .arg("-D")
                .arg(&self.pg_data_dir)
                .arg("-U")
                .arg(&self.config.postgres_user)
                .arg("--auth=scram-sha-256")
                .arg("--encoding=UTF8")
                .arg("--pwfile")
                .arg(plain_path::plain(&pw_file));
            if cfg!(windows) {
                // The computer's own language would decide how words sort and match, and PostgreSQL refuses a few
                // Windows language names. English (United States) is on every Windows and is what the Mac app uses.
                init_cmd.arg("--locale=en-US");
            }
            if let Some(pg_root) = pg_bin.parent() {
                for rel in ["share/postgresql@16", "share/postgresql", "share"] {
                    let candidate = pg_root.join(rel);
                    if candidate.join("postgres.bki").is_file() {
                        init_cmd.arg("-L").arg(candidate);
                        break;
                    }
                }
            }
            let status = init_cmd.output();
            let _ = fs::remove_file(&pw_file);
            match status {
                Ok(out) if out.status.success() => {}
                Ok(out) => {
                    let stderr = String::from_utf8_lossy(&out.stderr);
                    self.append_log(&format!("initdb failed: {stderr}"));
                    return Err(StartupError {
                        message: if cfg!(windows) && !plain_path::is_plain(&self.pg_data_dir) {
                            "Could not initialize the local database. Your Windows user folder has letters in its \
name that the database cannot read, and this drive keeps no short folder names."
                                .into()
                        } else {
                            "Could not initialize the local database.".into()
                        },
                        releases_url: None,
                    });
                }
                Err(e) => {
                    self.append_log(&format!("Failed to launch initdb: {e}"));
                    return Err(StartupError {
                        message: "Could not start the bundled database initializer.".into(),
                        releases_url: None,
                    });
                }
            }
        }

        // If our own PostgreSQL cluster is already running (e.g. after an unclean exit), reuse it cleanly.
        let pid_file = self.pg_data_dir.join("postmaster.pid");
        if pid_file.is_file() {
            let status_ok = pg_command(&pg_ctl)
                .arg("-D")
                .arg(&self.pg_data_dir)
                .arg("status")
                .output()
                .map(|o| o.status.success())
                .unwrap_or(false);
            if status_ok && is_postgres_ready(&pg_isready, &self.config) {
                self.pg_started = true;
                self.adopt_postgres_job();
                self.append_log("Reusing already-running bundled PostgreSQL instance.");
                self.ensure_database_exists(pg_bin, secrets)?;
                return Ok(());
            }
            if !status_ok {
                self.append_log("Found stale postmaster.pid; removing before startup.");
                let _ = fs::remove_file(&pid_file);
            }
        }

        self.spawn_postgres(pg_bin)?;
        self.pg_started = true;
        self.append_log("Bundled PostgreSQL started.");
        self.ensure_database_exists(pg_bin, secrets)?;
        Ok(())
    }

    /// Run `postgres` as this app's own child (not daemonized by pg_ctl), logging to logs/postgres.log, and wait
    /// until it answers. Being its parent, the app learns at once when it stops, and how.
    fn spawn_postgres(&mut self, pg_bin: &Path) -> Result<(), StartupError> {
        let fail = |message: &str| StartupError {
            message: message.into(),
            releases_url: None,
        };
        self.write_pg_hba();
        if cfg!(target_os = "macos") {
            match self.spawn_postgres_job(pg_bin) {
                Ok(true) => return Ok(()),
                Ok(false) => return Err(fail("The local PostgreSQL database did not start in time.")),
                Err(e) => self.append_log(&format!(
                    "Could not run the database as a launchd job ({e}); starting it directly."
                )),
            }
        }
        let pg_log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.config.logs_dir().join("postgres.log"))
            .map_err(|e| fail(&format!("Could not open the database log: {e}")))?;
        let pg_err = pg_log
            .try_clone()
            .map_err(|e| fail(&format!("Could not open the database log: {e}")))?;
        // Disable Unix domain sockets (-k '') and listen on loopback TCP only so deep data paths with spaces never
        // hit the 104-byte macOS sun_path limit.
        let mut cmd = pg_command(&pg_tool(pg_bin, "postgres"));
        cmd.args(self.postgres_args())
            .stdin(Stdio::null())
            .stdout(Stdio::from(pg_log))
            .stderr(Stdio::from(pg_err));
        #[cfg(unix)]
        cmd.process_group(0);
        let mut child = cmd.spawn().map_err(|e| {
            self.append_log(&format!("Failed to launch PostgreSQL: {e}"));
            fail("Could not launch the local PostgreSQL database.")
        })?;
        drop(cmd); // It holds the log open, and Windows lets no second program write to it meanwhile.
        let pg_isready = pg_tool(pg_bin, "pg_isready");
        let deadline = Instant::now() + Duration::from_secs(60);
        loop {
            if let Ok(Some(status)) = child.try_wait() {
                self.append_log(&format!("PostgreSQL stopped while starting ({}).", describe_exit(&status)));
                if cfg!(windows) && self.start_postgres_without_admin_rights(pg_bin) {
                    return Ok(());
                }
                return Err(fail("Could not start the local PostgreSQL database."));
            }
            if is_postgres_ready(&pg_isready, &self.config) {
                break;
            }
            if Instant::now() > deadline {
                terminate_child(&mut child);
                self.append_log("PostgreSQL did not answer within 60 seconds.");
                return Err(fail("The local PostgreSQL database did not start in time."));
            }
            std::thread::sleep(Duration::from_millis(250));
        }
        self.write_pid_file("postgres.pid", child.id());
        self.postgres = Some(child);
        Ok(())
    }

    /// Windows: PostgreSQL refuses to run for someone with administrator rights in force ("Run as administrator", or
    /// user account control turned off). `pg_ctl` gives those rights up for it. The database is then not this app's
    /// child; the watchdog asks it whether it is running, as for one found already running.
    fn start_postgres_without_admin_rights(&self, pg_bin: &Path) -> bool {
        self.append_log("Starting PostgreSQL without administrator rights.");
        // No pipes: the database would keep them open and this would wait for ever.
        pg_command(&pg_tool(pg_bin, "pg_ctl"))
            .arg("-D")
            .arg(&self.pg_data_dir)
            .arg("-l")
            .arg(plain_path::plain(&self.config.logs_dir()).join("postgres.log"))
            .arg("-o")
            .arg(format!("-h {} -p {}", self.config.postgres_host, self.config.postgres_port))
            .args(["-w", "-t", "60", "start"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .is_ok_and(|status| status.success())
    }

    fn postgres_args(&self) -> Vec<String> {
        vec![
            "-D".into(),
            self.pg_data_dir.to_string_lossy().into_owned(),
            "-h".into(),
            self.config.postgres_host.clone(),
            "-p".into(),
            self.config.postgres_port.to_string(),
            "-k".into(),
            String::new(),
        ]
    }

    /// macOS: hand the database to launchd as a job for the signed-in user and wait until it answers.
    /// Err = launchd could not take the job (the caller starts the database directly instead);
    /// Ok(false) = the job started but the database never answered.
    fn spawn_postgres_job(&mut self, pg_bin: &Path) -> Result<bool, String> {
        let domain = launchd::domain().ok_or("no user session")?;
        let label = launchd::label(self.config.postgres_port);
        let locale = default_utf8_locale();
        let text = launchd::plist(
            &label,
            &pg_tool(pg_bin, "postgres"),
            &self.postgres_args(),
            &[("LC_ALL", locale), ("LANG", locale)],
            &self.config.logs_dir().join("postgres.log"),
        );
        let path = self.config.data_dir.join("postgres-job.plist");
        fs::write(&path, text).map_err(|e| format!("could not write {}: {e}", path.display()))?;
        launchd::bootout(&domain, &label);
        let mut tries = 0;
        while let Err(e) = launchd::bootstrap(&domain, &path) {
            tries += 1;
            if tries >= 5 {
                return Err(e);
            }
            std::thread::sleep(Duration::from_millis(500));
        }
        let pg_isready = pg_tool(pg_bin, "pg_isready");
        let deadline = Instant::now() + Duration::from_secs(60);
        while !is_postgres_ready(&pg_isready, &self.config) {
            if Instant::now() > deadline {
                let how = launchd::print(&domain, &label).and_then(|s| s.last_stop).unwrap_or_default();
                self.append_log(&format!("PostgreSQL did not answer within 60 seconds. {how}"));
                launchd::bootout(&domain, &label);
                return Ok(false);
            }
            std::thread::sleep(Duration::from_millis(250));
        }
        self.pg_job = Some(PgJob { domain, label, runs: 0, pid: None });
        self.adopt_postgres_job();
        Ok(true)
    }

    /// Note the launchd job's current start count and process (if launchd runs this database).
    fn adopt_postgres_job(&mut self) {
        if !cfg!(target_os = "macos") {
            return;
        }
        let Some(domain) = launchd::domain() else { return };
        let label = launchd::label(self.config.postgres_port);
        let Some(state) = launchd::print(&domain, &label) else { return };
        if let Some(pid) = state.pid {
            self.write_pid_file("postgres.pid", pid);
        }
        self.pg_job = Some(PgJob { domain, label, runs: state.runs, pid: state.pid });
    }

    /// Only the app's own database user may sign in, from this computer, with its password; every other sign-in is
    /// refused (and written to postgres.log), so other programs on the Mac keep away from the case data.
    fn write_pg_hba(&self) {
        let user = &self.config.postgres_user;
        if user.is_empty() || !user.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
            return;
        }
        let path = self.pg_data_dir.join("pg_hba.conf");
        let wanted = pg_hba_text(user);
        if fs::read_to_string(&path).map(|t| t == wanted).unwrap_or(false) {
            return;
        }
        if let Err(e) = fs::write(&path, wanted) {
            self.append_log(&format!("Could not restrict database sign-in (pg_hba.conf): {e}"));
        }
    }

    fn ensure_database_exists(
        &self,
        pg_bin: &Path,
        secrets: &DesktopSecrets,
    ) -> Result<(), StartupError> {
        let psql = pg_tool(pg_bin, "psql");
        let createdb = pg_tool(pg_bin, "createdb");
        let query = format!(
            "SELECT 1 FROM pg_database WHERE datname = '{}'",
            self.config.postgres_db.replace('\'', "''")
        );
        let check = pg_command(&psql)
            .env("PGPASSWORD", &secrets.postgres_password)
            .arg("-h")
            .arg(&self.config.postgres_host)
            .arg("-p")
            .arg(self.config.postgres_port.to_string())
            .arg("-U")
            .arg(&self.config.postgres_user)
            .arg("-d")
            .arg("postgres")
            .arg("-tAc")
            .arg(&query)
            .output();

        if let Ok(out) = check {
            if out.status.success() && String::from_utf8_lossy(&out.stdout).trim() == "1" {
                return Ok(());
            }
        }

        self.append_log(&format!("Creating database {}...", self.config.postgres_db));
        let create = pg_command(&createdb)
            .env("PGPASSWORD", &secrets.postgres_password)
            .arg("-h")
            .arg(&self.config.postgres_host)
            .arg("-p")
            .arg(self.config.postgres_port.to_string())
            .arg("-U")
            .arg(&self.config.postgres_user)
            .arg(&self.config.postgres_db)
            .output();

        match create {
            Ok(out) if out.status.success() => {
                self.append_log(&format!("Database {} created.", self.config.postgres_db));
                Ok(())
            }
            Ok(out) => {
                let stderr = String::from_utf8_lossy(&out.stderr);
                if stderr.contains("already exists") {
                    return Ok(());
                }
                self.append_log(&format!("createdb failed: {stderr}"));
                Err(StartupError {
                    message: "Could not create the local database.".into(),
                    releases_url: None,
                })
            }
            Err(e) => {
                self.append_log(&format!("Failed to launch createdb: {e}"));
                Err(StartupError {
                    message: "Could not create the local database.".into(),
                    releases_url: None,
                })
            }
        }
    }
}

/// The database's sign-in rules: the app's own user on loopback with a password; nobody else.
pub fn pg_hba_text(user: &str) -> String {
    format!(
        "# Managed by Cortex Case: rewritten at every start. Only the app's own user may sign in.\n\
         # TYPE  DATABASE  USER  ADDRESS  METHOD\n\
         host    all       {user}  127.0.0.1/32  scram-sha-256\n\
         host    all       {user}  ::1/128       scram-sha-256\n\
         host    all       all     all           reject\n\
         host    replication all   all           reject\n"
    )
}

pub(super) fn pg_command(tool: &Path) -> Command {
    let mut cmd = background_command(tool);
    // Finder-launched macOS apps inherit no LC_ALL/LANG; without an explicit locale,
    // macOS setlocale() invokes CoreFoundation and makes postmaster multithreaded.
    let locale = default_utf8_locale();
    cmd.env("LC_ALL", locale).env("LANG", locale);
    cmd
}

pub(super) fn pg_tool(pg_bin: &Path, name: &str) -> PathBuf {
    if cfg!(target_os = "windows") {
        pg_bin.join(format!("{name}.exe"))
    } else {
        pg_bin.join(name)
    }
}

pub(super) fn is_postgres_ready(pg_isready: &Path, config: &DesktopConfig) -> bool {
    pg_command(pg_isready)
        .args(pg_isready_args(config))
        .stdout(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// Probe as the app's own user and database. Without them pg_isready signs in as the macOS account, which
/// pg_hba.conf rejects, and PostgreSQL logs a FATAL line on every probe. The app's user is asked for its
/// password and the probe leaves before sending one, which PostgreSQL does not log.
pub fn pg_isready_args(config: &DesktopConfig) -> Vec<String> {
    vec![
        "-h".into(),
        config.postgres_host.clone(),
        "-p".into(),
        config.postgres_port.to_string(),
        "-U".into(),
        config.postgres_user.clone(),
        "-d".into(),
        config.postgres_db.clone(),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pg_hba_lets_only_the_app_user_in() {
        let text = pg_hba_text("caseorg");
        assert!(text.contains("host    all       caseorg  127.0.0.1/32  scram-sha-256"));
        assert!(text.contains("all     all           reject"));
        assert!(!text.contains("trust"));
        assert!(!text.lines().any(|l| l.starts_with("local")));
    }

    #[test]
    fn pg_isready_probes_as_the_app_user() {
        let cfg = DesktopConfig::from_env_map(&Default::default(), None);
        let args = pg_isready_args(&cfg);
        let after = |flag: &str| args.iter().position(|a| a == flag).map(|i| args[i + 1].clone());
        assert_eq!(after("-U"), Some(cfg.postgres_user.clone()));
        assert_eq!(after("-d"), Some(cfg.postgres_db.clone()));
        assert_eq!(after("-h"), Some(cfg.postgres_host.clone()));
    }
}
