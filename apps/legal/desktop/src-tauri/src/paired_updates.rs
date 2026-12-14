//! Only the bundled panel can start a paired operation. The local web app can
//! show that panel, but can never pass it a command, file path or host.
use crate::{config::resolve_data_dir, desktop_updates, updater::AppState};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::Mutex,
};
use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

const PANEL: &str = "paired-updates";
const ASSET: &str = "tauri://localhost/updates.html";
static PROCESS: Mutex<Option<std::process::Child>> = Mutex::new(None);

fn root() -> Option<PathBuf> {
    let path = dirs::data_dir()?.join("Cortex Case Updater");
    (cfg!(target_os = "macos")
        && path.join("operate").is_file()
        && path.join("bin/update.py").is_file())
    .then_some(path)
}

pub fn configured(state: &AppState) -> bool {
    !state.updater_configured
        && !desktop_updates::feed_requested()
        && state.mode == "desktop"
        && state.data_dir == resolve_data_dir(None)
        && root().is_some()
}

#[cfg(target_os = "macos")]
pub fn install_menu(app: &AppHandle) -> tauri::Result<()> {
    let state = app.state::<AppState>();
    if !state.updater_configured && !configured(&state) {
        return Ok(());
    }
    // The operator relaunches the new bundle with this flag while it is
    // waiting for sync. Opening the panel never authorizes an installation.
    if std::env::args_os().any(|arg| arg == "--show-updates") {
        if let Err(error) = show(app) {
            eprintln!("{error}");
        }
    }
    if let Some(menu) = app.menu() {
        if let Some(application) = menu
            .items()?
            .first()
            .and_then(|item| item.as_submenu().cloned())
        {
            let item = tauri::menu::MenuItem::with_id(
                app,
                PANEL,
                "Check for Updates…",
                true,
                None::<&str>,
            )?;
            application.insert(&item, 1)?;
            app.on_menu_event(|handle, event| {
                if event.id().as_ref() == PANEL {
                    if let Err(error) = show(handle) {
                        eprintln!("{error}");
                    }
                }
            });
        }
    }
    Ok(())
}

fn show(app: &AppHandle) -> Result<(), String> {
    if app.state::<AppState>().updater_configured {
        return desktop_updates::show(app, false);
    }
    if !configured(&app.state::<AppState>()) {
        return Err("Updates are not configured.".into());
    }
    if let Some(panel) = app.get_webview_window(PANEL) {
        let _ = panel.unminimize();
        panel.show().map_err(|e| e.to_string())?;
        return panel.set_focus().map_err(|e| e.to_string());
    }
    WebviewWindowBuilder::new(app, PANEL, WebviewUrl::App("updates.html".into()))
        .title("Cortex Case Updates")
        .inner_size(526.0, 482.0)
        .min_inner_size(460.0, 460.0)
        .on_navigation(|url| url.as_str() == ASSET)
        .center()
        .build()
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
pub async fn show_updates(app: AppHandle, window: WebviewWindow, choose_file: Option<bool>) -> Result<(), String> {
    if window.label() != "main" {
        return Err("Open updates from the main window.".into());
    }
    if choose_file == Some(true) && cfg!(target_os = "macos") && app.state::<AppState>().updater_configured {
        return desktop_updates::show(&app, true);
    }
    show(&app)
}

#[derive(Deserialize, PartialEq, Debug)]
#[serde(rename_all = "lowercase")]
pub enum Action {
    Read,
    History,
    Check,
    Backup,
    Restart,
    Update,
}

fn trusted(label: &str, url: &str) -> bool {
    label == PANEL && url == ASSET
}

#[tauri::command]
pub async fn paired_update_panel(window: WebviewWindow, action: Action) -> Result<Value, String> {
    let url = window.url().map_err(|e| e.to_string())?;
    if !trusted(window.label(), url.as_str()) || !configured(&window.state::<AppState>()) {
        return Err("Open the built-in updates panel first.".into());
    }
    let dir = root().ok_or("Updater is unavailable.")?;
    tauri::async_runtime::spawn_blocking(move || operate(&dir, action))
        .await
        .map_err(|_| "The update operation was interrupted.".to_string())?
}

fn arguments(action: Action, previous: &Value) -> Result<Vec<String>, String> {
    let operation = match action {
        Action::Check => "check",
        Action::Backup => "backup",
        Action::Restart => "restart",
        Action::Update => "update",
        _ => return Err("Unknown operation.".into()),
    };
    let mut args = vec!["--panel".into(), operation.into()];
    if action == Action::Update {
        let sha = previous["sha"].as_str().unwrap_or("");
        if previous["action"] != "check"
            || previous["status"] != "done"
            || previous["available"] != true
            || previous["ci"] != "success"
            || sha.len() != 40
            || !sha.bytes().all(|b| b.is_ascii_hexdigit())
        {
            return Err("Check for an approved release before installing.".into());
        }
        args.push(sha.into());
    }
    Ok(args)
}

fn operate(dir: &Path, action: Action) -> Result<Value, String> {
    if action == Action::History {
        let history = fs::read_to_string(dir.join("history.log")).unwrap_or_default();
        return Ok(json!({"lines": history.lines().rev().take(100).collect::<Vec<_>>()}));
    }
    let mut process = PROCESS.lock().map_err(|_| "The updater is busy.")?;
    let mut running = false;
    if let Some(child) = process.as_mut() {
        running = child
            .try_wait()
            .map_err(|_| "Could not check progress.")?
            .is_none();
        if !running {
            *process = None;
        }
    }
    let path = dir.join("panel.json");
    let previous = fs::read(&path)
        .ok()
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .unwrap_or(Value::Null);
    // The newly installed app can rejoin an update started by its predecessor.
    if !running && previous["status"] == "running" {
        if let Ok(file) = fs::File::open(dir.join("operator.lock")) {
            running = matches!(file.try_lock(), Err(std::fs::TryLockError::WouldBlock));
        }
    }
    if action == Action::Read {
        if !running && previous["status"] == "running" {
            return Err(
                "The update was interrupted. Check the update history before retrying.".into(),
            );
        }
        return Ok(json!({"running": running, "result": previous}));
    }
    if running {
        return Err("Another operation is already running.".into());
    }
    let args = arguments(action, &previous)?;
    // Inherit the app's network access. A separate process group, no open
    // pipes and a working directory outside the bundle let the updater keep
    // running through a normal app quit and bundle replacement.
    let mut command = Command::new("/usr/bin/caffeinate");
    command
        .arg("-i")
        .arg(dir.join("operate"))
        .args(args)
        .current_dir(dir)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    if path.exists() {
        fs::remove_file(path).map_err(|_| "Could not reset progress.")?;
    }
    *process = Some(
        command
            .spawn()
            .map_err(|_| "Could not start the updater. Try again.")?,
    );
    Ok(json!({"running":true}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn operations_are_restricted_to_one_bundled_window() {
        assert!(trusted(PANEL, ASSET));
        assert!(!trusted("main", ASSET));
        assert!(!trusted(PANEL, "http://127.0.0.1:8000/updates.html"));
        assert!(!trusted(PANEL, "tauri://localhost/index.html"));
        assert!(serde_json::from_str::<Action>(r#""stop""#).is_err());
    }

    #[test]
    #[cfg(target_os = "macos")]
    fn helper_finishes_after_parent_quits() {
        use std::{os::unix::fs::PermissionsExt, time::Duration};
        const TEST_DIR: &str = "CORTEX_TEST_HELPER_DIR";
        if let Some(dir) = std::env::var_os(TEST_DIR) {
            operate(Path::new(&dir), Action::Check).unwrap();
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let helper = dir.path().join("operate");
        fs::write(
            &helper,
            "#!/bin/sh\nset -e\ntest \"$*\" = '--panel check'\nsleep 1\ntouch done\n",
        )
        .unwrap();
        fs::set_permissions(&helper, fs::Permissions::from_mode(0o700)).unwrap();
        let status = Command::new(std::env::current_exe().unwrap())
            .arg("paired_updates::tests::helper_finishes_after_parent_quits")
            .arg("--exact")
            .env(TEST_DIR, dir.path())
            .status()
            .unwrap();
        assert!(status.success());
        for _ in 0..50 {
            if dir.path().join("done").exists() {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        panic!("Background operation did not complete");
    }

    #[test]
    fn install_requires_a_completed_check_and_pins_the_commit() {
        let mut report = json!({"action":"check","status":"done","ci":"success",
            "available":true,"sha":"a".repeat(40)});
        let args = arguments(Action::Update, &report).unwrap();
        assert_eq!(args[2], "a".repeat(40));
        for (key, value) in [
            ("available", json!(false)),
            ("ci", json!("pending")),
            ("sha", json!("--flag")),
            ("status", json!("failed")),
        ] {
            let before = report[key].clone();
            report[key] = value;
            assert!(arguments(Action::Update, &report).is_err());
            report[key] = before;
        }
    }
}
