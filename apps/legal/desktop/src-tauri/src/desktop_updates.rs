//! A pinned, desktop-only update. The loopback app may open the dialog but
//! cannot supply an endpoint, package, signature or install command.
mod appimage;
mod deb;
mod file_package;
mod installed;
mod journal;
mod kept;
mod local;
mod other_systems;
#[cfg(not(target_os = "macos"))]
mod picker;
mod replacement;
mod signed_name;
mod space;

use crate::updater::{resolved_updater_pubkey, AppState, UNCONFIGURED_KEY_MSG};
use installed::Kind;
use other_systems::Handover;
use serde::Serialize;
use std::{sync::Mutex, time::Duration};
use tauri::{AppHandle, Manager, State, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_updater::{Error, Update, UpdaterExt};

const PANEL: &str = "desktop-updates";
#[cfg(not(target_os = "windows"))]
const ASSET: &str = "tauri://localhost/desktop-updates.html";
#[cfg(target_os = "windows")]
const ASSET: &str = "http://tauri.localhost/desktop-updates.html";
const CHANGED: &str = "The release has changed. Check for updates again before installing.";
const BUSY: &str = "An update is already in progress.";
const NOT_INSTALLED: &str = "This copy of Cortex Case was not installed from a package, so it cannot update itself.";
const UNAVAILABLE: &str = "This build has no valid secure desktop update feed.";

pub fn feed_requested() -> bool {
    option_env!("CORTEX_UPDATE_URL").is_some_and(|url| !url.trim().is_empty())
}

fn secure_url(raw: &str) -> Result<Url, String> {
    let url = Url::parse(raw).map_err(|_| UNAVAILABLE)?;
    if url.scheme() != "https"
        || !url.has_host()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
        || url.query().is_some()
    {
        return Err(UNAVAILABLE.into());
    }
    Ok(url)
}

fn certificates(pem: Option<&str>) -> Result<Option<Vec<reqwest::Certificate>>, String> {
    let Some(pem) = pem else {
        return Ok(None);
    };
    // Reject empty bundles rather than silently using unrelated system roots.
    let certs = reqwest::Certificate::from_pem_bundle(pem.as_bytes()).map_err(|_| UNAVAILABLE)?;
    if certs.is_empty() {
        return Err(UNAVAILABLE.into());
    }
    Ok(Some(certs))
}

fn permitted_package(endpoint: &Url, package: &Url, signature: &str) -> bool {
    !signature.trim().is_empty()
        && secure_url(package.as_str()).is_ok()
        && endpoint.origin() == package.origin()
}

fn endpoint() -> Result<Url, String> {
    secure_url(option_env!("CORTEX_UPDATE_URL").unwrap_or_default())
}

pub fn configured(app: &AppHandle) -> bool {
    resolved_updater_pubkey(app).is_some() && (installed::kind(app).is_some() || feed_requested())
}

/// Which installation this is, for the wording in Settings. None when it takes no update file.
pub fn installed_as(app: &AppHandle) -> Option<&'static str> {
    installed::kind(app).map(Kind::name)
}

pub fn show(app: &AppHandle, choose_file: bool) -> Result<(), String> {
    if let Some(panel) = app.get_webview_window(PANEL) {
        let _ = panel.unminimize();
        panel.show().map_err(|e| e.to_string())?;
        return panel.set_focus().map_err(|e| e.to_string());
    }
    let script = format!(
        "window.openPackagePicker = {choose_file}; window.installedAs = {};",
        serde_json::json!(installed_as(app))
    );
    WebviewWindowBuilder::new(app, PANEL, WebviewUrl::App("desktop-updates.html".into()))
        .initialization_script(script)
        .title("Desktop Updates")
        // Linux needs room for the steps to install a .deb.
        .inner_size(526.0, if cfg!(target_os = "linux") { 480.0 } else { 390.0 })
        .min_inner_size(440.0, 350.0)
        .on_navigation(|url| url.as_str() == ASSET)
        .center()
        .build()
        .map_err(|e| e.to_string())?;
    Ok(())
}

fn trusted(label: &str, url: &str) -> bool {
    label == PANEL && url == ASSET
}

fn authorize(window: &WebviewWindow) -> Result<(), String> {
    if window
        .url()
        .is_ok_and(|url| trusted(window.label(), url.as_str()))
    {
        return Ok(());
    }
    Err("Open the built-in desktop update window.".into())
}

fn update_error(err: Error) -> String {
    match err {
        Error::Minisign(_) | Error::Base64(_) | Error::SignatureUtf8(_)
        | Error::SignedVersionMismatch { .. } | Error::MissingSignedVersion =>
            "The update signature or version could not be verified. Keep using this version and contact your administrator.",
        Error::TargetNotFound(_) | Error::TargetsNotFound(_) =>
            "This release has no package for your computer. Contact your administrator.",
        _ => "Could not reach a valid update. Check your network connection and try again.",
    }.into()
}

async fn fetch(app: &AppHandle, preflight: bool) -> Result<Option<Update>, String> {
    let url = endpoint()?;
    let roots = certificates(option_env!("CORTEX_UPDATE_CA_PEM"))?;
    let updater = app
        .updater_builder()
        .pubkey(resolved_updater_pubkey(app).ok_or(UNCONFIGURED_KEY_MSG)?)
        .endpoints(vec![url.clone()])
        .map_err(update_error)?
        .timeout(Duration::from_secs(25))
        .configure_client(move |client| {
            let client = client
                .https_only(true)
                .redirect(reqwest::redirect::Policy::none())
                .connect_timeout(Duration::from_secs(10))
                .read_timeout(Duration::from_secs(45));
            if let Some(roots) = &roots {
                client.tls_certs_only(roots.clone())
            } else {
                client
            }
        })
        .version_comparator(move |current, remote| {
            if preflight {
                remote.version == current
            } else {
                remote.version > current
            }
        })
        .build()
        .map_err(update_error)?;
    let mut release = updater.check().await.map_err(update_error)?;
    if let Some(update) = release.as_mut() {
        if !permitted_package(&url, &update.download_url, &update.signature) {
            return Err(
                "The release must include a signed package from the configured update host.".into(),
            );
        }
        update.timeout = Some(Duration::from_secs(1800));
    }
    Ok(release)
}

pub fn verify_package(app: &AppHandle, path: Option<std::ffi::OsString>) -> Result<(), String> {
    let path = std::path::PathBuf::from(path.ok_or("Provide a signed package path.")?);
    let path = std::path::absolute(path).map_err(|_| "Invalid package path.")?;
    local::verify(app, &path, true).map(|_| ())
}

/// Verify the current release against a real staged feed without touching any local data.
pub async fn verify_feed(app: &AppHandle) -> Result<(), String> {
    let update = fetch(app, true)
        .await?
        .ok_or("The feed does not offer this build's exact version.")?;
    update
        .download(|_, _| {}, || {})
        .await
        .map_err(update_error)?;
    Ok(())
}

#[derive(Debug, Eq, PartialEq)]
struct Pin {
    version: String,
    package: Url,
    signature: String,
}

impl From<&Update> for Pin {
    fn from(u: &Update) -> Self {
        Self {
            version: u.version.clone(),
            package: u.download_url.clone(),
            signature: u.signature.clone(),
        }
    }
}

#[derive(Default, Clone, Serialize)]
pub struct Progress {
    phase: &'static str,
    bytes: u64,
    total: Option<u64>,
}

#[derive(Default)]
struct Status {
    generation: u64,
    checked: Option<Pin>,
    progress: Progress,
}

impl Status {
    fn begin_check(&mut self) -> Result<(), String> {
        if !self.progress.phase.is_empty() {
            return Err(BUSY.into());
        }
        self.checked = None;
        self.generation += 1;
        self.progress = Progress {
            phase: "checking",
            ..Progress::default()
        };
        Ok(())
    }

    fn begin_install(&mut self, generation: u64) -> Result<Pin, String> {
        if !self.progress.phase.is_empty() {
            return Err(BUSY.into());
        }
        if self.generation != generation {
            return Err(CHANGED.into());
        }
        let pin = self.checked.take().ok_or(CHANGED)?;
        self.progress = Progress {
            phase: "confirming",
            ..Progress::default()
        };
        Ok(pin)
    }
}

#[derive(Default)]
pub struct Session {
    status: Mutex<Status>,
    /// What happened to an earlier update that did not finish.
    notice: Option<String>,
    /// A checked .deb that waits for the person to install it.
    handover: Mutex<Option<Handover>>,
}

impl Session {
    pub fn new(notice: Option<String>) -> Self {
        Self { notice, ..Self::default() }
    }

    fn state(&self) -> std::sync::MutexGuard<'_, Status> {
        self.status.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn replacing(&self) -> bool {
        matches!(self.state().progress.phase, "backup" | "installing")
    }
}

#[derive(Serialize)]
pub struct CheckResult {
    current: String,
    offline: bool,
    picker: bool,
    version: Option<String>,
    notes: Option<String>,
    notice: Option<String>,
    generation: u64,
}

#[tauri::command]
pub async fn check_for_update(
    window: WebviewWindow,
    app: AppHandle,
    session: State<'_, Session>,
) -> Result<CheckResult, String> {
    authorize(&window)?;
    session.state().begin_check()?;
    let fetched = if feed_requested() {
        fetch(&app, false).await
    } else {
        Ok(None)
    };
    let mut state = session.state();
    state.progress = Progress::default();
    let result = fetched?;
    state.checked = result.as_ref().map(Pin::from);
    Ok(CheckResult {
        current: app.package_info().version.to_string(),
        offline: !feed_requested(),
        picker: installed::kind(&app).is_some(),
        notice: session.notice.clone(),
        version: result.as_ref().map(|u| u.version.clone()),
        notes: result.and_then(|u| u.body),
        generation: state.generation,
    })
}

#[tauri::command]
pub async fn choose_update(
    window: WebviewWindow,
    app: AppHandle,
    session: State<'_, Session>,
) -> Result<Option<CheckResult>, String> {
    authorize(&window)?;
    session.state().begin_check()?;
    session.state().progress.phase = "verifying";
    let current = app.package_info().version.to_string();
    let result = tauri::async_runtime::spawn_blocking(move || {
        let kind = installed::kind(&app).ok_or(NOT_INSTALLED)?;
        let Some(path) = local::choose(&window, kind)? else {
            return Ok::<_, String>(None);
        };
        let (pin, _, _) = local::verify(&app, &path, false)?;
        Ok(Some(pin))
    })
    .await;
    let mut state = session.state();
    state.progress = Progress::default();
    let Some(checked) = result.map_err(|_| "Package verification was interrupted.")?? else {
        return Ok(None);
    };
    let version = checked.version.clone();
    state.checked = Some(checked);
    Ok(Some(CheckResult {
        current,
        version: Some(version),
        generation: state.generation,
        notes: None,
        notice: None,
        offline: true,
        picker: true,
    }))
}

#[tauri::command]
pub fn update_progress(
    window: WebviewWindow,
    session: State<'_, Session>,
) -> Result<Progress, String> {
    authorize(&window)?;
    Ok(session.state().progress.clone())
}

#[tauri::command]
pub async fn install_update(
    window: WebviewWindow,
    app: AppHandle,
    session: State<'_, Session>,
    generation: u64,
) -> Result<Option<Handover>, String> {
    authorize(&window)?;
    let pin = session.state().begin_install(generation)?;
    let result = install(&app, &session, pin).await;
    if matches!(result, Ok(None)) {
        app.restart();
    }
    session.state().progress = Progress::default();
    if let Ok(handover) = &result {
        *session.handover.lock().map_err(|_| BUSY)? = handover.clone();
    }
    result
}

/// Close the app and open the package it checked. The person installs it with their own password.
#[tauri::command]
pub async fn open_checked_package(
    window: WebviewWindow,
    app: AppHandle,
    session: State<'_, Session>,
) -> Result<(), String> {
    authorize(&window)?;
    let handover = session.handover.lock().map_err(|_| BUSY)?.clone().ok_or(CHANGED)?;
    tauri::async_runtime::spawn_blocking(move || deb::open(&handover.path))
        .await
        .map_err(|_| "Could not open the package.")??;
    app.exit(0);
    Ok(())
}

async fn install(app: &AppHandle, session: &Session, checked: Pin) -> Result<Option<Handover>, String> {
    let (update, bytes) = if checked.package.scheme() == "file" {
        session.state().progress.phase = "verifying";
        let handle = app.clone();
        let path = checked.package.to_file_path().map_err(|_| CHANGED)?;
        let (latest, update, bytes) =
            tauri::async_runtime::spawn_blocking(move || local::verify(&handle, &path, false))
                .await
                .map_err(|_| "Package verification was interrupted.")??;
        ensure_unchanged(&checked, latest)?;
        (update, bytes)
    } else {
        let update = fetch(app, false).await?.ok_or(CHANGED)?;
        ensure_unchanged(&checked, Pin::from(&update))?;
        session.state().progress.phase = "downloading";
        // Tauri verifies the entire download before returning bytes. No services
        // stop on a network error, interrupted download or failed signature.
        let bytes = update
            .download(
                |size, total| {
                    let mut status = session.state();
                    status.progress.bytes += size as u64;
                    status.progress.total = total;
                },
                || session.state().progress.phase = "verifying",
            )
            .await
            .map_err(update_error)?;
        (update, bytes)
    };
    match installed::kind(app) {
        Some(Kind::Mac) => {}
        None => return Err(NOT_INSTALLED.into()),
        Some(kind) => {
            session.state().progress.phase = "backup";
            let app = app.clone();
            return tauri::async_runtime::spawn_blocking(move || {
                other_systems::install(&app, kind, &update, bytes)
            })
            .await
            .map_err(|_| "Installation was interrupted. Reopen the app to recover.")?;
        }
    }
    let from = app.package_info().version.to_string();
    let data_dir = app.state::<AppState>().data_dir.clone();
    let target = replaced_bundle(&data_dir, &from, &bytes)?;
    session.state().progress.phase = "backup";
    let app = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        // Hold the watchdog lock until replacement is complete so it cannot
        // launch old services out of a partially swapped application bundle.
        let mut guard = state.supervisor.lock().map_err(|_| BUSY)?;
        let supervisor = guard.as_mut().ok_or("Wait for startup to finish before updating.")?;
        supervisor.backup_for_update()?;
        // Keep a complete copy of the running bundle until the new version
        // starts. The installer deletes its own copy as soon as it swaps.
        let mut retained = match &target {
            Some((pending, bundle)) => Some(
                pending
                    .retain(bundle, &from, &update.version, journal::ditto)
                    .map_err(|_| "Could not keep a copy of the current app. Check free space. Nothing was installed.")?,
            ),
            None => None,
        };
        app.state::<Session>().state().progress.phase = "installing";
        supervisor.stop();
        let stopped = !state.data_dir.join("db/postmaster.pid").try_exists().unwrap_or(true);
        let pending = target.as_ref().map(|(pending, _)| pending);
        match replacement::attempt(stopped, || update.install(bytes)) {
            replacement::Outcome::Installed => {
                if let (Some(pending), Some(record)) = (pending, retained.as_mut()) {
                    // Recovery reaches the same state from the bundle version.
                    let _ = pending.mark(record, journal::Stage::Installed);
                }
                guard.take();
                return Ok(None);
            }
            replacement::Outcome::RestoreManually(path) => {
                let restored = pending.is_some_and(|pending| {
                    matches!(pending.recover(journal::ditto), Ok(journal::Recovery::RolledBack))
                });
                if !restored {
                    guard.take();
                    let path = retained.map_or(path, |record| record.retained);
                    return Err(format!(
                        "Installation failed and the previous app could not be put back. \
                         Quit Cortex Case and restore the previous app from {} before restarting.",
                        path.display()
                    ));
                }
            }
            replacement::Outcome::RestartPrevious => {
                // The installer left the bundle unchanged; drop the copy.
                if let Some(pending) = pending {
                    let _ = pending.recover(journal::ditto);
                }
            }
        }
        supervisor.restart_all().map_err(|_| "Installation failed. Reopen the app to restart local services.")?;
        Err("Installation failed. Your local services have restarted. Check available space and write access, then try again.".into())
    }).await.map_err(|_| "Installation was interrupted. Reopen the app to recover.")?
}

/// On macOS, finish any earlier replacement, then refuse before backup or
/// staging when the disk cannot hold the extracted package and retained copy.
fn replaced_bundle(
    data_dir: &std::path::Path,
    running: &str,
    archive: &[u8],
) -> Result<Option<(journal::Journal, std::path::PathBuf)>, String> {
    if !cfg!(target_os = "macos") {
        return Ok(None);
    }
    let Some(bundle) = std::env::current_exe()
        .ok()
        .and_then(|exe| journal::bundle_of(&exe))
    else {
        return Ok(None);
    };
    let pending = journal::Journal::new(data_dir);
    let _ = pending.confirm(running);
    match pending.recover(journal::ditto) {
        Ok(journal::Recovery::Clean | journal::Recovery::Abandoned) => {}
        _ => {
            return Err(
                "An earlier update has not finished. Quit and reopen Cortex Case, then try again."
                    .into(),
            )
        }
    }
    let retained = pending.retained_path(&bundle);
    space::check(
        archive,
        &bundle,
        retained.parent().unwrap_or(data_dir),
        space::free_bytes,
    )?;
    Ok(Some((pending, bundle)))
}

/// Run before services start. Finishes or rolls back an interrupted
/// replacement and logs the result. Failure never blocks startup. Returns what
/// the update window should tell the person.
pub fn recover_interrupted(cfg: &crate::config::DesktopConfig, running: &str) -> Option<String> {
    if !cfg!(target_os = "macos") {
        let from = kept::running_from()?;
        let notice = kept::recover(&journal::Journal::new(&cfg.data_dir), running, &from)
            .unwrap_or_else(|err| Some(format!("Could not check for an interrupted desktop update: {err}")));
        if let Some(notice) = &notice {
            log(cfg, notice);
        }
        return notice;
    }
    let note = match journal::Journal::new(&cfg.data_dir).recover(journal::ditto) {
        Ok(journal::Recovery::Clean) => return None,
        Ok(journal::Recovery::Manual(path)) => format!(
            "An interrupted update could not be finished automatically. \
             The previous app is kept at {}. Your data was not changed.",
            path.display()
        ),
        Ok(outcome) => format!("Recovered an interrupted desktop update: {outcome:?}"),
        Err(err) => format!("Could not check for an interrupted desktop update: {err}"),
    };
    log(cfg, &note);
    None
}

fn log(cfg: &crate::config::DesktopConfig, note: &str) {
    let _ = std::fs::create_dir_all(cfg.logs_dir());
    if let Ok(mut log) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(cfg.logs_dir().join("desktop.log"))
    {
        let stamp = chrono::Utc::now().to_rfc3339();
        let _ = std::io::Write::write_all(&mut log, format!("[{stamp}] {note}\n").as_bytes());
    }
}

/// Run after services start. On the Mac, deletes the retained previous bundle
/// only when the running version is the one the replacement installed.
pub fn confirm_replacement(data_dir: &std::path::Path, running: &str) {
    if !cfg!(target_os = "macos") {
        if let Some(from) = kept::running_from() {
            let _ = kept::confirm(&journal::Journal::new(data_dir), &from);
            #[cfg(windows)]
            other_systems::remove_used_installers();
        }
        return;
    }
    let _ = journal::Journal::new(data_dir).confirm(running);
}

/// The previous app kept by an unconfirmed replacement, if it is still complete on disk.
pub fn retained_previous_bundle(data_dir: &std::path::Path) -> Option<std::path::PathBuf> {
    let record = journal::Journal::new(data_dir).load().ok().flatten()?;
    if !cfg!(target_os = "macos") {
        let complete = matches!(record.stage, journal::Stage::Ready | journal::Stage::Installed);
        return (complete && record.retained.exists()).then_some(record.retained);
    }
    record
        .retained
        .join("Contents/Info.plist")
        .is_file()
        .then_some(record.retained)
}

/// When the app cannot start after an update on Windows or from an AppImage, name the kept version to go back to.
pub fn with_kept_version(data_dir: &std::path::Path, message: String) -> String {
    if cfg!(target_os = "macos") {
        return message;
    }
    match (retained_previous_bundle(data_dir), kept::running_from()) {
        (Some(kept), Some(running)) if kept.canonicalize().is_ok_and(|kept| kept != running) => {
            let program = if kept.is_dir() { kept.join("cortex-case.exe") } else { kept };
            format!(
                "{message} The version from before the last update was kept at {}. To go back, quit Cortex Case and open that file.",
                program.display()
            )
        }
        _ => message,
    }
}

fn ensure_unchanged(checked: &Pin, latest: Pin) -> Result<(), String> {
    if checked != &latest {
        return Err(CHANGED.into());
    }
    Ok(())
}

#[cfg(test)]
mod interrupted_tests;
#[cfg(test)]
mod other_systems_tests;
#[cfg(test)]
mod tests;
