//! Hands a web address to the system's browser. `links.rs` has checked the address; no shell ever sees it.

use tauri::{AppHandle, Url};

pub fn open(app: &AppHandle, url: &Url) {
    #[cfg(debug_assertions)]
    if app.config().identifier == crate::SYNTHETIC {
        return record(app, url);
    }
    let address = url.to_string();
    #[cfg(not(windows))]
    std::thread::spawn(move || {
        let _ = command(&address).status();
    });
    #[cfg(windows)]
    {
        // Later, not inside the web view's own call: Windows may handle other messages before it answers.
        let app = app.clone();
        tauri::async_runtime::spawn(async move { app.run_on_main_thread(move || shell_open(&address)) });
    }
    #[cfg(not(windows))]
    let _ = app;
}

#[cfg(target_os = "macos")]
fn command(address: &str) -> std::process::Command {
    let mut cmd = std::process::Command::new("/usr/bin/open");
    cmd.arg(address);
    cmd
}

#[cfg(all(unix, not(target_os = "macos")))]
fn command(address: &str) -> std::process::Command {
    let mut cmd = std::process::Command::new("xdg-open");
    #[cfg(target_os = "linux")]
    crate::appimage_env::outside(&mut cmd);
    // Not the app's own folder: an AppImage could not close while another program is still in it.
    cmd.current_dir("/").arg(address);
    cmd
}

#[cfg(windows)]
fn shell_open(address: &str) {
    use windows_sys::Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL};
    let wide: Vec<u16> = address.encode_utf16().chain([0]).collect();
    let null = std::ptr::null;
    // SAFETY: the address ends with a zero and outlives the call; every other pointer may be null.
    unsafe { ShellExecuteW(std::ptr::null_mut(), null(), wide.as_ptr(), null(), null(), SW_SHOWNORMAL) };
}

/// The test copy of the app writes the address down instead.
#[cfg(debug_assertions)]
fn record(app: &AppHandle, url: &Url) {
    use std::io::Write;
    use tauri::Manager;
    let file = app.state::<crate::AppState>().data_dir.join("opened-links.txt");
    if let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(file) {
        let _ = writeln!(file, "{url}");
    }
}

#[cfg(all(test, unix))]
mod tests {
    #[test]
    fn the_address_is_one_argument() {
        let address = "https://example.com/a?b=1&c=$(x);%20'";
        let cmd = super::command(address);
        assert_eq!(cmd.get_args().collect::<Vec<_>>(), [address]);
    }
}
