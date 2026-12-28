//! The `restore_backup` command: "Restore…" in Settings → Backups. The window has shown what would change, the owner
//! typed the word, and the local server gave a key for it; without that key `manage.py restore_backup` does nothing.

use crate::config::RELEASES_URL;
use crate::supervisor::{RestoreOutcome, RestoreRequest, RestoreState};
use crate::updater::{require_main_origin, AppState};
use crate::{links, navigate_main, pop_window, SPLASH};
use std::sync::atomic::{AtomicBool, Ordering};
use tauri::Manager;

static RESTORING: AtomicBool = AtomicBool::new(false);

/// Closing the app waits while a restore is under way.
pub fn restoring() -> bool {
    RESTORING.load(Ordering::SeqCst)
}

struct Busy;

impl Busy {
    fn begin() -> Option<Self> {
        (!RESTORING.swap(true, Ordering::SeqCst)).then_some(Busy)
    }
}

impl Drop for Busy {
    fn drop(&mut self) {
        RESTORING.store(false, Ordering::SeqCst);
    }
}

#[tauri::command]
pub async fn restore_backup(
    app: tauri::AppHandle,
    window: tauri::WebviewWindow,
    request: RestoreRequest,
) -> Result<RestoreOutcome, String> {
    require_main_origin(&window, &app.state::<AppState>(), false)?;
    let busy = Busy::begin().ok_or("A restore is already under way.")?;
    let handle = app.clone();
    let result = tauri::async_runtime::spawn_blocking(move || {
        let state = handle.state::<AppState>();
        let before = state.runtime.lock().ok().and_then(|rt| rt.server_url.clone());
        let result = run(&state, &request);
        if let Some(address) = next_address(before.as_deref(), result.as_ref()) {
            links::close_all(&handle);
            pop_window::close_all(&handle); // They show records of the copy that was in use before.
            navigate_main(&handle, &address);
        }
        result
    })
    .await
    .map_err(|e| format!("The restore did not finish: {e}"))
    .and_then(|r| r);
    drop(busy);
    if app.get_webview_window("main").is_none() {
        app.exit(0); // Closed meanwhile; closing waited for this.
    }
    result
}

fn run(state: &AppState, request: &RestoreRequest) -> Result<RestoreOutcome, String> {
    let busy = || "The app is busy; try again. Nothing was changed.".to_string();
    let mut guard = state.supervisor.lock().map_err(|_| busy())?;
    let sup = guard.as_mut().ok_or("The app is closing. Nothing was changed.")?;
    let result = sup.restore_backup(request);
    if result.is_err() {
        sup.stop();
    }
    let mut rt = state.runtime.lock().map_err(|_| busy())?;
    rt.restore_available = sup.restore_available();
    match result {
        Ok(outcome) => {
            rt.server_url = Some(outcome.server_url.clone());
            Ok(outcome)
        }
        Err(err) => {
            rt.server_url = None;
            rt.startup_error = Some(err.message.clone());
            rt.releases_url = err.releases_url.or(Some(RELEASES_URL.into()));
            rt.status_message = "Startup failed".into();
            Err(err.message)
        }
    }
}

/// Where the main window goes afterwards. None: it stays, and the restore window says why nothing was restored.
fn next_address(before: Option<&str>, result: Result<&RestoreOutcome, &String>) -> Option<String> {
    match result {
        Err(_) => Some(SPLASH.into()),
        Ok(o) if o.state == RestoreState::Failed && before == Some(o.server_url.as_str()) => None,
        Ok(o) => Some(format!("{}/settings?section=backups", o.server_url.trim_end_matches('/'))),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn outcome(state: RestoreState) -> RestoreOutcome {
        RestoreOutcome { state, message: None, server_url: "http://127.0.0.1:4200".into() }
    }

    #[test]
    fn the_window_stays_only_when_nothing_was_restored_and_the_address_is_the_same() {
        let here = Some("http://127.0.0.1:4200");
        let backups = Some("http://127.0.0.1:4200/settings?section=backups".to_string());
        assert_eq!(next_address(here, Ok(&outcome(RestoreState::Failed))), None);
        assert_eq!(next_address(Some("http://127.0.0.1:4100"), Ok(&outcome(RestoreState::Failed))), backups);
        assert_eq!(next_address(here, Ok(&outcome(RestoreState::Done))), backups);
        assert_eq!(next_address(here, Ok(&outcome(RestoreState::Restarted))), backups);
        assert_eq!(next_address(here, Err(&"no".into())), Some(SPLASH.to_string()));
    }

    #[test]
    fn only_one_restore_at_a_time_and_closing_waits_for_it() {
        let first = Busy::begin().unwrap();
        assert!(restoring() && Busy::begin().is_none());
        drop(first);
        assert!(!restoring());
    }
}
