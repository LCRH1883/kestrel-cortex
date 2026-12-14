use crate::launchd;
use crate::config::{
    ensure_private_dir, load_or_create_secrets, DesktopConfig, DesktopSecrets, RELEASES_URL,
};
use serde::Deserialize;
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Write};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

const REQUIRED_SUBDIRS: &[&str] = &[
    "vault",
    "vault/tmp",
    "backups",
    "agent-data",
    "restore-points",
    "logs",
    "db",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UpgradeOutcome {
    Ok,
    NewerDatabase { message: String },
    Failed { code: i32, message: String },
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
pub struct ReadyLine {
    pub status: String,
    pub url: String,
    pub port: u16,
}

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
}

impl RuntimeSupervisor {
    pub fn new(config: DesktopConfig) -> Self {
        let pg_data_dir = config.db_dir();
        let pg_bin_dir = config.pg_bin_dir.clone();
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
        }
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
        let ready = self.start_django(&secrets)?;
        self.verify_health_live(&ready.url)?;
        self.start_worker(&secrets, &ready.url)?;

        self.server_url = Some(ready.url.clone());
        Ok(ready.url)
    }

    fn start_bundled_postgres(
        &mut self,
        pg_bin: &Path,
        secrets: &DesktopSecrets,
    ) -> Result<(), StartupError> {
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
                .arg(&pw_file);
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
                        message: "Could not initialize the local database.".into(),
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
        let pg_isready = pg_tool(pg_bin, "pg_isready");
        let deadline = Instant::now() + Duration::from_secs(60);
        loop {
            if let Ok(Some(status)) = child.try_wait() {
                self.append_log(&format!("PostgreSQL stopped while starting ({}).", describe_exit(&status)));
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

    pub fn backup_for_update(&self) -> Result<(), String> {
        let secrets = load_or_create_secrets(&self.config.data_dir)
            .map_err(|_| "Could not start backup. Nothing was installed.")?;
        let output = self.django_command(&secrets).args(["manage.py", "backup"]).output();
        if !output.is_ok_and(|result| result.status.success()) {
            return Err("Backup failed. Check free space before trying again. Nothing was installed.".into());
        }
        Ok(())
    }

    fn run_database_upgrade(&self, secrets: &DesktopSecrets) -> Result<(), StartupError> {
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
        let stdout = String::from_utf8_lossy(&output.stdout);
        let stderr = String::from_utf8_lossy(&output.stderr);
        if !stdout.trim().is_empty() {
            self.append_log(&format!("upgrade stdout: {}", stdout.trim()));
        }
        if !stderr.trim().is_empty() {
            self.append_log(&format!("upgrade stderr: {}", stderr.trim()));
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

    fn verify_health_live(&self, base_url: &str) -> Result<(), StartupError> {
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

    fn start_worker(&mut self, secrets: &DesktopSecrets, base_url: &str) -> Result<(), StartupError> {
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

    fn django_command(&self, secrets: &DesktopSecrets) -> Command {
        let mut cmd = Command::new(&self.config.python_bin);
        let mut py_paths = vec![self.config.backend_dir.clone()];
        let bundled_core = self.config.backend_dir.join("core");
        let bundled_legal = self.config.backend_dir.join("modules").join("legal");
        if bundled_core.is_dir() {
            py_paths.push(bundled_core);
        } else if let Some(repo_root) = self.config.backend_dir.ancestors().nth(3) {
            let repo_core = repo_root.join("core");
            if repo_core.is_dir() {
                py_paths.push(repo_core);
            }
        }
        if bundled_legal.is_dir() {
            py_paths.push(bundled_legal);
        } else if let Some(repo_root) = self.config.backend_dir.ancestors().nth(3) {
            let repo_legal = repo_root.join("modules").join("legal");
            if repo_legal.is_dir() {
                py_paths.push(repo_legal);
            }
        }
        if let Ok(joined) = std::env::join_paths(&py_paths) {
            cmd.env("PYTHONPATH", joined);
        }
        let mut path_entries: Vec<PathBuf> = Vec::new();
        if let Some(tools_dir) = &self.config.tools_dir {
            let tools_bin = tools_dir.join("bin");
            if tools_bin.is_dir() {
                path_entries.push(tools_bin);
            } else if tools_dir.is_dir() {
                path_entries.push(tools_dir.clone());
            }
        }
        if let Some(py_bin) = self.config.python_bin.parent() {
            if py_bin.is_dir() {
                path_entries.push(py_bin.to_path_buf());
            }
        }
        if let Some(pg_bin) = &self.config.pg_bin_dir {
            path_entries.push(pg_bin.clone());
        }
        if !path_entries.is_empty() {
            if let Some(existing) = std::env::var_os("PATH") {
                path_entries.extend(std::env::split_paths(&existing));
            }
            if let Ok(joined_path) = std::env::join_paths(&path_entries) {
                cmd.env("PATH", joined_path);
            }
        }
        let locale = default_utf8_locale();
        cmd.current_dir(&self.config.backend_dir)
            .env("LC_ALL", locale)
            .env("LANG", locale)
            .env("DJANGO_SETTINGS_MODULE", "config.settings")
            .env("CASEORG_VERSION", env!("CARGO_PKG_VERSION"))
            .env("GIT_COMMIT", option_env!("GIT_COMMIT").unwrap_or("unknown"))
            .env("CASEORG_MODE", "desktop")
            .env("CASEORG_EDITION", "desktop")
            .env("CASEORG_PARENT_PID", std::process::id().to_string())
            .env("DATA_DIR", &self.config.data_dir)
            .env("DJANGO_SECRET_KEY", &secrets.django_secret_key)
            .env("POSTGRES_DB", &self.config.postgres_db)
            .env("POSTGRES_USER", &self.config.postgres_user)
            .env("POSTGRES_PASSWORD", &secrets.postgres_password)
            .env("POSTGRES_HOST", &self.config.postgres_host)
            .env("POSTGRES_PORT", self.config.postgres_port.to_string())
            // Python and the backend live inside the sealed application bundle.
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .env("PYTHONUNBUFFERED", "1");
        if let Some(web_dist) = &self.config.web_dist_dir {
            cmd.env("CASEORG_WEB_DIST_DIR", web_dist);
        }
        if let Some(tools_dir) = &self.config.tools_dir {
            cmd.env("CASEORG_TOOLS_DIR", tools_dir);
            let tessdata = tools_dir.join("share").join("tessdata");
            if tessdata.is_dir() {
                cmd.env("TESSDATA_PREFIX", tessdata);
            }
            let gs_share = tools_dir.join("share").join("ghostscript");
            if gs_share.is_dir() {
                let gs_paths = [
                    gs_share.join("Resource").join("Init"),
                    gs_share.join("lib"),
                    gs_share.join("fonts"),
                ];
                if let Ok(joined_gs) = std::env::join_paths(gs_paths.iter().filter(|p| p.is_dir())) {
                    cmd.env("GS_LIB", joined_gs);
                }
            }
        }
        cmd
    }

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
        let started = self.start_django(&secrets).or_else(|e| {
            // The port may have been taken meanwhile: take any free one (the window is sent there).
            self.append_log(&format!("[watchdog] {}; trying another port.", e.message));
            self.port = 0;
            self.start_django(&secrets)
        });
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

    /// The recovery button: stop everything and start it again. Returns the server address.
    pub fn restart_all(&mut self) -> Result<String, StartupError> {
        self.append_log("[watchdog] Restarting all services (asked from the window).");
        self.stop();
        self.failed_heals = 0;
        self.start()
    }

    fn stop_worker(&mut self) {
        if let Some(mut worker) = self.worker.take() {
            self.append_log("Stopping background worker...");
            terminate_child(&mut worker);
            self.remove_pid_file("worker.pid");
        }
    }

    fn stop_django(&mut self) {
        if let Some(mut django) = self.django.take() {
            self.append_log("Stopping local Django server...");
            terminate_child(&mut django);
            self.remove_pid_file("django.pid");
        }
    }

    /// Cleanly stop worker -> Django -> bundled PostgreSQL so no orphan processes remain.
    pub fn stop(&mut self) {
        self.server_url = None;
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

    fn write_pid_file(&self, name: &str, pid: u32) {
        let _ = fs::write(self.config.data_dir.join(name), format!("{pid}\n"));
    }

    fn remove_pid_file(&self, name: &str) {
        let _ = fs::remove_file(self.config.data_dir.join(name));
    }

    fn cleanup_stale_processes(&self) {
        #[cfg(unix)]
        for (file, expected_cmd) in [("worker.pid", "qcluster"), ("django.pid", "serve_desktop")] {
            let pid_path = self.config.data_dir.join(file);
            let Ok(raw) = fs::read_to_string(&pid_path) else {
                continue;
            };
            let _ = fs::remove_file(&pid_path);
            let Ok(pid) = raw.trim().parse::<u32>() else {
                continue;
            };
            if pid <= 1 || pid == std::process::id() {
                continue;
            }
            let Ok(out) = Command::new("/bin/ps")
                .args(["-p", &pid.to_string(), "-o", "command="])
                .output()
            else {
                continue;
            };
            if !out.status.success() {
                continue;
            }
            let cmdline = String::from_utf8_lossy(&out.stdout);
            if !cmdline.contains(expected_cmd) {
                continue;
            }
            self.append_log(&format!(
                "Cleaning up stale {expected_cmd} process group (PID {pid}) from a prior run..."
            ));
            let pgid = format!("-{pid}");
            let _ = Command::new("/bin/kill").arg("-TERM").arg(&pgid).status();
            let _ = Command::new("/bin/kill").arg("-TERM").arg(pid.to_string()).status();
            let deadline = Instant::now() + Duration::from_secs(2);
            while Instant::now() < deadline {
                let alive = Command::new("/bin/kill")
                    .arg("-0")
                    .arg(pid.to_string())
                    .status()
                    .map(|s| s.success())
                    .unwrap_or(false);
                if !alive {
                    break;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            let _ = Command::new("/bin/kill").arg("-KILL").arg(&pgid).status();
            let _ = Command::new("/bin/kill").arg("-KILL").arg(pid.to_string()).status();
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

/// How many watchdog restarts may fail in a row before the window shows the recovery screen (about 30 s).
pub const MAX_FAILED_HEALS: u32 = 3;

/// "exit code 1", "killed by signal 9 (SIGKILL)": how a child process stopped, for the log.
pub fn describe_exit(status: &std::process::ExitStatus) -> String {
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        if let Some(sig) = status.signal() {
            let name = match sig {
                1 => " (SIGHUP)",
                2 => " (SIGINT)",
                6 => " (SIGABRT)",
                9 => " (SIGKILL: stopped from outside the app, or out of memory)",
                11 => " (SIGSEGV)",
                15 => " (SIGTERM)",
                _ => "",
            };
            return format!("killed by signal {sig}{name}");
        }
    }
    match status.code() {
        Some(code) => format!("exit code {code}"),
        None => "stopped".to_string(),
    }
}

fn default_utf8_locale() -> &'static str {
    if cfg!(target_os = "macos") {
        "en_US.UTF-8"
    } else {
        "C.UTF-8"
    }
}

fn pg_command(tool: &Path) -> Command {
    let mut cmd = Command::new(tool);
    // Finder-launched macOS apps inherit no LC_ALL/LANG; without an explicit locale,
    // macOS setlocale() invokes CoreFoundation and makes postmaster multithreaded.
    let locale = default_utf8_locale();
    cmd.env("LC_ALL", locale).env("LANG", locale);
    cmd
}

fn pg_tool(pg_bin: &Path, name: &str) -> PathBuf {
    if cfg!(target_os = "windows") {
        pg_bin.join(format!("{name}.exe"))
    } else {
        pg_bin.join(name)
    }
}

fn is_postgres_ready(pg_isready: &Path, config: &DesktopConfig) -> bool {
    pg_command(pg_isready)
        .arg("-h")
        .arg(&config.postgres_host)
        .arg("-p")
        .arg(config.postgres_port.to_string())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// After a process this app started has stopped, stop whatever it left behind in its process group (it was the
/// group's leader, so the group id is its pid; that id is not reused while any member is alive).
fn stop_leftover_group(pid: u32) {
    #[cfg(unix)]
    {
        let group = format!("-{pid}");
        let alive = || {
            Command::new("/bin/kill")
                .arg("-0")
                .arg(&group)
                .stderr(Stdio::null())
                .status()
                .map(|s| s.success())
                .unwrap_or(false)
        };
        if !alive() {
            return;
        }
        let _ = Command::new("/bin/kill").arg("-TERM").arg(&group).status();
        let deadline = Instant::now() + Duration::from_secs(3);
        while alive() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(100));
        }
        if alive() {
            let _ = Command::new("/bin/kill").arg("-KILL").arg(&group).status();
        }
    }
    #[cfg(not(unix))]
    let _ = pid;
}

fn terminate_child(child: &mut Child) {
    #[cfg(unix)]
    {
        let pgid = format!("-{}", child.id());
        let _ = Command::new("/bin/kill").arg("-TERM").arg(&pgid).status();
        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = Command::new("/bin/kill").arg("-KILL").arg(&pgid).status();
    }
    let _ = child.kill();
    let _ = child.wait();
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
    fn pg_hba_lets_only_the_app_user_in() {
        let text = pg_hba_text("caseorg");
        assert!(text.contains("host    all       caseorg  127.0.0.1/32  scram-sha-256"));
        assert!(text.contains("all     all           reject"));
        assert!(!text.contains("trust"));
        assert!(!text.lines().any(|l| l.starts_with("local")));
    }

    #[cfg(unix)]
    #[test]
    fn describe_exit_names_how_a_process_stopped() {
        use std::os::unix::process::ExitStatusExt;
        let killed = std::process::ExitStatus::from_raw(9);
        assert!(describe_exit(&killed).starts_with("killed by signal 9 (SIGKILL"));
        let code = std::process::ExitStatus::from_raw(1 << 8);
        assert_eq!(describe_exit(&code), "exit code 1");
    }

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

    #[cfg(unix)]
    #[test]
    fn watchdog_sees_a_killed_child_at_once() {
        let mut child = Command::new("/bin/sleep").arg("30").spawn().unwrap();
        assert!(child.try_wait().unwrap().is_none());
        let _ = Command::new("/bin/kill").arg("-KILL").arg(child.id().to_string()).status();
        let deadline = Instant::now() + Duration::from_secs(5);
        let status = loop {
            if let Some(s) = child.try_wait().unwrap() {
                break s;
            }
            assert!(Instant::now() < deadline, "the kill was not seen");
            std::thread::sleep(Duration::from_millis(20));
        };
        assert!(describe_exit(&status).contains("SIGKILL"));
    }

    #[cfg(unix)]
    #[test]
    fn a_killed_leaders_helpers_are_stopped_too() {
        // A leader with a helper in its own process group; kill only the leader, as an outside kill -9 would.
        let mut leader = Command::new("/bin/sh")
            .arg("-c")
            .arg("sleep 60 & wait")
            .process_group(0)
            .spawn()
            .unwrap();
        std::thread::sleep(Duration::from_millis(300));
        let group = format!("-{}", leader.id());
        let _ = Command::new("/bin/kill").arg("-KILL").arg(leader.id().to_string()).status();
        let _ = leader.wait();
        let alive = |g: &str| Command::new("/bin/kill").arg("-0").arg(g).stderr(Stdio::null()).status().unwrap().success();
        assert!(alive(&group), "the helper outlives its leader");
        stop_leftover_group(leader.id());
        assert!(!alive(&group), "the helper is stopped");
    }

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
