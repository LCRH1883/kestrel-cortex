//! Starting, signalling and stopping processes on each system, and the pid files that find leftovers of a prior run.

use super::RuntimeSupervisor;
use std::ffi::OsStr;
use std::fs;
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::process::{Child, Command, Stdio};
#[cfg(unix)]
use std::time::{Duration, Instant};

impl RuntimeSupervisor {
    pub(super) fn write_pid_file(&self, name: &str, pid: u32) {
        let _ = fs::write(self.config.data_dir.join(name), format!("{pid}\n"));
    }

    pub(super) fn remove_pid_file(&self, name: &str) {
        let _ = fs::remove_file(self.config.data_dir.join(name));
    }

    pub(super) fn cleanup_stale_processes(&self) {
        #[cfg(unix)]
        for (file, expected_cmd) in
            [
                ("restore.pid", "restore_backup"),
                ("share.pid", "serve_desktop"),
                ("worker.pid", "qcluster"),
                ("django.pid", "serve_desktop"),
            ]
        {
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
            let Ok(out) = background_command("/bin/ps")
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
            signal_process("-TERM", &pgid);
            signal_process("-TERM", &pid.to_string());
            let deadline = Instant::now() + Duration::from_secs(2);
            while Instant::now() < deadline {
                if !signal_process("-0", &pid.to_string()) {
                    break;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            signal_process("-KILL", &pgid);
            signal_process("-KILL", &pid.to_string());
        }
    }
}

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

pub(super) fn default_utf8_locale() -> &'static str {
    if cfg!(target_os = "macos") {
        "en_US.UTF-8"
    } else {
        "C.UTF-8"
    }
}

/// A program that works in the background. Windows would open a black console window for each; without one of its
/// own, what the program starts stays hidden too.
pub(crate) fn background_command(program: impl AsRef<OsStr>) -> Command {
    #[allow(unused_mut)]
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    cmd.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
    #[cfg(target_os = "linux")]
    crate::appimage_env::outside(&mut cmd);
    cmd
}

/// Send a signal to a process, or to a whole group when `target` starts with "-". True when it was delivered.
/// The "--" matters: without it, Linux's kill reads a group ("-123") as an option and signals nothing.
#[cfg(unix)]
pub(super) fn signal_process(signal: &str, target: &str) -> bool {
    Command::new("/bin/kill")
        .args([signal, "--", target])
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// After a process this app started has stopped, stop whatever it left behind in its process group (it was the
/// group's leader, so the group id is its pid; that id is not reused while any member is alive).
pub(super) fn stop_leftover_group(pid: u32) {
    #[cfg(unix)]
    {
        let group = format!("-{pid}");
        let alive = || {
            signal_process("-0", &group)
        };
        if !alive() {
            return;
        }
        signal_process("-TERM", &group);
        let deadline = Instant::now() + Duration::from_secs(3);
        while alive() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(100));
        }
        if alive() {
            signal_process("-KILL", &group);
        }
    }
    #[cfg(not(unix))]
    let _ = pid;
}

pub(super) fn terminate_child(child: &mut Child) {
    #[cfg(unix)]
    {
        let pgid = format!("-{}", child.id());
        signal_process("-TERM", &pgid);
        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        signal_process("-KILL", &pgid);
    }
    // Ends the child and everything it started. Not run on a Windows computer yet.
    #[cfg(windows)]
    let _ = background_command("taskkill")
        .args(["/PID", &child.id().to_string(), "/T", "/F"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    let _ = child.kill();
    let _ = child.wait();
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::process::CommandExt;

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
        let alive = |g: &str| signal_process("-0", g);
        assert!(alive(&group), "the helper outlives its leader");
        stop_leftover_group(leader.id());
        assert!(!alive(&group), "the helper is stopped");
    }
}
