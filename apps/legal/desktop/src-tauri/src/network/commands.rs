//! What Settings asks for. Only the main window, on this app's own address, may.

use super::connect::ConnectRow;
use super::host::ShareStatus;
use super::{lock, window, Identity, Network};
use crate::supervisor::RuntimeSupervisor;
use crate::updater::{require_main_origin, AppState};
use std::sync::Arc;
use tauri::{AppHandle, Manager, WebviewWindow};

fn allowed(app: &AppHandle, window: &WebviewWindow) -> Result<(), String> {
    require_main_origin(window, &app.state::<AppState>(), false)
}

/// Files, processes and the network are waited for on a thread that may wait.
async fn work<T: Send + 'static>(app: AppHandle, job: impl FnOnce(&AppHandle) -> Result<T, String> + Send + 'static) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(move || job(&app))
        .await
        .map_err(|_| "This did not finish. Try again.".to_string())?
}

fn supervised<T>(app: &AppHandle, job: impl FnOnce(&mut RuntimeSupervisor) -> Result<T, String>) -> Result<T, String> {
    let state = app.state::<AppState>();
    let mut guard = lock(&state.supervisor);
    job(guard.as_mut().ok_or("The app is closing.")?)
}

fn identity(app: &AppHandle) -> Result<Arc<Identity>, String> {
    supervised(app, |sup| sup.network_identity()).map(Arc::new)
}

#[tauri::command]
pub async fn share_status(app: AppHandle, window: WebviewWindow) -> Result<ShareStatus, String> {
    allowed(&app, &window)?;
    work(app, |app| Ok(app.state::<Network>().host.status())).await
}

#[tauri::command]
pub async fn share_set(app: AppHandle, window: WebviewWindow, on: bool) -> Result<ShareStatus, String> {
    allowed(&app, &window)?;
    work(app, move |app| {
        let network = app.state::<Network>();
        supervised(app, |sup| sup.can_share())?;
        // Before the wait for the services: off means off at once.
        let saved = network.host.set_on(on);
        supervised(app, |sup| {
            sup.share_switched();
            Ok(())
        })?;
        saved.map(|_| network.host.status())
    })
    .await
}

#[tauri::command]
pub async fn share_invite(app: AppHandle, window: WebviewWindow) -> Result<ShareStatus, String> {
    allowed(&app, &window)?;
    work(app, |app| {
        let host = &app.state::<Network>().host;
        host.invite().map(|_| host.status())
    })
    .await
}

#[tauri::command]
pub async fn share_cancel_invite(app: AppHandle, window: WebviewWindow) -> Result<ShareStatus, String> {
    allowed(&app, &window)?;
    work(app, |app| {
        let host = &app.state::<Network>().host;
        host.cancel_invite();
        Ok(host.status())
    })
    .await
}

#[tauri::command]
pub async fn share_remove(app: AppHandle, window: WebviewWindow, id: String) -> Result<ShareStatus, String> {
    allowed(&app, &window)?;
    work(app, move |app| {
        let host = &app.state::<Network>().host;
        host.remove(&id).map(|_| host.status())
    })
    .await
}

#[tauri::command]
pub async fn connect_list(app: AppHandle, window: WebviewWindow) -> Result<Vec<ConnectRow>, String> {
    allowed(&app, &window)?;
    Ok(app.state::<Network>().connect.list())
}

#[tauri::command]
pub async fn connect_add(app: AppHandle, window: WebviewWindow, code: String, name: String) -> Result<Vec<ConnectRow>, String> {
    allowed(&app, &window)?;
    work(app, move |app| {
        let identity = identity(app)?;
        let connect = &app.state::<Network>().connect;
        connect.add(&code, &name, &identity).map(|_| connect.list())
    })
    .await
}

#[tauri::command]
pub async fn connect_open(app: AppHandle, window: WebviewWindow, id: String) -> Result<(), String> {
    allowed(&app, &window)?;
    if let Some(open) = window::find(&app, &id) {
        return to_front(&open);
    }
    let asked = id.clone();
    let (port, name) = work(app.clone(), move |app| {
        let identity = identity(app)?;
        app.state::<Network>().connect.open(&asked, identity)
    })
    .await?;
    if let Some(open) = window::find(&app, &id) {
        return to_front(&open); // A second click while the first was connecting.
    }
    match (window::show(&app, &id, &name, port), window::find(&app, &id)) {
        (Err(_), Some(open)) => to_front(&open), // As above, a moment later.
        (Err(e), None) => {
            app.state::<Network>().connect.close(&id);
            Err(e)
        }
        (Ok(()), _) => Ok(()),
    }
}

fn to_front(window: &WebviewWindow) -> Result<(), String> {
    let _ = window.unminimize();
    window.show().map_err(|e| e.to_string())?;
    window.set_focus().map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn connect_address(app: AppHandle, window: WebviewWindow, id: String, address: String) -> Result<Vec<ConnectRow>, String> {
    allowed(&app, &window)?;
    work(app, move |app| {
        let connect = &app.state::<Network>().connect;
        connect.set_address(&id, &address).map(|_| connect.list())
    })
    .await
}

#[tauri::command]
pub async fn connect_forget(app: AppHandle, window: WebviewWindow, id: String) -> Result<Vec<ConnectRow>, String> {
    allowed(&app, &window)?;
    if let Some(open) = window::find(&app, &id) {
        let _ = open.close();
    }
    work(app, move |app| {
        let connect = &app.state::<Network>().connect;
        connect.forget(&id).map(|_| connect.list())
    })
    .await
}
