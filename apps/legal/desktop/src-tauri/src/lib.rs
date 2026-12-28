#[cfg(target_os = "linux")]
mod appimage_env;
mod browser;
pub mod config;
mod desktop_updates;
mod downloads;
pub mod key_store;
pub mod last_port;
pub mod launchd;
mod links;
mod network;
pub mod open_file;
mod paired_updates;
mod pop_window;
pub mod plain_path;
mod restore_window;
pub mod supervisor;
pub mod support;
pub mod updater;

use crate::config::DesktopConfig;
use crate::network::clean_name;
use crate::open_file::{check_edited_file, open_file_in_default_app};
use crate::supervisor::RuntimeSupervisor;
use crate::updater::{create_support_bundle, desktop_info, AppState, RuntimeStatus};
use std::sync::Mutex;
use tauri::{Manager, RunEvent};

fn initial_state(cfg: DesktopConfig, version: String, updater_configured: bool) -> AppState {
    AppState {
        version,
        mode: if cfg.is_dev_override() {
            "desktop-dev"
        } else {
            "desktop"
        }
        .into(),
        data_dir: cfg.data_dir.clone(),
        updater_configured,
        runtime: Mutex::new(RuntimeStatus {
            server_url: None,
            status_message: "Starting Cortex Case…".into(),
            startup_error: None,
            releases_url: None,
            restore_available: false,
        }),
        supervisor: Mutex::new(Some(RuntimeSupervisor::new(cfg))),
    }
}

/// Linux ends a session by asking each program to stop. Without this the app would vanish and leave its database and
/// server running; closing the usual way stops them first.
#[cfg(target_os = "linux")]
fn close_when_asked(app: tauri::AppHandle) {
    use std::sync::atomic::{AtomicBool, Ordering};
    static ASKED: AtomicBool = AtomicBool::new(false);
    const SIGHUP: i32 = 1;
    const SIGINT: i32 = 2;
    const SIGTERM: i32 = 15;
    for signal in [SIGHUP, SIGINT, SIGTERM] {
        // SAFETY: the action only sets an atomic flag, which is allowed inside a signal handler.
        let _ = unsafe { signal_hook_registry::register(signal, || ASKED.store(true, Ordering::Relaxed)) };
    }
    std::thread::spawn(move || {
        while !ASKED.load(Ordering::Relaxed) {
            std::thread::sleep(std::time::Duration::from_millis(200));
        }
        app.exit(0);
    });
}

pub fn run() {
    // A request from this app's own server or worker: no window, no second instance.
    if std::env::args_os().nth(1).is_some_and(|arg| arg == key_store::COMMAND) {
        return key_store::run_command();
    }
    let mut context = tauri::generate_context!();
    // Release verification never opens the local database, starts services or
    // sends arguments to a running end-user instance.
    let mut args = std::env::args_os().skip(1);
    let command = args.next().unwrap_or_default();
    if command == "--check-update-feed" || command == "--check-update-package" {
        context.config_mut().app.windows.clear();
        let app = tauri::Builder::default()
            .plugin(tauri_plugin_updater::Builder::new().build())
            .build(context)
            .expect("Unable to initialize release verification");
        let result = if command == "--check-update-feed" {
            tauri::async_runtime::block_on(desktop_updates::verify_feed(app.handle()))
        } else {
            desktop_updates::verify_package(app.handle(), args.next())
        };
        if let Err(error) = result {
            eprintln!("{error}");
            std::process::exit(1);
        }
        println!("Verified the signed desktop update for this version.");
        return;
    }

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.unminimize();
                let _ = win.show();
                let _ = win.set_focus();
            }
        }))
        .plugin(tauri_plugin_updater::Builder::new().build())
        .setup(|app| {
            open_main_window(app.handle())?;
            let resource_dir = app.path().resource_dir().ok();
            let mut cfg = if app.config().identifier == SYNTHETIC {
                DesktopConfig::synthetic(resource_dir.as_deref())?
            } else {
                DesktopConfig::from_env(resource_dir.as_deref())
            };
            cfg.key_store_helper = std::env::current_exe().ok();
            // Finish or undo an interrupted replacement. Never blocks startup.
            let notice = desktop_updates::recover_interrupted(&cfg, &app.package_info().version.to_string());
            let updater_configured = desktop_updates::configured(app.handle());
            let state = initial_state(
                cfg,
                app.package_info().version.to_string(),
                updater_configured,
            );
            app.manage(network::Network::new(&state));
            app.manage(state);
            app.manage(desktop_updates::Session::new(notice));
            #[cfg(target_os = "macos")]
            paired_updates::install_menu(app.handle())?;
            #[cfg(target_os = "linux")]
            close_when_asked(app.handle().clone());

            let handle = app.handle().clone();
            std::thread::spawn(move || {
                let state = handle.state::<AppState>();
                if let Ok(ready) = start_services(&state, false) {
                    // Services passed readiness: the retained previous bundle can go.
                    desktop_updates::confirm_replacement(&state.data_dir, &state.version);
                    navigate_main(&handle, &ready.server_url);
                }
                // One watchdog for the app's lifetime, including a successful retry.
                watch_services(handle);
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            desktop_info,
            paired_updates::show_updates,
            paired_updates::paired_update_panel,
            desktop_updates::check_for_update,
            desktop_updates::install_update,
            desktop_updates::choose_update,
            desktop_updates::update_progress,
            desktop_updates::open_checked_package,
            create_support_bundle,
            open_file_in_default_app,
            check_edited_file,
            restart_services,
            restore_pending_upgrade,
            restore_window::restore_backup,
            pop_window::open_pop_window,
            pop_window::close_pop_window,
            pop_window::show_main_window,
            network::commands::share_status,
            network::commands::share_set,
            network::commands::share_invite,
            network::commands::share_cancel_invite,
            network::commands::share_remove,
            network::commands::connect_list,
            network::commands::connect_add,
            network::commands::connect_open,
            network::commands::connect_address,
            network::commands::connect_forget,
        ])
        .on_window_event(|window, event| {
            if window.label() == "main" && matches!(event, tauri::WindowEvent::Destroyed) {
                pop_window::close_all(window.app_handle());
                links::close_all(window.app_handle());
                network::window::close_all(window.app_handle());
            }
            if matches!(event, tauri::WindowEvent::Destroyed) {
                links::closed(window.label());
                network::window::closed(window.app_handle(), window.label());
            }
        })
        .build(context)
        .expect("error while building Cortex Case desktop application");

    app.run(|app_handle, event| match event {
        RunEvent::ExitRequested { api, code: None, .. }
            if app_handle.state::<desktop_updates::Session>().replacing() || restore_window::restoring() => {
                api.prevent_exit();
            }
        RunEvent::ExitRequested { .. } | RunEvent::Exit => {
            if let Some(st) = app_handle.try_state::<AppState>() {
                if let Ok(mut guard) = st.supervisor.lock() {
                    if let Some(mut sup) = guard.take() {
                        sup.stop();
                    }
                }
            }
        }
        _ => {}
    });
}

/// The window tauri.conf.json describes. Tauri would make it at the same moment, but without the rules for links and
/// files.
fn open_main_window(app: &tauri::AppHandle) -> tauri::Result<()> {
    let config = app.config().app.windows.iter().find(|w| w.label == "main").ok_or(tauri::Error::WindowNotFound)?;
    let place = links::Place { app: app.clone(), label: config.label.clone(), workspace: links::Workspace::Own };
    links::with_rules(tauri::WebviewWindowBuilder::from_config(app, config)?, place).build()?;
    Ok(())
}

const RECOVERY_MESSAGE: &str =
    "Cortex Case couldn't restart its services by itself. Your data is safe. \
Choose Restart Cortex Case, or quit and open it again.";

const SPLASH: &str = "tauri://localhost/index.html";

/// The identifier of a test copy of the app, which has its own data folder, database and settings.
const SYNTHETIC: &str = "io.kestrelcortex.case.synthetic1797839314";

/// Where the workspace runs now. Set before any window is sent there.
fn server_url(app: &tauri::AppHandle) -> Option<tauri::Url> {
    app.try_state::<AppState>()?.runtime.lock().ok()?.server_url.as_deref()?.parse().ok()
}

fn navigate_main(handle: &tauri::AppHandle, url: &str) {
    if let (Some(win), Ok(parsed)) = (handle.get_webview_window("main"), url.parse()) {
        let _ = win.navigate(parsed);
    }
}

/// The launch thread stays alive across retries. Only the Restart command
/// can leave the recovery screen, so a failed upgrade cannot be skipped.
fn watch_services(handle: tauri::AppHandle) {
    loop {
        std::thread::sleep(std::time::Duration::from_secs(5));
        let state = handle.state::<AppState>();
        let destination = {
            let Ok(mut guard) = state.supervisor.lock() else {
                break;
            };
            let Some(sup) = guard.as_mut() else { break }; // The app is closing.
            if state
                .runtime
                .lock()
                .expect("runtime state lock poisoned")
                .startup_error
                .is_some()
            {
                continue;
            }
            let healthy = sup.heal();
            let mut rt = state.runtime.lock().expect("runtime state lock poisoned");
            if !healthy {
                rt.startup_error = Some(RECOVERY_MESSAGE.into());
                rt.server_url = None;
                rt.status_message = "Needs a restart".into();
                SPLASH.to_string()
            } else {
                let Some(url) = sup.server_url() else {
                    continue;
                };
                if rt.server_url.as_deref() == Some(url) {
                    continue;
                }
                rt.server_url = Some(url.to_owned());
                url.to_owned()
            }
        };
        navigate_main(&handle, &destination);
    }
}

#[derive(serde::Serialize)]
struct Restarted {
    server_url: String,
}

/// The Restart button (recovery screen and the reconnecting banner): stop and start every service again.
#[tauri::command]
async fn restart_services(app: tauri::AppHandle, window: tauri::WebviewWindow) -> Result<Restarted, String> {
    updater::require_main_origin(&window, &app.state::<AppState>(), true)?;
    tauri::async_runtime::spawn_blocking(move || start_services(&app.state::<AppState>(), true))
        .await
        .map_err(|e| format!("Could not restart the local services: {e}"))?
}

fn start_services(state: &AppState, restart: bool) -> Result<Restarted, String> {
    let busy = || "The app is busy; try again.".to_string();
    let mut guard = state.supervisor.lock().map_err(|_| busy())?;
    let sup = guard
        .as_mut()
        .ok_or_else(|| "The app is closing.".to_string())?;
    let result = if restart {
        sup.restart_all()
    } else {
        sup.start()
    };
    if result.is_err() {
        // Tear down partially started services, retaining the configuration for Retry.
        sup.stop();
    }
    let mut rt = state.runtime.lock().map_err(|_| busy())?;
    rt.restore_available = sup.restore_available();
    match result {
        Ok(url) => {
            rt.server_url = Some(url.clone());
            rt.startup_error = None;
            rt.releases_url = None;
            rt.status_message = "Ready".into();
            Ok(Restarted { server_url: url })
        }
        Err(err) => {
            let message = if rt.restore_available {
                err.message // Restoring the data comes first; its result names the kept version.
            } else {
                desktop_updates::with_kept_version(&state.data_dir, err.message)
            };
            rt.server_url = None;
            rt.startup_error = Some(message.clone());
            rt.releases_url = err.releases_url;
            rt.status_message = "Startup failed".into();
            Err(message)
        }
    }
}

#[derive(serde::Serialize)]
struct RestoreResult {
    message: String,
}

/// The restore button on the recovery screen, shown only after an upgrade failed with exit 6. Runs only when
/// the user chooses it; the screen stays up and shows the result, and the user then chooses Restart.
#[tauri::command]
async fn restore_pending_upgrade(app: tauri::AppHandle) -> Result<RestoreResult, String> {
    tauri::async_runtime::spawn_blocking(move || restore_pending(&app.state::<AppState>()))
        .await
        .map_err(|e| format!("Could not run the restore: {e}"))?
}

fn restore_pending(state: &AppState) -> Result<RestoreResult, String> {
    let busy = || "The app is busy; try again.".to_string();
    let mut guard = state.supervisor.lock().map_err(|_| busy())?;
    let sup = guard
        .as_mut()
        .ok_or_else(|| "The app is closing.".to_string())?;
    if !sup.restore_available() {
        return Err("There is no failed upgrade to restore. Nothing was changed.".into());
    }
    let result = sup.restore_pending_upgrade();
    let mut rt = state.runtime.lock().map_err(|_| busy())?;
    rt.restore_available = sup.restore_available();
    rt.server_url = None;
    rt.status_message = "Startup failed".into();
    match result {
        Ok(message) => {
            rt.startup_error = Some(message.clone());
            Ok(RestoreResult { message })
        }
        Err(err) => {
            rt.startup_error = Some(err.message.clone());
            rt.releases_url = err.releases_url;
            Err(err.message)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::tempdir;

    #[test]
    fn the_main_window_is_made_once() {
        let config: serde_json::Value = serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let windows = config["app"]["windows"].as_array().unwrap();
        assert_eq!(windows.len(), 1);
        assert_eq!((windows[0]["label"].as_str(), windows[0]["create"].as_bool()), (Some("main"), Some(false)));
    }

    #[test]
    fn retry_recovers_after_failed_first_launch() {
        let dir = tempdir().unwrap();
        let data_dir = dir.path().join("data");
        let url = "http://127.0.0.1:4242";
        let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
        cfg.data_dir = data_dir.clone();
        cfg.dev_url = Some(url.into());
        let state = initial_state(cfg, "test".into(), false);

        fs::write(&data_dir, b"blocks startup").unwrap();
        assert!(start_services(&state, false).is_err());
        assert!(state.runtime.lock().unwrap().startup_error.is_some());
        fs::remove_file(&data_dir).unwrap();
        assert_eq!(start_services(&state, true).unwrap().server_url, url);
        assert_eq!(
            state
                .supervisor
                .lock()
                .unwrap()
                .as_ref()
                .unwrap()
                .server_url(),
            Some(url)
        );
        let rt = state.runtime.lock().unwrap();
        assert_eq!(rt.server_url.as_deref(), Some(url));
        assert!(rt.startup_error.is_none());
        assert!(rt.releases_url.is_none());
    }

    #[test]
    fn restore_is_refused_unless_an_upgrade_failed() {
        let dir = tempdir().unwrap();
        let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
        cfg.data_dir = dir.path().join("data");
        cfg.dev_url = Some("http://127.0.0.1:4242".into());
        let state = initial_state(cfg, "test".into(), false);
        let err = restore_pending(&state).err().unwrap();
        assert!(err.contains("no failed upgrade"));
        assert!(!state.runtime.lock().unwrap().restore_available);
        assert!(!dir.path().join("data").exists());
    }
}
