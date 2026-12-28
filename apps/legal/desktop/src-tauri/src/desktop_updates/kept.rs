//! Keeps the previous version on Windows and for an AppImage until the new one has started its services. Uses the
//! Mac's record file; unlike a Mac bundle, what is installed is known from the program that is running.
use super::journal::{Journal, Record, Stage};
use std::{
    fs, io,
    path::{Path, PathBuf},
};

/// Where this copy runs from: the AppImage file, or the folder holding the Windows program.
pub(super) fn running_from() -> Option<PathBuf> {
    let path = if cfg!(windows) {
        std::env::current_exe().ok()?.parent()?.to_path_buf()
    } else {
        PathBuf::from(std::env::var_os("APPIMAGE")?)
    };
    path.canonicalize().ok()
}

pub(super) fn remove(path: &Path) -> io::Result<()> {
    let result = match fs::symlink_metadata(path) {
        Ok(meta) if meta.is_dir() => fs::remove_dir_all(path),
        Ok(_) => fs::remove_file(path),
        Err(err) => Err(err),
    };
    match result {
        Err(err) if err.kind() != io::ErrorKind::NotFound => Err(err),
        _ => Ok(()),
    }
}

/// The new AppImage waits beside the old one, so that putting it in place is a single rename.
pub(super) fn staged_path(installed: &Path) -> PathBuf {
    let mut name = std::ffi::OsString::from(".");
    name.push(installed.file_name().unwrap_or_default());
    name.push(".new");
    installed.with_file_name(name)
}

pub(super) fn is_kept(record: &Record, running: &Path) -> bool {
    record.retained.canonicalize().is_ok_and(|kept| kept == running)
}

/// Forget the replacement and delete what it left behind.
pub(super) fn discard(journal: &Journal, record: &Record) -> io::Result<()> {
    remove(&staged_path(&record.bundle))?;
    remove(&record.retained)?;
    journal.clear()
}

/// Before services start. Deletes nothing that could still be needed; returns what the person should know.
pub(super) fn recover(journal: &Journal, version: &str, running: &Path) -> io::Result<Option<String>> {
    let Some(mut record) = journal.load()? else {
        return Ok(None);
    };
    if matches!(record.stage, Stage::Retaining | Stage::Confirmed) {
        // The copy was still being made, or the new version already proved itself.
        discard(journal, &record)?;
        return Ok(None);
    }
    if is_kept(&record, running) {
        let next = if record.bundle.is_file() {
            format!("The new version is at {}.", record.bundle.display())
        } else {
            "Choose the update file again to finish it.".into()
        };
        return Ok(Some(format!(
            "The update to version {} did not finish. You are using the kept copy of version {version}. {next}",
            record.to
        )));
    }
    if version == record.to {
        if record.stage != Stage::Installed {
            journal.mark(&mut record, Stage::Installed)?;
        }
        return Ok(None);
    }
    Ok(Some(format!(
        "The update to version {} was not installed. You are still using version {version} and your data is unchanged.",
        record.to
    )))
}

/// After services started. The installed app works, whichever version it is, so the kept copy can go. Running from
/// the kept copy itself proves nothing about the installed one.
pub(super) fn confirm(journal: &Journal, running: &Path) -> io::Result<bool> {
    let Some(mut record) = journal.load()? else {
        return Ok(false);
    };
    if is_kept(&record, running) {
        return Ok(false);
    }
    journal.mark(&mut record, Stage::Confirmed)?;
    discard(journal, &record)?;
    Ok(true)
}

/// Record the replacement, then make the kept copy with `copy`. A failure leaves nothing behind.
pub(super) fn retain(
    journal: &Journal,
    mut record: Record,
    copy: impl FnOnce(&Record) -> io::Result<()>,
) -> io::Result<Record> {
    if journal.load()?.is_some() {
        return Err(io::Error::from(io::ErrorKind::AlreadyExists));
    }
    record.stage = Stage::Retaining;
    journal.save(&record)?;
    if let Err(err) = copy(&record) {
        discard(journal, &record)?;
        return Err(err);
    }
    journal.mark(&mut record, Stage::Ready)?;
    Ok(record)
}

/// Copy the program folder and check that nothing is missing from the copy.
pub(super) fn copy_folder(from: &Path, to: &Path) -> io::Result<()> {
    fn copy(from: &Path, to: &Path) -> io::Result<()> {
        fs::create_dir_all(to)?;
        for entry in fs::read_dir(from)? {
            let entry = entry?;
            let target = to.join(entry.file_name());
            if entry.file_type()?.is_dir() {
                copy(&entry.path(), &target)?;
            } else {
                fs::copy(entry.path(), target)?;
            }
        }
        Ok(())
    }
    remove(to)?;
    copy(from, to)?;
    if super::space::tree_size(from)? != super::space::tree_size(to)? {
        return Err(io::Error::other("the copy is incomplete"));
    }
    Ok(())
}
