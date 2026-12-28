//! Durable record of a replacement (`kept.rs` uses it on Windows and for an AppImage).
//! On the Mac the installer moves the current
//! bundle with renames and deletes it as soon as the new one is in place, so a
//! separate copy is retained here until the new version starts its services.
//! Every step can be interrupted; `recover` inspects the disk on the next launch
//! and either keeps the new bundle pending preflight or puts the retained one back.
use serde::{Deserialize, Serialize};
use std::{
    fs, io,
    path::{Path, PathBuf},
};

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Stage {
    /// The retained copy may be incomplete. The installer has not run.
    Retaining,
    /// The retained copy is complete. The installer may have run.
    Ready,
    /// The new bundle is in place and awaits a successful service start.
    Installed,
    /// The new version passed preflight. Only cleanup remains.
    Confirmed,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
pub(super) struct Record {
    pub stage: Stage,
    pub bundle: PathBuf,
    pub retained: PathBuf,
    pub from: String,
    pub to: String,
}

#[derive(Debug, Eq, PartialEq)]
pub(super) enum Recovery {
    /// No replacement was in progress.
    Clean,
    /// The installer never changed the bundle. The record and copy are gone.
    Abandoned,
    /// The bundle was missing or partial and the retained copy is back in place.
    RolledBack,
    /// The new bundle is in place. The copy stays until preflight passes.
    AwaitingPreflight(PathBuf),
    /// The state is unexpected. Nothing was deleted.
    Manual(PathBuf),
}

pub(super) struct Journal {
    dir: PathBuf,
}

impl Journal {
    pub fn new(data_dir: &Path) -> Self {
        Self {
            dir: data_dir.join("updates"),
        }
    }

    fn file(&self) -> PathBuf {
        self.dir.join("replacement.json")
    }

    pub fn retained_path(&self, bundle: &Path) -> PathBuf {
        let name = bundle
            .file_name()
            .unwrap_or_else(|| "Cortex Case.app".as_ref());
        self.dir.join("previous").join(name)
    }

    pub fn load(&self) -> io::Result<Option<Record>> {
        match fs::read(self.file()) {
            Ok(bytes) => serde_json::from_slice(&bytes)
                .map(Some)
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e)),
            Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e),
        }
    }

    /// Write via a synced temporary file and rename, so a crash leaves the
    /// previous or the new record and never a partial one.
    pub fn save(&self, record: &Record) -> io::Result<()> {
        fs::create_dir_all(&self.dir)?;
        let tmp = self.dir.join("replacement.json.tmp");
        let mut file = fs::File::create(&tmp)?;
        io::Write::write_all(&mut file, &serde_json::to_vec_pretty(record)?)?;
        file.sync_all()?;
        fs::rename(&tmp, self.file())?;
        // Windows cannot open a folder to sync it; its rename is recorded with the file.
        #[cfg(unix)]
        fs::File::open(&self.dir)?.sync_all()?;
        Ok(())
    }

    pub fn clear(&self) -> io::Result<()> {
        match fs::remove_file(self.file()) {
            Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e),
            _ => Ok(()),
        }
    }

    /// Record the replacement, then copy the current bundle aside. A stale
    /// record must be recovered first and is never overwritten.
    pub fn retain(
        &self,
        bundle: &Path,
        from: &str,
        to: &str,
        copy: impl FnOnce(&Path, &Path) -> io::Result<()>,
    ) -> io::Result<Record> {
        if self.load()?.is_some() {
            return Err(io::Error::new(
                io::ErrorKind::AlreadyExists,
                "an earlier replacement has not been recovered",
            ));
        }
        let mut record = Record {
            stage: Stage::Retaining,
            bundle: bundle.to_path_buf(),
            retained: self.retained_path(bundle),
            from: from.into(),
            to: to.into(),
        };
        self.save(&record)?;
        remove_dir(&record.retained)?;
        fs::create_dir_all(record.retained.parent().unwrap_or(&self.dir))?;
        if let Err(err) =
            copy(bundle, &record.retained).and_then(|()| check_version(&record.retained, from))
        {
            self.abandon(&record)?;
            return Err(err);
        }
        record.stage = Stage::Ready;
        self.save(&record)?;
        Ok(record)
    }

    pub fn mark(&self, record: &mut Record, stage: Stage) -> io::Result<()> {
        record.stage = stage;
        self.save(record)
    }

    fn abandon(&self, record: &Record) -> io::Result<()> {
        remove_dir(&record.retained)?;
        self.clear()
    }

    /// Inspect the bundle and finish or undo a replacement. Every branch is
    /// idempotent, so a crash during recovery converges on the next launch.
    pub fn recover(
        &self,
        copy: impl FnOnce(&Path, &Path) -> io::Result<()>,
    ) -> io::Result<Recovery> {
        let Some(mut record) = self.load()? else {
            return Ok(Recovery::Clean);
        };
        if record.stage == Stage::Retaining {
            // The installer only runs once the copy is complete.
            self.abandon(&record)?;
            return Ok(Recovery::Abandoned);
        }
        if record.stage == Stage::Confirmed {
            self.abandon(&record)?;
            return Ok(Recovery::Clean);
        }
        let installed = bundle_version(&record.bundle);
        if installed.as_deref() == Some(record.to.as_str()) {
            if record.stage != Stage::Installed {
                self.mark(&mut record, Stage::Installed)?;
            }
            return Ok(Recovery::AwaitingPreflight(record.retained));
        }
        if installed.as_deref() == Some(record.from.as_str()) {
            self.abandon(&record)?;
            return Ok(Recovery::Abandoned);
        }
        // Missing or unreadable bundle: put the complete retained copy back.
        if check_version(&record.retained, &record.from).is_err()
            || fs::symlink_metadata(&record.bundle).is_ok()
        {
            return Ok(Recovery::Manual(record.retained));
        }
        restore(&record.retained, &record.bundle, copy)?;
        self.abandon(&record)?;
        Ok(Recovery::RolledBack)
    }

    /// The running version started its services. Delete the retained copy only
    /// if that version is the one the replacement installed.
    pub fn confirm(&self, running: &str) -> io::Result<bool> {
        let Some(mut record) = self.load()? else {
            return Ok(false);
        };
        let installed = bundle_version(&record.bundle);
        if record.stage == Stage::Retaining
            || running != record.to
            || installed.as_deref() != Some(record.to.as_str())
        {
            return Ok(false);
        }
        if record.stage != Stage::Confirmed {
            self.mark(&mut record, Stage::Confirmed)?;
        }
        self.abandon(&record)?;
        Ok(true)
    }
}

/// Rename back when possible. Otherwise copy to a sibling and rename, so the
/// bundle path never holds a partial copy.
fn restore(
    retained: &Path,
    bundle: &Path,
    copy: impl FnOnce(&Path, &Path) -> io::Result<()>,
) -> io::Result<()> {
    let mut name = bundle.as_os_str().to_owned();
    name.push(".restoring");
    let staging = PathBuf::from(name);
    // A partial copy from an interrupted earlier attempt.
    remove_dir(&staging)?;
    if fs::rename(retained, bundle).is_ok() {
        return Ok(());
    }
    copy(retained, &staging)?;
    fs::rename(&staging, bundle)
}

fn remove_dir(path: &Path) -> io::Result<()> {
    match fs::remove_dir_all(path) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e),
        _ => Ok(()),
    }
}

fn check_version(bundle: &Path, expected: &str) -> io::Result<()> {
    if bundle_version(bundle).as_deref() == Some(expected) {
        return Ok(());
    }
    Err(io::Error::new(
        io::ErrorKind::InvalidData,
        "the bundle does not hold the expected version",
    ))
}

/// Read CFBundleShortVersionString from the XML Info.plist Tauri writes.
pub(super) fn bundle_version(bundle: &Path) -> Option<String> {
    let plist = fs::read_to_string(bundle.join("Contents/Info.plist")).ok()?;
    let rest = plist
        .split("<key>CFBundleShortVersionString</key>")
        .nth(1)?;
    let value = rest.trim_start().strip_prefix("<string>")?;
    let value = value.split("</string>").next()?.trim();
    (!value.is_empty()).then(|| value.to_owned())
}

/// The `.app` bundle containing an executable at `Contents/MacOS/<name>`.
pub(super) fn bundle_of(executable: &Path) -> Option<PathBuf> {
    let bundle = executable.parent()?.parent()?.parent()?;
    (bundle.extension().is_some_and(|ext| ext == "app")
        && executable.parent()?.ends_with("Contents/MacOS"))
    .then(|| bundle.to_path_buf())
}

/// Copy with ditto, which keeps symlinks, permissions, extended attributes and
/// the code signature, and clones files on APFS.
pub(super) fn ditto(from: &Path, to: &Path) -> io::Result<()> {
    let status = std::process::Command::new("/usr/bin/ditto")
        .arg(from)
        .arg(to)
        .status()?;
    if status.success() {
        Ok(())
    } else {
        Err(io::Error::other("ditto failed"))
    }
}
