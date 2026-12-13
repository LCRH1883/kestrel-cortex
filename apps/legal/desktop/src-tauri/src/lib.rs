pub mod config;
mod desktop_updates;
pub mod launchd;
pub mod open_file;
mod paired_updates;
pub mod supervisor;
pub mod support;
pub mod updater;

use crate::config::DesktopConfig;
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
        }),
        supervisor: Mutex::new(Some(RuntimeSupervisor::new(cfg))),
    }
}

pub fn run() {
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
            let resource_dir = app.path().resource_dir().ok();
            let cfg = DesktopConfig::from_env(resource_dir.as_deref());
            let updater_configured = desktop_updates::configured(app.handle());
            app.manage(initial_state(
                cfg,
                app.package_info().version.to_string(),
                updater_configured,
            ));
            app.manage(desktop_updates::Session::default());
            #[cfg(target_os = "macos")]
            paired_updates::install_menu(app.handle())?;

            let handle = app.handle().clone();
            std::thread::spawn(move || {
                if let Ok(ready) = start_services(&handle.state::<AppState>(), false) {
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
            create_support_bundle,
            open_file_in_default_app,
            check_edited_file,
            restart_services,
        ])
        .build(context)
        .expect("error while building Cortex Case desktop application");

    app.run(|app_handle, event| match event {
        RunEvent::ExitRequested { api, code: None, .. }
            if app_handle.state::<desktop_updates::Session>().replacing() => {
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

const RECOVERY_MESSAGE: &str =
    "Cortex Case couldn't restart its services by itself. Your data is safe. \
Choose Restart Cortex Case, or quit and open it again.";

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
                "tauri://localhost/index.html".to_string()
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
async fn restart_services(app: tauri::AppHandle) -> Result<Restarted, String> {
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
    match result {
        Ok(url) => {
            rt.server_url = Some(url.clone());
            rt.startup_error = None;
            rt.releases_url = None;
            rt.status_message = "Ready".into();
            Ok(Restarted { server_url: url })
        }
        Err(err) => {
            rt.server_url = None;
            rt.startup_error = Some(err.message.clone());
            rt.releases_url = err.releases_url;
            rt.status_message = "Startup failed".into();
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
}
