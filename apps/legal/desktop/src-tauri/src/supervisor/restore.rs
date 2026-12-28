//! Carrying out a restore the owner confirmed in Settings → Backups. `manage.py restore_backup` does the work on the
//! databases and the evidence files; this side stops and starts the local server and the background worker when it asks,
//! because they are this app's own. The database keeps running. Whatever goes wrong, the old copy is used again:
//! the command puts it back itself, and if the command was killed, the next start does (`manage.py upgrade`).

#[cfg(unix)]
use super::processes::signal_process;
use super::processes::{describe_exit, stop_leftover_group, terminate_child};
use super::{RuntimeSupervisor, StartupError};
use crate::config::load_or_create_secrets;
use serde::Deserialize;
use std::fs::OpenOptions;
use std::io::{BufRead, BufReader, Write};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::process::{Child, ChildStdin, ChildStdout, Stdio};
use std::time::{Duration, Instant};

/// How long the background worker must stay up before it counts as working.
const WORKER_PROOF: Duration = Duration::from_secs(3);

/// What the window sends: the plan, the typed word and the key the server gave for it.
#[derive(Debug, Clone, Deserialize)]
pub struct RestoreRequest {
    pub plan: String,
    pub word: String,
    pub key: String,
}

#[derive(Debug, Clone, serde::Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RestoreState {
    /// The backup is in use.
    Done,
    /// Nothing was restored, and `message` says why.
    Failed,
    /// The work stopped in the middle and the app was started again; the Backups page says which copy is in use.
    Restarted,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct RestoreOutcome {
    pub state: RestoreState,
    pub message: Option<String>,
    pub server_url: String,
}

/// One line from the command.
#[derive(Debug, Deserialize)]
struct Said {
    restore: String,
    #[serde(default)]
    message: String,
    #[serde(default)]
    running: bool,
}

fn parse(line: &str) -> Option<Said> {
    serde_json::from_str(line.trim()).ok()
}

fn send(to: &mut ChildStdin, words: serde_json::Value) -> std::io::Result<()> {
    writeln!(to, "{words}")?;
    to.flush()
}

fn plain(message: &str) -> StartupError {
    StartupError { message: message.into(), releases_url: None }
}

impl RuntimeSupervisor {
    /// Err: the app's services could not be started again; the window then shows the recovery screen.
    pub fn restore_backup(&mut self, request: &RestoreRequest) -> Result<RestoreOutcome, StartupError> {
        let Some(url) = self.server_url.clone().filter(|_| self.config.dev_url.is_none()) else {
            return Ok(RestoreOutcome {
                state: RestoreState::Failed,
                message: Some("The app is not running normally. Restart it first. Nothing was changed.".into()),
                server_url: self.server_url.clone().unwrap_or_default(),
            });
        };
        self.append_log("Restoring a backup (asked from the window)...");
        let last = match self.start_restore_command() {
            Ok((mut child, input, output)) => {
                let last = self.answer_restore(input, output, request);
                if last.is_none() {
                    terminate_child(&mut child); // It stopped talking: nothing of it may go on.
                }
                let _ = child.wait();
                stop_leftover_group(child.id());
                self.remove_pid_file("restore.pid");
                last
            }
            Err(e) => {
                self.append_log(&format!("Could not start the restore: {e}"));
                Some(Said {
                    restore: "failed".into(),
                    message: "Could not start the restore. Nothing was changed.".into(),
                    running: true,
                })
            }
        };
        let (state, message) = match &last {
            Some(said) if said.restore == "done" => (RestoreState::Done, None),
            Some(said) if said.running => (RestoreState::Failed, Some(said.message.clone())),
            _ => (RestoreState::Restarted, None),
        };
        self.append_log(&format!("Restoring a backup: {state:?}. {}", last.map(|s| s.message).unwrap_or_default()));
        if state == RestoreState::Restarted {
            self.stop();
            self.start()?;
        }
        self.start_share(); // Comes back whichever copy is in use now.
        Ok(RestoreOutcome { state, message, server_url: self.server_url.clone().unwrap_or(url) })
    }

    fn start_restore_command(&self) -> Result<(Child, ChildStdin, ChildStdout), String> {
        let secrets = load_or_create_secrets(&self.config.data_dir)?;
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.config.logs_dir().join("restore.log"))
            .map_err(|e| e.to_string())?;
        let mut cmd = self.django_command(&secrets);
        cmd.args(["manage.py", "restore_backup"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log));
        #[cfg(unix)]
        cmd.process_group(0);
        let mut child = cmd.spawn().map_err(|e| e.to_string())?;
        self.write_pid_file("restore.pid", child.id());
        let pipes = (child.stdin.take(), child.stdout.take());
        match pipes {
            (Some(input), Some(output)) => Ok((child, input, output)),
            _ => {
                terminate_child(&mut child);
                Err("no way to talk to it".into())
            }
        }
    }

    /// Answer the command until it says how it ended. None: it stopped without saying so.
    fn answer_restore(&mut self, mut input: ChildStdin, output: ChildStdout, request: &RestoreRequest) -> Option<Said> {
        let first = serde_json::json!({"plan": request.plan, "word": request.word, "key": request.key});
        send(&mut input, first).ok()?;
        for line in BufReader::new(output).lines() {
            let Some(said) = parse(&line.ok()?) else { continue };
            let answer = match said.restore.as_str() {
                "stop" => self.stop_for_restore(),
                "start" => self.start_for_restore(),
                _ => return Some(said),
            };
            if let Err(e) = &answer {
                self.append_log(&format!("While restoring: {e}"));
            }
            let words = match answer {
                Ok(()) => serde_json::json!({"ok": true}),
                Err(message) => serde_json::json!({"ok": false, "message": message}),
            };
            send(&mut input, words).ok()?;
        }
        None
    }

    fn stop_for_restore(&mut self) -> Result<(), String> {
        for (name, pid) in [
            ("server for other computers", self.share.server.as_ref().map(Child::id)),
            ("background worker", self.worker.as_ref().map(Child::id)),
            ("local server", self.django.as_ref().map(Child::id)),
        ] {
            match name {
                "server for other computers" => self.stop_share(),
                "background worker" => self.stop_worker(),
                _ => self.stop_django(),
            }
            if let Some(pid) = pid {
                stop_leftover_group(pid);
                if group_alive(pid) {
                    return Err(format!("The {name} could not be stopped."));
                }
            }
        }
        Ok(())
    }

    /// Ok only when the server answers, reads its database, and the worker stays up.
    fn start_for_restore(&mut self) -> Result<(), String> {
        let started = self.start_and_prove();
        if started.is_err() {
            let _ = self.stop_for_restore();
        }
        started
    }

    fn start_and_prove(&mut self) -> Result<(), String> {
        self.stop_for_restore()?;
        let secrets = load_or_create_secrets(&self.config.data_dir)?;
        let ready = self.start_django_on_any_port(&secrets).map_err(|e| e.message)?;
        self.verify_health_live(&ready.url).map_err(|e| e.message)?;
        ureq::get(format!("{}/api/health/ready", ready.url.trim_end_matches('/')))
            .call()
            .map_err(|_| "The local server started but could not read its database.")?;
        self.start_worker(&secrets, &ready.url).map_err(|e| e.message)?;
        self.server_url = Some(ready.url);
        let until = Instant::now() + WORKER_PROOF;
        while Instant::now() < until {
            if let Some(Ok(Some(status))) = self.worker.as_mut().map(Child::try_wait) {
                return Err(format!("The background worker stopped again ({}).", describe_exit(&status)));
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        Ok(())
    }
}

fn group_alive(pid: u32) -> bool {
    #[cfg(unix)]
    return signal_process("-0", &format!("-{pid}"));
    #[cfg(not(unix))]
    {
        let _ = pid; // `terminate_child` waited for it
        false
    }
}

/// Exit 7 of `manage.py upgrade`.
pub(super) fn unfinished_restore() -> StartupError {
    plain(
        "Restoring a backup did not finish, and the app could not put your data back as it was. Nothing was changed. \
Choose Restart Cortex Case to try again. If this message comes back, keep the app closed and save a support file.",
    )
}

#[cfg(all(test, unix))]
mod tests;
