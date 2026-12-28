//! An item in a window of its own: the web app's `/pop/…` pages. Only the main window may open or close one, only on
//! the running workspace's own address. The new window gets no desktop commands (capabilities name "main" only) and
//! closes with the main window.

use std::hash::{DefaultHasher, Hash, Hasher};

use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

use crate::links::{self, Place, Workspace};
use crate::updater::{require_main_origin, AppState};

const PREFIX: &str = "pop-";

/// The full address of a pop-out page, or nothing for any other address.
fn pop_address(main: &Url, path: &str) -> Option<Url> {
    if !path.starts_with("/pop/") {
        return None;
    }
    let url = main.join(path).ok()?;
    (url.origin() == main.origin() && url.path().starts_with("/pop/")).then_some(url)
}

/// One window per item: asking again brings the same window to the front.
fn label(url: &Url) -> String {
    let mut hash = DefaultHasher::new();
    url.path().hash(&mut hash);
    format!("{PREFIX}{:016x}", hash.finish())
}

fn asked(app: &AppHandle, window: &WebviewWindow, path: &str) -> Result<Url, String> {
    require_main_origin(window, &app.state::<AppState>(), false)?;
    let main = window.url().map_err(|e| e.to_string())?;
    pop_address(&main, path).ok_or_else(|| "This item cannot open in a window of its own.".into())
}

fn to_front(window: &WebviewWindow) -> Result<(), String> {
    let _ = window.unminimize();
    window.show().map_err(|e| e.to_string())?;
    window.set_focus().map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn open_pop_window(app: AppHandle, window: WebviewWindow, path: String, width: f64, height: f64) -> Result<(), String> {
    let url = asked(&app, &window, &path)?;
    let label = label(&url);
    if let Some(open) = app.get_webview_window(&label) {
        return to_front(&open);
    }
    let builder = WebviewWindowBuilder::new(&app, &label, WebviewUrl::External(url))
        .title("Cortex Case")
        .inner_size(width.clamp(420.0, 1600.0), height.clamp(360.0, 1400.0))
        .min_inner_size(420.0, 360.0)
        .on_document_title_changed(|window, title| {
            let _ = window.set_title(&title);
        });
    let place = Place { app: app.clone(), label, workspace: Workspace::Own };
    links::with_rules(builder, place).build().map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
pub async fn close_pop_window(app: AppHandle, window: WebviewWindow, path: String) -> Result<(), String> {
    let url = asked(&app, &window, &path)?;
    match app.get_webview_window(&label(&url)) {
        Some(open) => open.close().map_err(|e| e.to_string()),
        None => Ok(()),
    }
}

/// A link followed in a separate window opens in the main one, which then comes forward.
#[tauri::command]
pub async fn show_main_window(app: AppHandle, window: WebviewWindow) -> Result<(), String> {
    require_main_origin(&window, &app.state::<AppState>(), false)?;
    to_front(&window)
}

/// Without this the app would stay alive, with no main window, for as long as a separate window is open.
pub fn close_all(app: &AppHandle) {
    for (label, window) in app.webview_windows() {
        if label.starts_with(PREFIX) {
            let _ = window.close();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_pop_pages_of_the_open_workspace_get_a_window() {
        let main = Url::parse("http://127.0.0.1:15188/c/C1/evidence/EV-1").unwrap();
        let url = pop_address(&main, "/pop/C1/file/EV-1?from=w").unwrap();
        assert_eq!(url.as_str(), "http://127.0.0.1:15188/pop/C1/file/EV-1?from=w");
        for other in ["/c/C1/evidence", "//example.com/pop/x", "https://example.com/pop/x", "/pop/../settings", "pop/x", ""] {
            assert!(pop_address(&main, other).is_none(), "{other}");
        }
    }

    #[test]
    fn an_item_keeps_one_window_whoever_asked_for_it() {
        let main = Url::parse("http://127.0.0.1:15188/").unwrap();
        let of = |path: &str| label(&pop_address(&main, path).unwrap());
        assert_eq!(of("/pop/C1/file/EV-1?from=a"), of("/pop/C1/file/EV-1?from=b"));
        assert_ne!(of("/pop/C1/file/EV-1"), of("/pop/C1/file/EV-2"));
    }
}
