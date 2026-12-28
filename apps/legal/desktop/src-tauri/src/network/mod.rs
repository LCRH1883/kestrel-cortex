//! "Share on my network": another computer on the same local network opens this app's workspace.
//!
//! The other computer's window talks to a port on its own computer (`tunnel`). From there an encrypted connection, on
//! which each side knows the other's certificate, goes to `listener` here, which passes the bytes on to a second local
//! server (`supervisor/share.rs`). Nothing here reads what is inside. Invite codes, secrets and keys are never logged.

mod addresses;
mod awake;
pub mod commands;
mod connect;
mod host;
mod identity;
mod invite;
mod listener;
mod pairing;
mod store;
mod tls;
mod tunnel;
pub mod window;

pub use connect::Connect;
pub use host::{Host, Progress};
pub use identity::Identity;

use crate::updater::AppState;
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, PoisonError};
use tokio::runtime::Runtime;

/// The two halves: this app for other computers, and other computers' apps for this one.
pub struct Network {
    pub host: Arc<Host>,
    pub connect: Arc<Connect>,
}

impl Network {
    pub fn new(state: &AppState) -> Self {
        let supervisor = lock(&state.supervisor);
        let host = supervisor.as_ref().map(|s| s.share_host()).unwrap_or_else(|| Host::new(&state.data_dir));
        Self { host, connect: Connect::new(&state.data_dir) }
    }
}

/// Its own two threads, so a busy window never holds up a connection.
fn runtime() -> &'static Runtime {
    static RUNTIME: OnceLock<Runtime> = OnceLock::new();
    RUNTIME.get_or_init(|| {
        tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .thread_name("network")
            .enable_all()
            .build()
            .expect("could not start the network threads")
    })
}

/// A panic elsewhere must not end sharing for good: what these locks guard is whole between statements.
fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// A name as another computer sent it, or as someone typed it: one short line that cannot disturb the screen.
pub(crate) fn clean_name(name: &str) -> String {
    let hidden = |c: char| matches!(c, '\u{200B}'..='\u{200F}' | '\u{2028}'..='\u{202E}' | '\u{2060}'..='\u{206F}' | '\u{FEFF}');
    let kept: String = name.chars().filter(|c| !c.is_control() && !hidden(*c)).collect();
    kept.trim().chars().take(60).collect::<String>().trim_end().to_string()
}

/// What the owner calls this computer.
fn computer_name() -> String {
    static NAME: OnceLock<String> = OnceLock::new();
    NAME.get_or_init(|| {
        let name = clean_name(&system_name().unwrap_or_default());
        if name.is_empty() { "Cortex Case".into() } else { name }
    })
    .clone()
}

#[cfg(target_os = "macos")]
fn system_name() -> Option<String> {
    let out = std::process::Command::new("/usr/sbin/scutil").args(["--get", "ComputerName"]).output().ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).into_owned())
}

#[cfg(windows)]
fn system_name() -> Option<String> {
    std::env::var("COMPUTERNAME").ok()
}

#[cfg(target_os = "linux")]
fn system_name() -> Option<String> {
    std::fs::read_to_string("/proc/sys/kernel/hostname").ok()
}

#[cfg(test)]
pub mod made_up;
#[cfg(test)]
mod tests;
