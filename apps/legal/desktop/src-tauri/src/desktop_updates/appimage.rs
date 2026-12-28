//! Replaces an AppImage. Its path holds a complete app at every moment: the new file is written beside it and
//! takes its place with one rename, and the previous file stays beside it under its own name.
use super::{
    journal::{Journal, Record, Stage},
    kept,
};
use std::{
    fs, io,
    io::Write,
    path::{Path, PathBuf},
};

fn previous_path(installed: &Path, version: &str) -> PathBuf {
    let stem = installed.file_stem().unwrap_or_default().to_string_lossy();
    installed.with_file_name(format!("{stem} (previous {version}).AppImage"))
}

/// Before the backup: can this person replace the file at all?
pub(super) fn check_writable(installed: &Path) -> Result<(), String> {
    let probe = kept::staged_path(installed);
    let written = kept::remove(&probe).and_then(|()| fs::File::create_new(&probe).map(|_| ()));
    let removed = kept::remove(&probe);
    written.and(removed).map_err(|_| {
        format!(
            "Cortex Case can't replace its own file at {}. Move the AppImage to a folder of your own, \
             open it from there and try again. Nothing was changed.",
            installed.display()
        )
    })
}

/// Write the new file beside the installed one and keep the installed one under a second name.
pub(super) fn prepare(
    journal: &Journal,
    installed: &Path,
    from: &str,
    to: &str,
    bytes: &[u8],
) -> io::Result<Record> {
    let retained = previous_path(installed, from);
    if fs::symlink_metadata(&retained).is_ok() {
        // Not ours to overwrite: no replacement is recorded, so the person put it there.
        return Err(io::Error::from(io::ErrorKind::AlreadyExists));
    }
    let record = Record {
        stage: Stage::Retaining,
        bundle: installed.into(),
        retained,
        from: from.into(),
        to: to.into(),
    };
    kept::retain(journal, record, |record| {
        let staged = kept::staged_path(installed);
        kept::remove(&staged)?;
        let mut file = fs::File::create_new(&staged)?;
        file.write_all(bytes)?;
        let permissions = fs::metadata(installed)?.permissions();
        #[cfg(unix)]
        let permissions = {
            use std::os::unix::fs::PermissionsExt;
            fs::Permissions::from_mode(permissions.mode() | 0o100)
        };
        file.set_permissions(permissions)?;
        file.sync_all()?;
        // A second name for the same file costs no space; some drives cannot do that and need a copy.
        if fs::hard_link(installed, &record.retained).is_err() {
            fs::copy(installed, &record.retained)?;
            fs::File::open(&record.retained)?.sync_all()?;
        }
        Ok(())
    })
}

/// The one step that changes the installed app.
pub(super) fn swap(journal: &Journal, record: &mut Record) -> io::Result<()> {
    fs::rename(kept::staged_path(&record.bundle), &record.bundle)?;
    #[cfg(unix)]
    if let Some(folder) = record.bundle.parent() {
        let _ = fs::File::open(folder).and_then(|dir| dir.sync_all());
    }
    // Recovery reaches the same state from the running version.
    let _ = journal.mark(record, Stage::Installed);
    Ok(())
}
