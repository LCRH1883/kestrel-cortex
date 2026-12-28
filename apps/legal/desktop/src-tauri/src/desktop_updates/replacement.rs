use std::path::PathBuf;
use tauri_plugin_updater::Error;

#[derive(Debug, PartialEq)]
pub(super) enum Outcome {
    Installed,
    RestartPrevious,
    RestoreManually(PathBuf),
}

/// A failed rollback leaves the old bundle at a recovery path. The supervisor's
/// configured paths no longer point to a usable runtime in that case.
pub(super) fn attempt(stopped: bool, install: impl FnOnce() -> Result<(), Error>) -> Outcome {
    if !stopped {
        return Outcome::RestartPrevious;
    }
    match install() {
        Ok(()) => Outcome::Installed,
        Err(Error::PreviousAppNotRestored(path)) => Outcome::RestoreManually(path),
        Err(_) => Outcome::RestartPrevious,
    }
}
