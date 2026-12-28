use crate::config::RELEASES_URL;
use crate::supervisor::RuntimeSupervisor;
use crate::support::{build_support_bundle, SupportBundleResult};
use serde::Serialize;
use std::path::PathBuf;
use std::sync::Mutex;
use tauri::{AppHandle, Manager, State};

pub const UNCONFIGURED_PUBKEY_PLACEHOLDER: &str = "UNCONFIGURED_DEV_BUILD_PUBKEY";
pub const UNCONFIGURED_KEY_MSG: &str =
    "Release signing key is not configured in this development build.";

pub struct AppState {
    pub version: String,
    pub mode: String,
    pub data_dir: PathBuf,
    pub updater_configured: bool,
    pub runtime: Mutex<RuntimeStatus>,
    pub supervisor: Mutex<Option<RuntimeSupervisor>>,
}

#[derive(Debug, Clone)]
pub struct RuntimeStatus {
    pub server_url: Option<String>,
    pub status_message: String,
    pub startup_error: Option<String>,
    pub releases_url: Option<String>,
    /// An upgrade failed with exit 6: the recovery screen offers restoring the pre-upgrade restore point.
    pub restore_available: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct DesktopInfo {
    pub is_desktop: bool,
    pub version: String,
    pub mode: String,
    pub data_dir: String,
    pub server_url: Option<String>,
    pub updater_configured: bool,
    pub paired_updater: bool,
    /// "mac", "windows", "appimage" or "deb"; null when this copy takes no update file.
    pub installed_as: Option<&'static str>,
    pub status_message: String,
    pub startup_error: Option<String>,
    pub releases_url: Option<String>,
    pub restore_available: bool,
}

/// Returns true only when a real, non-placeholder minisign public key is configured.
pub fn is_updater_key_configured(pubkey: Option<&str>) -> bool {
    match pubkey.map(|s| s.trim()) {
        None | Some("") => false,
        Some(k) if k == UNCONFIGURED_PUBKEY_PLACEHOLDER => false,
        Some(k) if k.starts_with("UNCONFIGURED") || k.starts_with("REPLACE_ME") => false,
        Some(_) => true,
    }
}

/// Resolve the configured updater public key from compile-time `TAURI_UPDATER_PUBKEY`
/// or `tauri.conf.json` plugin config.
pub fn resolved_updater_pubkey(app: &AppHandle) -> Option<String> {
    if let Some(env_key) = option_env!("TAURI_UPDATER_PUBKEY") {
        if is_updater_key_configured(Some(env_key)) {
            return Some(env_key.trim().to_string());
        }
    }
    let cfg_key = app
        .config()
        .plugins
        .0
        .get("updater")
        .and_then(|v| v.get("pubkey"))
        .and_then(|v| v.as_str());
    if is_updater_key_configured(cfg_key) {
        return cfg_key.map(|s| s.trim().to_string());
    }
    None
}

#[tauri::command]
pub fn desktop_info(window: tauri::WebviewWindow, state: State<'_, AppState>) -> Result<DesktopInfo, String> {
    require_main_origin(&window, &state, true)?;
    let rt = state.runtime.lock().expect("runtime state lock poisoned");
    Ok(DesktopInfo {
        is_desktop: true,
        version: state.version.clone(),
        mode: state.mode.clone(),
        data_dir: state.data_dir.to_string_lossy().to_string(),
        server_url: rt.server_url.clone(),
        updater_configured: state.updater_configured,
        paired_updater: crate::paired_updates::configured(&state),
        installed_as: crate::desktop_updates::installed_as(window.app_handle()),
        status_message: rt.status_message.clone(),
        startup_error: rt.startup_error.clone(),
        restore_available: rt.restore_available,
        releases_url: rt
            .releases_url
            .clone()
            .or_else(|| rt.startup_error.as_ref().map(|_| RELEASES_URL.to_string())),
    })
}

#[tauri::command]
pub fn create_support_bundle(window: tauri::WebviewWindow, state: State<'_, AppState>) -> Result<SupportBundleResult, String> {
    require_main_origin(&window, &state, true)?;
    let server_url = state
        .runtime
        .lock()
        .expect("runtime state lock poisoned")
        .server_url
        .clone();
    build_support_bundle(&state.data_dir, &state.version, server_url.as_deref())
}

pub(crate) fn require_main_origin(window: &tauri::WebviewWindow, state: &AppState, allow_splash: bool) -> Result<(), String> {
    let url = window.url().map_err(|err| err.to_string())?;
    let runtime = state.runtime.lock().map_err(|_| "Desktop state is unavailable.")?;
    let backend = runtime.server_url.as_deref().and_then(|url| tauri::Url::parse(url).ok());
    if is_main_origin(window.label(), &url, backend.as_ref(), allow_splash) {
        Ok(())
    } else {
        Err("Open the active Cortex Case workspace before using this desktop action.".into())
    }
}

fn is_main_origin(label: &str, url: &tauri::Url, backend: Option<&tauri::Url>, allow_splash: bool) -> bool {
    label == "main" && (backend.is_some_and(|backend| url.origin() == backend.origin())
        || (allow_splash && matches!(url.as_str(), "tauri://localhost/" | "tauri://localhost/index.html"
            | "http://tauri.localhost/" | "http://tauri.localhost/index.html")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn main_commands_require_the_active_backend_port_or_the_bundled_splash() {
        let active = tauri::Url::parse("http://127.0.0.1:15188/").unwrap();
        let draft = active.join("/c/C1/drafts/1").unwrap();
        let other_port = tauri::Url::parse("http://127.0.0.1:15187/").unwrap();
        let splash = tauri::Url::parse("tauri://localhost/index.html").unwrap();
        assert!(is_main_origin("main", &draft, Some(&active), false));
        assert!(!is_main_origin("main", &other_port, Some(&active), true));
        assert!(!is_main_origin("other-window", &draft, Some(&active), true));
        assert!(!is_main_origin("main", &splash, None, false));
        assert!(is_main_origin("main", &splash, None, true));
    }

    #[test]
    fn updater_key_check_rejects_empty_and_placeholders() {
        assert!(!is_updater_key_configured(None));
        assert!(!is_updater_key_configured(Some("")));
        assert!(!is_updater_key_configured(Some("   ")));
        assert!(!is_updater_key_configured(Some(UNCONFIGURED_PUBKEY_PLACEHOLDER)));
        assert!(!is_updater_key_configured(Some("REPLACE_ME_WITH_MINISIGN_PUBKEY")));
        assert!(is_updater_key_configured(Some("dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWdu")));
    }
}
