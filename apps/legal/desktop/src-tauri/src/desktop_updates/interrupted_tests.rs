//! A process kill is simulated by stopping after each step of a replacement
//! and running recovery from a fresh journal, as the next launch would.
use super::journal::{Journal, Recovery, Stage};
use super::space;
use std::{fs, io, path::Path, path::PathBuf};

struct Fixture {
    _tmp: tempfile::TempDir,
    data: PathBuf,
    bundle: PathBuf,
    temp: PathBuf,
}

fn write_bundle(path: &Path, version: &str) {
    fs::create_dir_all(path.join("Contents/MacOS")).unwrap();
    fs::write(
        path.join("Contents/Info.plist"),
        format!(
            "<?xml version=\"1.0\"?>\n<plist><dict>\n\t<key>CFBundleShortVersionString</key>\n\t<string>{version}</string>\n</dict></plist>\n"
        ),
    )
    .unwrap();
    fs::write(path.join("Contents/MacOS/cortex-case"), version).unwrap();
}

fn copy(from: &Path, to: &Path) -> io::Result<()> {
    if fs::symlink_metadata(from)?.is_dir() {
        fs::create_dir_all(to)?;
        for entry in fs::read_dir(from)? {
            let entry = entry?;
            copy(&entry.path(), &to.join(entry.file_name()))?;
        }
        Ok(())
    } else {
        fs::copy(from, to).map(|_| ())
    }
}

fn fixture() -> Fixture {
    let tmp = tempfile::tempdir().unwrap();
    let (data, apps, temp) = (
        tmp.path().join("profile"),
        tmp.path().join("Applications"),
        tmp.path().join("tmp"),
    );
    for dir in [&data, &apps, &temp] {
        fs::create_dir_all(dir).unwrap();
    }
    // Profile, database and vault must survive every interruption untouched.
    fs::create_dir_all(data.join("db")).unwrap();
    fs::create_dir_all(data.join("vault")).unwrap();
    fs::write(data.join("db/PG_VERSION"), "16").unwrap();
    fs::write(data.join("vault/blob"), "evidence").unwrap();
    let bundle = apps.join("Cortex Case.app");
    write_bundle(&bundle, "1.0.0");
    Fixture {
        _tmp: tmp,
        data,
        bundle,
        temp,
    }
}

impl Fixture {
    fn journal(&self) -> Journal {
        Journal::new(&self.data)
    }

    fn retained(&self) -> PathBuf {
        self.journal().retained_path(&self.bundle)
    }

    fn version(&self) -> Option<String> {
        super::journal::bundle_version(&self.bundle)
    }

    fn retain(&self) {
        self.journal()
            .retain(&self.bundle, "1.0.0", "1.1.0", copy)
            .unwrap();
    }

    /// The installer extracts into a temp directory on the bundle volume.
    fn stage(&self) -> PathBuf {
        let staged = self.temp.join("tauri_updated_app");
        write_bundle(&staged, "1.1.0");
        staged
    }

    /// First rename of the non-APFS fallback: the old bundle is moved aside.
    fn move_aside(&self) {
        fs::rename(&self.bundle, self.temp.join("tauri_current_app")).unwrap();
    }

    /// The new bundle is in place; the installer deletes its copy of the old one.
    fn swap(&self) {
        let staged = self.stage();
        fs::remove_dir_all(&self.bundle).unwrap();
        fs::rename(staged, &self.bundle).unwrap();
    }

    fn assert_profile_intact(&self) {
        assert_eq!(fs::read(self.data.join("db/PG_VERSION")).unwrap(), b"16");
        assert_eq!(fs::read(self.data.join("vault/blob")).unwrap(), b"evidence");
    }

    fn assert_previous_app(&self) {
        assert_eq!(self.version().as_deref(), Some("1.0.0"));
        assert!(!self.retained().exists());
        assert!(self.journal().load().unwrap().is_none());
        self.assert_profile_intact();
    }

    /// Recovery must converge: a second run (a crash during the first) is a no-op.
    fn recover_twice(&self) -> Recovery {
        let first = self.journal().recover(copy).unwrap();
        let second = self.journal().recover(copy).unwrap();
        match &first {
            Recovery::AwaitingPreflight(_) | Recovery::Manual(_) => assert_eq!(first, second),
            _ => assert_eq!(second, Recovery::Clean),
        }
        first
    }
}

#[test]
fn killed_after_backup_before_any_record() {
    let f = fixture();
    assert_eq!(f.recover_twice(), Recovery::Clean);
    f.assert_previous_app();
}

#[test]
fn killed_while_retaining_discards_the_partial_copy() {
    let f = fixture();
    let journal = f.journal();
    let partial = journal.retain(&f.bundle, "1.0.0", "1.1.0", |_, to| {
        fs::create_dir_all(to.join("Contents"))?;
        Err(io::Error::other("killed"))
    });
    assert!(partial.is_err());
    assert!(journal.load().unwrap().is_none());
    assert!(!f.retained().exists());
    // A copy that never reports failure: the record still says Retaining.
    journal
        .save(&super::journal::Record {
            stage: Stage::Retaining,
            bundle: f.bundle.clone(),
            retained: f.retained(),
            from: "1.0.0".into(),
            to: "1.1.0".into(),
        })
        .unwrap();
    fs::create_dir_all(f.retained().join("Contents")).unwrap();
    assert_eq!(f.recover_twice(), Recovery::Abandoned);
    f.assert_previous_app();
}

#[test]
fn killed_after_staging_keeps_the_unchanged_app() {
    let f = fixture();
    f.retain();
    f.stage();
    assert_eq!(f.recover_twice(), Recovery::Abandoned);
    f.assert_previous_app();
}

#[test]
fn killed_mid_move_restores_the_retained_bundle() {
    let f = fixture();
    f.retain();
    f.stage();
    f.move_aside();
    assert!(!f.bundle.exists());
    assert_eq!(f.recover_twice(), Recovery::RolledBack);
    f.assert_previous_app();
    assert_eq!(
        fs::read(f.bundle.join("Contents/MacOS/cortex-case")).unwrap(),
        b"1.0.0"
    );
}

#[test]
fn crash_during_restore_converges() {
    let f = fixture();
    f.retain();
    f.move_aside();
    // A partial copy from an interrupted restore never sits at the bundle path.
    let staging = f.bundle.with_extension("app.restoring");
    fs::create_dir_all(staging.join("Contents")).unwrap();
    assert_eq!(f.recover_twice(), Recovery::RolledBack);
    assert!(!staging.exists());
    f.assert_previous_app();

    // Killed after the rename back but before the record was removed.
    let f = fixture();
    f.retain();
    f.move_aside();
    fs::rename(f.retained(), &f.bundle).unwrap();
    assert_eq!(f.recover_twice(), Recovery::Abandoned);
    f.assert_previous_app();
}

#[test]
fn killed_after_move_keeps_the_copy_until_preflight() {
    let f = fixture();
    f.retain();
    f.swap();
    let retained = f.retained();
    assert_eq!(
        f.recover_twice(),
        Recovery::AwaitingPreflight(retained.clone())
    );
    assert_eq!(f.journal().load().unwrap().unwrap().stage, Stage::Installed);
    assert_eq!(
        super::journal::bundle_version(&retained).as_deref(),
        Some("1.0.0")
    );
    // The previous version confirms nothing; the new one confirms once.
    assert!(!f.journal().confirm("1.0.0").unwrap());
    assert!(retained.exists());
    assert!(f.journal().confirm("1.1.0").unwrap());
    assert!(!retained.exists());
    assert!(!f.journal().confirm("1.1.0").unwrap());
    assert_eq!(f.recover_twice(), Recovery::Clean);
    assert_eq!(f.version().as_deref(), Some("1.1.0"));
    f.assert_profile_intact();
}

#[test]
fn failed_first_launches_never_delete_the_retained_bundle() {
    let f = fixture();
    f.retain();
    f.swap();
    let mut record = f.journal().load().unwrap().unwrap();
    f.journal().mark(&mut record, Stage::Installed).unwrap();
    for _ in 0..3 {
        // Each launch recovers, then crashes before services start.
        assert!(matches!(
            f.journal().recover(copy).unwrap(),
            Recovery::AwaitingPreflight(_)
        ));
        assert_eq!(
            super::journal::bundle_version(&f.retained()).as_deref(),
            Some("1.0.0")
        );
    }
    f.assert_profile_intact();
}

#[test]
fn crash_during_confirmation_finishes_cleanup() {
    let f = fixture();
    f.retain();
    f.swap();
    let mut record = f.journal().load().unwrap().unwrap();
    f.journal().mark(&mut record, Stage::Confirmed).unwrap();
    fs::remove_file(f.retained().join("Contents/Info.plist")).unwrap();
    assert_eq!(f.recover_twice(), Recovery::Clean);
    assert!(!f.retained().exists());
    assert!(f.journal().load().unwrap().is_none());
    assert_eq!(f.version().as_deref(), Some("1.1.0"));
}

#[test]
fn unexpected_bundle_deletes_nothing() {
    let f = fixture();
    f.retain();
    fs::remove_dir_all(&f.bundle).unwrap();
    write_bundle(&f.bundle, "9.9.9");
    assert_eq!(f.recover_twice(), Recovery::Manual(f.retained()));
    assert!(f.retained().exists());
    assert_eq!(f.version().as_deref(), Some("9.9.9"));

    // A missing bundle with an incomplete copy also needs the owner.
    let f = fixture();
    f.retain();
    f.move_aside();
    fs::remove_file(f.retained().join("Contents/Info.plist")).unwrap();
    assert_eq!(f.recover_twice(), Recovery::Manual(f.retained()));
    assert!(f.retained().exists());
}

#[test]
fn a_new_replacement_waits_for_recovery() {
    let f = fixture();
    f.retain();
    assert!(f
        .journal()
        .retain(&f.bundle, "1.0.0", "1.1.0", copy)
        .is_err());
    assert!(f.retained().exists());
    // A copy that is not the running version is refused and discarded.
    let f = fixture();
    let wrong = f.journal().retain(&f.bundle, "0.9.0", "1.1.0", copy);
    assert!(wrong.is_err());
    f.assert_previous_app();
}

#[test]
fn insufficient_space_refuses_before_any_change() {
    let f = fixture();
    let archive = [&[0u8; 60][..], &(500u32 * 1024 * 1024).to_le_bytes()].concat();
    let retained_dir = f.retained().parent().unwrap().to_path_buf();
    let error = space::check(&archive, &f.bundle, &retained_dir, |_| {
        Ok(550 * 1024 * 1024)
    })
    .unwrap_err();
    assert!(error.contains("Not enough free disk space"), "{error}");
    assert!(error.contains("Nothing was changed"), "{error}");
    assert!(error.contains("550 MB free, 600 MB needed"), "{error}");
    assert!(f.journal().load().unwrap().is_none());
    assert!(!f.retained().exists());
    f.assert_previous_app();
    assert!(space::check(&archive, &f.bundle, &retained_dir, |_| Ok(u64::MAX)).is_ok());
    let unknown = space::check(&archive, &f.bundle, &retained_dir, |_| {
        Err(io::Error::other("df"))
    });
    assert!(unknown.unwrap_err().contains("Nothing was changed"));
    let plist = fs::metadata(f.bundle.join("Contents/Info.plist"))
        .unwrap()
        .len();
    assert_eq!(space::tree_size(&f.bundle).unwrap(), plist + 5);
}
