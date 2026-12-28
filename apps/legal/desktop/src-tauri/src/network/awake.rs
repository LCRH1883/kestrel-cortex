//! While the app is shared this computer does not go to sleep by itself; its display may. Ends when dropped, and with
//! the app if that is stopped from outside.

pub use system::Awake;

#[cfg(unix)]
mod system {
    use crate::supervisor::background_command;
    use std::process::{Child, Command, Stdio};

    pub struct Awake(Child);

    impl Awake {
        pub fn begin() -> Option<Self> {
            let mut command = keeper(std::process::id());
            command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().ok().map(Self)
        }
    }

    impl Drop for Awake {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }

    #[cfg(target_os = "macos")]
    fn keeper(app: u32) -> Command {
        let mut command = background_command("/usr/bin/caffeinate");
        command.args(["-i", "-w", &app.to_string()]);
        command
    }

    #[cfg(not(target_os = "macos"))]
    fn keeper(app: u32) -> Command {
        let mut command = background_command("systemd-inhibit");
        command.args(["--what=idle", "--who=Cortex Case", "--why=Shared on the network", "--mode=block"]);
        // Runs for as long as the app does.
        command.args(["tail", &format!("--pid={app}"), "-f", "/dev/null"]);
        command
    }
}

#[cfg(windows)]
mod system {
    use std::sync::mpsc::{channel, Sender};
    use windows_sys::Win32::System::Power::{SetThreadExecutionState, ES_CONTINUOUS, ES_SYSTEM_REQUIRED};

    /// Windows ties the wish to the thread that made it, so one waits for as long as it holds.
    pub struct Awake(#[allow(dead_code)] Sender<()>);

    impl Awake {
        pub fn begin() -> Option<Self> {
            let (keep, ended) = channel::<()>();
            std::thread::Builder::new()
                .name("stay-awake".into())
                .spawn(move || {
                    // SAFETY: plain calls without pointers.
                    unsafe { SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) };
                    let _ = ended.recv();
                    // SAFETY: as above.
                    unsafe { SetThreadExecutionState(ES_CONTINUOUS) };
                })
                .ok()?;
            Some(Self(keep))
        }
    }
}
