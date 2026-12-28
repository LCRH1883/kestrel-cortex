//! The second local server, for "Share on my network" (`network/`). It answers on this computer only, and knows from
//! `CASEORG_NETWORK_SHARE` that whoever asks sits at another one. Nothing that goes wrong here stops or restarts the
//! app: it is shown in Settings and tried again by the watchdog, after a longer wait each time.

use super::processes::{describe_exit, stop_leftover_group, terminate_child};
use super::server::parse_ready_line;
use super::RuntimeSupervisor;
use crate::config::{load_or_create_secrets, DesktopSecrets};
use crate::network::{Host, Identity, Progress};
use std::fs::OpenOptions;
use std::io::{BufRead, BufReader};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::process::{Child, ChildStdout, Command, Stdio};
use std::sync::Arc;
use std::time::{Duration, Instant};

const PID_FILE: &str = "share.pid";
const START_LIMIT: Duration = Duration::from_secs(60);
const IDENTITY_LIMIT: Duration = Duration::from_secs(30);
/// After running this long, the next trouble counts as the first one again.
const SETTLED: Duration = Duration::from_secs(60);
const LONGEST_WAIT: u64 = 300;
/// Settings that open the main server to other addresses; this one is only ever reached from this computer.
const NOT_FOR_SHARING: &[&str] = &[
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "PUBLIC_URL",
    "CASEORG_SETUP_ALLOW_REMOTE",
    "MCP_HTTP_ALLOW_REMOTE",
];

pub(super) struct Share {
    pub(super) host: Arc<Host>,
    pub(super) server: Option<Child>,
    started: Instant,
    failures: u32,
    again: Option<Instant>,
}

impl Share {
    pub(super) fn new(host: Arc<Host>) -> Self {
        Self { host, server: None, started: Instant::now(), failures: 0, again: None }
    }
}

/// Seconds until the next try: 5, 10, 20, 40 … 300.
fn wait_after(failures: u32) -> Duration {
    Duration::from_secs((5u64 << failures.saturating_sub(1).min(10)).min(LONGEST_WAIT))
}

impl RuntimeSupervisor {
    pub fn share_host(&self) -> Arc<Host> {
        self.share.host.clone()
    }

    pub fn can_share(&self) -> Result<(), String> {
        match self.config.dev_url {
            Some(_) => Err("Sharing is not available in development mode.".into()),
            None => Ok(()),
        }
    }

    /// The owner moved the switch.
    pub fn share_switched(&mut self) {
        self.share.failures = 0;
        self.share.again = None;
        if self.share.host.wanted() {
            self.start_share();
        } else {
            self.stop_share();
        }
    }

    /// Does nothing when sharing is off, already started, or the app itself is not running. Returns at once: Settings
    /// shows "starting" until the server answers.
    pub(super) fn start_share(&mut self) {
        if self.share.server.is_some() || !self.share.host.wanted() || self.server_url.is_none() || self.can_share().is_err() {
            return;
        }
        if let Err(problem) = self.spawn_share() {
            self.share_failed(&problem);
        }
    }

    fn spawn_share(&mut self) -> Result<(), String> {
        let could_not = "Could not start sharing. It will be tried again.";
        let identity = self.network_identity()?;
        let secrets = load_or_create_secrets(&self.config.data_dir)?;
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.config.logs_dir().join("share.log"))
            .map_err(|_| could_not)?;
        let mut cmd = self.share_command(&secrets);
        cmd.stderr(Stdio::from(log));
        let turn = self.share.host.begin();
        let mut child = cmd.spawn().map_err(|e| {
            self.append_log(&format!("[sharing] Could not start its server: {e}"));
            could_not
        })?;
        self.write_pid_file(PID_FILE, child.id());
        let said = child.stdout.take();
        self.share.server = Some(child);
        self.share.started = Instant::now();
        self.append_log("[sharing] Starting its server.");
        let host = self.share.host.clone();
        std::thread::spawn(move || {
            let up = said.ok_or_else(|| could_not.to_string()).and_then(wait_until_ready);
            if let Err(problem) = up.and_then(|port| host.open(turn, &identity, port)) {
                host.fail(turn, &problem);
            }
        });
        Ok(())
    }

    fn share_command(&self, secrets: &DesktopSecrets) -> Command {
        let mut cmd = self.django_command(secrets);
        for name in NOT_FOR_SHARING {
            cmd.env_remove(name);
        }
        cmd.env("CASEORG_NETWORK_SHARE", "1")
            .args(["manage.py", "serve_desktop", "--port", "0"])
            .stdin(Stdio::null())
            .stdout(Stdio::piped());
        #[cfg(unix)]
        cmd.process_group(0);
        cmd
    }

    /// Part of the watchdog's round, once the app itself is well.
    pub(super) fn heal_share(&mut self) {
        if !self.share.host.wanted() {
            self.stop_share();
            return;
        }
        let Some(server) = self.share.server.as_mut() else {
            if self.share.again.is_none_or(|at| Instant::now() >= at) {
                self.start_share();
            }
            return;
        };
        if let Ok(Some(status)) = server.try_wait() {
            let how = describe_exit(&status);
            self.append_log(&format!("[sharing] Its server stopped ({how})."));
            self.share_failed("The part of Cortex Case that answers other computers stopped. It will be tried again.");
            return;
        }
        match self.share.host.progress() {
            Progress::Up if self.share.started.elapsed() >= SETTLED => self.share.failures = 0,
            Progress::Up => {}
            Progress::Coming if self.share.started.elapsed() < START_LIMIT => {}
            Progress::Coming => self.share_failed("Sharing did not start in time. It will be tried again."),
            Progress::Failed => {
                let problem = self.share.host.status().problem.unwrap_or_default();
                self.share_failed(&problem);
            }
        }
    }

    fn share_failed(&mut self, problem: &str) {
        self.stop_share();
        self.share.host.fail(self.share.host.turn(), problem);
        self.share.failures += 1;
        let wait = wait_after(self.share.failures);
        self.share.again = Some(Instant::now() + wait);
        self.append_log(&format!("[sharing] {problem} Next try in {} seconds.", wait.as_secs()));
    }

    /// Other computers are cut off first, then their server stops. The switch stays as it is.
    pub(super) fn stop_share(&mut self) {
        let Some(mut server) = self.share.server.take() else { return };
        self.share.host.close();
        self.append_log("[sharing] Stopping its server.");
        terminate_child(&mut server);
        stop_leftover_group(server.id());
        self.remove_pid_file(PID_FILE);
    }

    /// This computer's certificate and key, made the first time.
    pub fn network_identity(&self) -> Result<Identity, String> {
        if let Some(identity) = Identity::load(&self.config.data_dir) {
            return Ok(identity);
        }
        let failed = "Could not make this computer's network identity. Check free space and try again.";
        let secrets = load_or_create_secrets(&self.config.data_dir)?;
        // Its output names files only, but nothing about a key belongs in a log.
        let mut child = self
            .django_command(&secrets)
            .args(["manage.py", "network_identity"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| failed)?;
        let until = Instant::now() + IDENTITY_LIMIT;
        while matches!(child.try_wait(), Ok(None)) && Instant::now() < until {
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        let _ = child.wait();
        Identity::load(&self.config.data_dir).ok_or_else(|| {
            self.append_log("[sharing] manage.py network_identity made no usable identity.");
            failed.to_string()
        })
    }
}

/// The server's port, once it answers.
fn wait_until_ready(said: ChildStdout) -> Result<u16, String> {
    let ready = BufReader::new(said)
        .lines()
        .map_while(Result::ok)
        .find_map(|line| parse_ready_line(&line).ok())
        .ok_or("The part of Cortex Case that answers other computers did not start. It will be tried again.")?;
    let agent: ureq::Agent = ureq::Agent::config_builder().timeout_global(Some(Duration::from_secs(10))).build().into();
    let url = format!("{}/api/health/live", ready.url);
    let until = Instant::now() + Duration::from_secs(20);
    while Instant::now() < until {
        if agent.get(&url).call().is_ok_and(|answer| answer.status() == 200) {
            return Ok(ready.port);
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    Err("The part of Cortex Case that answers other computers does not respond. It will be tried again.".into())
}

#[cfg(all(test, unix))]
mod tests;
