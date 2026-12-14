//! Run the bundled database as a macOS launchd job for the signed-in user (like Postgres.app and Homebrew do).
//!
//! launchd starts it again at once if it stops unexpectedly, and the system log records who stopped it:
//! `exited due to SIGKILL | sent by zsh[78999]`. The watchdog copies that line into desktop.log, so Settings →
//! Diagnostics names whatever killed the database. No password or extra permission is needed.

use std::path::Path;
use std::process::Command;

/// One job per database port, so a test runtime on another port never touches the real app's job.
pub fn label(port: u16) -> String {
    format!("com.kestrelcortex.case.postgres.{port}")
}

fn xml(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

/// The job file: run `program args…` with `env`, log to `log`, restart after any unexpected stop (a clean
/// shutdown exits 0 and is left stopped).
pub fn plist(label: &str, program: &Path, args: &[String], env: &[(&str, &str)], log: &Path) -> String {
    let mut out = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
         <!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n\
         <plist version=\"1.0\">\n<dict>\n",
    );
    out += &format!("  <key>Label</key><string>{}</string>\n", xml(label));
    out += "  <key>ProgramArguments</key>\n  <array>\n";
    out += &format!("    <string>{}</string>\n", xml(&program.to_string_lossy()));
    for a in args {
        out += &format!("    <string>{}</string>\n", xml(a));
    }
    out += "  </array>\n  <key>EnvironmentVariables</key>\n  <dict>\n";
    for (k, v) in env {
        out += &format!("    <key>{}</key><string>{}</string>\n", xml(k), xml(v));
    }
    out += "  </dict>\n";
    let log = xml(&log.to_string_lossy());
    out += &format!("  <key>StandardOutPath</key><string>{log}</string>\n");
    out += &format!("  <key>StandardErrorPath</key><string>{log}</string>\n");
    out += "  <key>RunAtLoad</key><true/>\n";
    out += "  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>\n";
    out += "  <key>ThrottleInterval</key><integer>2</integer>\n";
    out += "  <key>ExitTimeOut</key><integer>30</integer>\n";
    out += "  <key>ProcessType</key><string>Interactive</string>\n";
    out += "</dict>\n</plist>\n";
    out
}

/// `gui/501`: the signed-in user's launchd domain.
pub fn domain() -> Option<String> {
    let out = Command::new("/usr/bin/id").arg("-u").output().ok()?;
    let uid = String::from_utf8_lossy(&out.stdout).trim().to_string();
    (out.status.success() && uid.chars().all(|c| c.is_ascii_digit()) && !uid.is_empty())
        .then(|| format!("gui/{uid}"))
}

fn launchctl(args: &[&str]) -> Result<String, String> {
    let out = Command::new("/bin/launchctl").args(args).output().map_err(|e| e.to_string())?;
    if out.status.success() {
        Ok(String::from_utf8_lossy(&out.stdout).into_owned())
    } else {
        let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
        Err(if err.is_empty() { format!("launchctl exit {}", out.status) } else { err })
    }
}

pub fn bootstrap(domain: &str, plist_path: &Path) -> Result<(), String> {
    launchctl(&["bootstrap", domain, &plist_path.to_string_lossy()]).map(|_| ())
}

/// Remove the job (launchd stops its process if it still runs). Missing jobs are fine.
pub fn bootout(domain: &str, label: &str) {
    let _ = launchctl(&["bootout", &format!("{domain}/{label}")]);
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct JobState {
    /// The running process, if any.
    pub pid: Option<u32>,
    /// How many times launchd has started it.
    pub runs: u32,
    /// "Killed: 9", or "exit code 1", from the last time it stopped.
    pub last_stop: Option<String>,
}

/// Read `launchctl print` output (top-level `key = value` lines, one tab deep).
pub fn parse_print(text: &str) -> JobState {
    let mut state = JobState::default();
    for line in text.lines() {
        let Some(rest) = line.strip_prefix('\t') else { continue };
        if rest.starts_with('\t') {
            continue;
        }
        let Some((key, value)) = rest.split_once(" = ") else { continue };
        let value = value.trim();
        match key {
            "pid" => state.pid = value.parse().ok(),
            "runs" => state.runs = value.parse().unwrap_or(0),
            "last terminating signal" => state.last_stop = Some(value.to_string()),
            "last exit code" if state.last_stop.is_none() && value != "(never exited)" && value != "0" => {
                state.last_stop = Some(format!("exit code {value}"))
            }
            _ => {}
        }
    }
    state
}

/// The job's state, or None when launchd has no such job.
pub fn print(domain: &str, label: &str) -> Option<JobState> {
    launchctl(&["print", &format!("{domain}/{label}")]).ok().map(|t| parse_print(&t))
}

/// From launchd's log lines, how process `pid` of job `label` ended: "exited due to SIGKILL | sent by zsh[78999],
/// ran for 1026ms".
pub fn parse_exit_line(log: &str, label: &str, pid: u32) -> Option<String> {
    let tag = format!("{label} [{pid}]:] ");
    log.lines()
        .filter_map(|l| l.split_once(&tag).map(|(_, rest)| rest.trim()))
        .filter(|rest| rest.starts_with("exited "))
        .last()
        .map(str::to_string)
}

/// Ask the system log how process `pid` of the job ended (who sent the signal). Takes a second or two.
pub fn exit_reason(label: &str, pid: u32) -> Option<String> {
    // The "[gui/501/label [pid]:]" prefix is not part of eventMessage, so filter on the message and match the
    // prefix in the text.
    let predicate = "process == \"launchd\" AND eventMessage BEGINSWITH \"exited \"";
    let out = Command::new("/usr/bin/log")
        .args(["show", "--last", "10m", "--info", "--debug", "--style", "compact", "--predicate", predicate])
        .output()
        .ok()?;
    parse_exit_line(&String::from_utf8_lossy(&out.stdout), label, pid)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn plist_runs_the_database_and_restarts_it_only_after_an_unexpected_stop() {
        let text = plist(
            "com.kestrelcortex.case.postgres.54329",
            &PathBuf::from("/Applications/Cortex Case.app/Contents/Resources/postgres/bin/postgres"),
            &["-D".into(), "/tmp/test/Library/Application Support/Cortex Case/db".into(), "-k".into(), "".into()],
            &[("LC_ALL", "en_US.UTF-8")],
            &PathBuf::from("/tmp/a&b/postgres.log"),
        );
        assert!(text.contains("<string>com.kestrelcortex.case.postgres.54329</string>"));
        assert!(text.contains("<string>/Applications/Cortex Case.app/Contents/Resources/postgres/bin/postgres</string>"));
        assert!(text.contains("<string></string>"), "the empty -k argument is kept");
        assert!(text.contains("<key>LC_ALL</key><string>en_US.UTF-8</string>"));
        assert!(text.contains("/tmp/a&amp;b/postgres.log"));
        assert!(text.contains("<key>SuccessfulExit</key><false/>"));
        assert_eq!(label(54391), "com.kestrelcortex.case.postgres.54391");
    }

    #[test]
    fn print_output_gives_pid_runs_and_how_it_last_stopped() {
        let text = "gui/501/x = {\n\tactive count = 1\n\tstate = running\n\tenvironment = {\n\t\tpid = 7\n\t}\n\
                    \truns = 2\n\tpid = 80256\n\tlast terminating signal = Killed: 9\n}\n";
        assert_eq!(
            parse_print(text),
            JobState { pid: Some(80256), runs: 2, last_stop: Some("Killed: 9".into()) }
        );
        let stopped = parse_print("\truns = 1\n\tlast exit code = 1\n");
        assert_eq!(stopped, JobState { pid: None, runs: 1, last_stop: Some("exit code 1".into()) });
        assert_eq!(parse_print("\truns = 1\n\tlast exit code = (never exited)\n").last_stop, None);
    }

    #[test]
    fn exit_line_names_who_sent_the_signal() {
        let log = "2026-12-10 00:27:28.236 Df launchd[1:2] [gui/501/L.p [79004]:] xpcproxy spawned with pid 79004\n\
                   2026-12-10 00:27:29.262 Df launchd[1:2] [gui/501/L.p [79004]:] exited due to SIGKILL | sent by zsh[78999], ran for 1026ms\n\
                   2026-12-10 00:27:29.262 Df launchd[1:2] [gui/501/L.p [79004]:] service state: exited\n";
        assert_eq!(
            parse_exit_line(log, "L.p", 79004).as_deref(),
            Some("exited due to SIGKILL | sent by zsh[78999], ran for 1026ms")
        );
        assert_eq!(parse_exit_line(log, "L.p", 1), None);
    }
}
