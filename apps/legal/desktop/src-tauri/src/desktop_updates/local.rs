//! Offline packages. The picker supplies the path directly to Rust.
//! The bundled dialog receives only the verified version and a single-use ID.
use super::*;
use std::path::{Path, PathBuf};

#[path = "offline_package.rs"]
pub(super) mod offline_package;

const INVALID: &str = "Select the signed .cortexmac update.";

#[cfg(target_os = "macos")]
pub(super) fn choose(_: &WebviewWindow, _: Kind) -> Result<Option<PathBuf>, String> {
    // Standard Additions presents the OS picker without targeting another
    // application. No caller-supplied text is interpolated into the script.
    let result = std::process::Command::new("/usr/bin/osascript")
        .args([
            "-e",
            r#"try
            return POSIX path of (choose file with prompt "Select the signed .cortexmac update")
        on error number -128
            return ""
        end try"#,
        ])
        .output()
        .map_err(|_| "Could not open the file picker.")?;
    if !result.status.success() {
        return Err("Could not open the file picker.".into());
    }
    let value = String::from_utf8(result.stdout).map_err(|_| INVALID)?;
    let name = value.trim_end_matches('\n');
    Ok((!name.is_empty()).then(|| PathBuf::from(name)))
}

#[cfg(not(target_os = "macos"))]
pub(super) fn choose(window: &WebviewWindow, kind: Kind) -> Result<Option<PathBuf>, String> {
    picker::choose(window, kind.extension())
}

/// The release check runs the program straight from the build, before any package installed it, so the file's own
/// name says which kind to expect. The signature must still agree.
fn of_file(path: &Path) -> Option<Kind> {
    let name = path.file_name()?.to_str()?;
    [Kind::Windows, Kind::AppImage, Kind::Deb].into_iter().find(|kind| {
        name.ends_with(&format!("-{}.{}", kind.artifact(), kind.extension()))
    })
}

/// The offline updater synthesizes only in-memory metadata. restore_update
/// always binds the announced version to the signed trusted comment.
pub(super) fn verify(
    app: &AppHandle,
    path: &Path,
    preflight: bool,
) -> Result<(Pin, Update, Vec<u8>), String> {
    let builder = app
        .updater_builder()
        .pubkey(resolved_updater_pubkey(app).ok_or(UNCONFIGURED_KEY_MSG)?);
    let current = app.package_info().version.to_string();
    let (update, bytes) = match installed::kind(app).or_else(|| preflight.then(|| of_file(path)).flatten()) {
        Some(Kind::Mac) => offline_package::verify(builder, path, preflight, update_error)?,
        Some(kind) => file_package::verify(builder, path, kind, &current, preflight, update_error)?,
        None => return Err(NOT_INSTALLED.into()),
    };
    let pin = Pin {
        package: Url::from_file_path(path).map_err(|_| INVALID)?,
        ..Pin::from(&update)
    };
    Ok((pin, update, bytes))
}
