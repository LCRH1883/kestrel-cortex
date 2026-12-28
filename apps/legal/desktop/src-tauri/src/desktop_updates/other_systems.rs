//! Applies a verified update on Windows and Linux. The Mac's bundle replacement is in `desktop_updates.rs`.
use super::{
    appimage, deb, file_package,
    installed::Kind,
    journal::{Journal, Record, Stage},
    kept, replacement, space, Session, BUSY,
};
use crate::updater::AppState;
use serde::Serialize;
use std::path::{Path, PathBuf};
use tauri::{AppHandle, Manager};
use tauri_plugin_updater::Update;

const NO_COPY: &str = "Could not keep a copy of the current app. Check free space. Nothing was installed.";
const LOST: &str = "Could not find where this app is installed. Nothing was changed.";

/// The checked .deb and where it was saved. The person installs it.
#[derive(Clone, Debug, Serialize)]
pub struct Handover {
    pub version: String,
    pub path: PathBuf,
}

/// Returns None when the new version is in place and only needs a restart. On Windows a started installer ends
/// this process, so the call returns only when it could not start.
pub(super) fn install(
    app: &AppHandle,
    kind: Kind,
    update: &Update,
    bytes: Vec<u8>,
) -> Result<Option<Handover>, String> {
    let from = app.package_info().version.to_string();
    file_package::suits(kind, &update.signature, &bytes, &from, false)?;
    let state = app.state::<AppState>();
    let journal = Journal::new(&state.data_dir);
    let running = if kind == Kind::Deb { None } else { Some(kept::running_from().ok_or(LOST)?) };
    let earlier = match &running {
        Some(running) => check_replaceable(&journal, kind, running, bytes.len() as u64)?,
        None => None,
    };

    // Hold the watchdog lock until the end so it cannot start services from a half-replaced app.
    let mut guard = state.supervisor.lock().map_err(|_| BUSY)?;
    let supervisor = guard.as_mut().ok_or("Wait for startup to finish before updating.")?;
    supervisor.backup_for_update()?;

    let Some(running) = running else {
        let path = deb::save(&deb::folder(&state.data_dir), &update.version, &bytes)
            .map_err(|_| "Could not save the checked package. Check free space. Nothing was installed.")?;
        return Ok(Some(Handover { version: update.version.clone(), path }));
    };

    let mut record = match kind {
        Kind::AppImage => appimage::prepare(&journal, &running, &from, &update.version, &bytes),
        _ => keep_program_folder(&journal, earlier, &running, &from, &update.version),
    }
    .map_err(|_| NO_COPY)?;
    app.state::<Session>().state().progress.phase = "installing";
    supervisor.stop();
    let stopped = !state.data_dir.join("db/postmaster.pid").try_exists().unwrap_or(true);
    let outcome = replacement::attempt(stopped, || match kind {
        Kind::AppImage => appimage::swap(&journal, &mut record).map_err(Into::into),
        // Checks the signature again, writes the installer to a new private folder, starts it and ends this app.
        _ => update.install(&bytes),
    });
    if outcome == replacement::Outcome::Installed {
        guard.take();
        return Ok(None);
    }
    // Nothing was replaced. Keep the copy only when this app is running from it.
    if !kept::is_kept(&record, &running) {
        let _ = kept::discard(&journal, &record);
    }
    supervisor
        .restart_all()
        .map_err(|_| "Installation failed. Reopen the app to restart local services.")?;
    let hint = if kind == Kind::Windows {
        "Check that your security software allows Cortex Case, then try again."
    } else {
        "Check available space and write access, then try again."
    };
    Err(format!("The update was not installed and nothing was replaced. Your local services have restarted. {hint}"))
}

/// Refuse before the backup when the replacement could not succeed. Returns the record of an earlier update when
/// this is the copy that update kept.
fn check_replaceable(
    journal: &Journal,
    kind: Kind,
    running: &Path,
    size: u64,
) -> Result<Option<Record>, String> {
    let earlier = journal.load().map_err(|_| "Could not read the record of an earlier update. Nothing was changed.")?;
    let earlier = match earlier {
        Some(record) if kept::is_kept(&record, running) => {
            if kind == Kind::AppImage {
                return Err(format!(
                    "You are using the kept copy of the previous version. Rename this file and open it again, \
                     then choose the update. The newer version is at {}.",
                    record.bundle.display()
                ));
            }
            Some(record)
        }
        // The app is running with its services started, so whatever an earlier attempt kept is no longer needed.
        Some(record) => {
            kept::discard(journal, &record).map_err(|_| "An earlier update could not be tidied up. Try again.")?;
            None
        }
        None => None,
    };
    if kind == Kind::AppImage {
        appimage::check_writable(running)?;
        let folder = running.parent().unwrap_or(running);
        space::check_sizes(size, running, folder, folder, space::free_bytes)?;
    } else if earlier.is_none() {
        let kept = journal.retained_path(running);
        let folder = kept.parent().unwrap_or(&kept);
        // The installer writes every program file again, about the size of the current ones.
        let staging = size + space::tree_size(running).map_err(|_| space::UNKNOWN)?;
        space::check_sizes(staging, running, running, folder, space::free_bytes)?;
    }
    Ok(earlier)
}

fn keep_program_folder(
    journal: &Journal,
    earlier: Option<Record>,
    running: &Path,
    from: &str,
    to: &str,
) -> std::io::Result<Record> {
    if let Some(mut record) = earlier {
        // Already running from the kept copy: it stays as it is until the installed app works.
        record.to = to.into();
        journal.mark(&mut record, Stage::Ready)?;
        return Ok(record);
    }
    let record = Record {
        stage: Stage::Retaining,
        bundle: running.into(),
        retained: journal.retained_path(running),
        from: from.into(),
        to: to.into(),
    };
    kept::retain(journal, record, |record| kept::copy_folder(&record.bundle, &record.retained))
}

/// The updater starts the installer from a new folder in the temporary directory and cannot delete it afterwards.
#[cfg(windows)]
pub(super) fn remove_used_installers() {
    let Ok(entries) = std::fs::read_dir(std::env::temp_dir()) else { return };
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with("Cortex Case-") && name.contains("-updater-") {
            let _ = std::fs::remove_dir_all(entry.path());
        }
    }
}
