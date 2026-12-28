//! Update files for Windows and Linux: what is refused, and what a stop at any step of a replacement leaves behind.
//! The signatures come from a throwaway key whose private half was deleted.
use super::{
    appimage, deb, file_package,
    installed::Kind,
    journal::{Journal, Record, Stage},
    kept, update_error,
};
use std::{fs, path::Path, path::PathBuf};
use tauri_plugin_updater::UpdaterExt;

const ARCH: &str = std::env::consts::ARCH;
const NEW_APP: &[u8] = b"\x7fELF\x02\x01\x01\x00AI\x02 synthetic app";
const DEB: &[u8] = b"!<arch>\ndebian-binary synthetic";
const INSTALLER: &[u8] = b"MZ synthetic installer";

fn fixture() -> serde_json::Value {
    serde_json::from_str(include_str!("test_signatures.json")).unwrap()
}

/// An update file as `scripts/cortex` packs it: contents, signature, length of the signature.
fn pack(contents: &[u8], signed_as: &str) -> Vec<u8> {
    let fixture = fixture();
    let signature = fixture["signatures"][signed_as].as_str().unwrap().as_bytes();
    [contents, signature, &(signature.len() as u32).to_be_bytes()].concat()
}

fn verify(file: &str, package: &[u8], kind: Kind, current: &str) -> Result<Vec<u8>, String> {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join(file);
    fs::write(&path, package).unwrap();
    let mut context = tauri::test::mock_context(tauri::test::noop_assets());
    let settings = serde_json::json!({"endpoints": [], "pubkey": "", "requireSignedVersion": true});
    context.config_mut().plugins.0.insert("updater".into(), settings);
    let app = tauri::test::mock_builder()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .build(context)
        .unwrap();
    let builder = app.handle().updater_builder().pubkey(fixture()["public_key"].as_str().unwrap());
    file_package::verify(builder, &path, kind, current, false, update_error).map(|(_, bytes)| bytes)
}

fn other_processor() -> &'static str {
    if ARCH == "x86_64" { "aarch64" } else { "x86_64" }
}

#[test]
fn a_newer_signed_update_for_this_computer_is_accepted() {
    for (kind, os, contents) in
        [(Kind::AppImage, "linux", NEW_APP), (Kind::Deb, "linux", DEB), (Kind::Windows, "windows", INSTALLER)]
    {
        let package = pack(contents, &format!("CORTEX-CASE-2.0.0-{os}-{ARCH}.{}", kind.artifact()));
        // The name on disk does not matter; people's downloads get renamed.
        let name = format!("my download (1).{}", kind.extension());
        assert_eq!(verify(&name, &package, kind, "1.0.0").unwrap(), contents);
    }
}

#[test]
fn an_update_for_something_else_is_refused_in_plain_words() {
    let app = |version: &str, arch: &str| pack(NEW_APP, &format!("CORTEX-CASE-{version}-linux-{arch}.AppImage"));
    let refused = |package: &[u8], kind, current| verify("x.cortexlinux", package, kind, current).unwrap_err();
    let same = refused(&app("2.0.0", ARCH), Kind::AppImage, "2.0.0");
    assert!(same.contains("already installed"), "{same}");
    let older = refused(&app("0.1.0", ARCH), Kind::AppImage, "1.0.0");
    assert!(older.contains("older than the installed version 1.0.0"), "{older}");
    let processor = refused(&app("2.0.0", other_processor()), Kind::AppImage, "1.0.0");
    assert!(processor.contains("This computer has"), "{processor}");
    let kind = refused(&app("2.0.0", ARCH), Kind::Deb, "1.0.0");
    assert!(kind.contains("Choose the .deb update"), "{kind}");
    let product = refused(&pack(NEW_APP, "OTHER-2.0.0-linux-x86_64.AppImage"), Kind::AppImage, "1.0.0");
    assert!(product.contains("not a Cortex Case update"), "{product}");
    // A Windows installer renamed to look like a Linux update.
    let windows = pack(INSTALLER, &format!("CORTEX-CASE-2.0.0-windows-{ARCH}.exe"));
    let system = refused(&windows, Kind::AppImage, "1.0.0");
    assert!(system.contains("This update is for Windows"), "{system}");
    for (name, words) in [("a.cortexmac", "for a Mac"), ("a.cortex", "for the server"), ("a.zip", "Choose the signed")] {
        let error = verify(name, b"anything", Kind::Windows, "1.0.0").unwrap_err();
        assert!(error.contains(words) && error.contains(".cortexwin"), "{error}");
    }
}

#[test]
fn a_changed_file_or_signature_is_refused() {
    let name = format!("CORTEX-CASE-2.0.0-linux-{ARCH}.AppImage");
    let good = pack(NEW_APP, &name);
    let mut changed = good.clone();
    changed[NEW_APP.len() - 1] ^= 1;
    // A valid signature of another file, and one whose signed name was edited.
    let swapped = pack(DEB, &name);
    let signature = fixture()["signatures"][&name].as_str().unwrap().to_owned();
    let text = String::from_utf8(crate::open_file::decode_base64(&signature).unwrap()).unwrap();
    let forged = crate::open_file::encode_base64(text.replace("2.0.0", "3.0.0").as_bytes());
    let forged = [NEW_APP, forged.as_bytes(), &(forged.len() as u32).to_be_bytes()].concat();
    for package in [&changed, &swapped, &forged, &good[..good.len() - 9].to_vec()] {
        assert!(verify("x.cortexlinux", package, Kind::AppImage, "1.0.0").is_err());
    }
    assert!(verify("x.cortexlinux", &good, Kind::AppImage, "1.0.0").is_ok());
}

struct Files {
    dir: tempfile::TempDir,
    app: PathBuf,
}

impl Files {
    fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let folder = dir.path().canonicalize().unwrap();
        fs::create_dir(folder.join("profile")).unwrap();
        fs::write(folder.join("profile/evidence"), "kept").unwrap();
        let app = folder.join("Cortex Case.AppImage");
        fs::write(&app, "old app").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&app, fs::Permissions::from_mode(0o755)).unwrap();
        }
        Self { dir, app }
    }

    fn journal(&self) -> Journal {
        Journal::new(&self.dir.path().join("profile"))
    }

    fn prepare(&self) -> Record {
        appimage::prepare(&self.journal(), &self.app, "1.0.0", "2.0.0", NEW_APP).unwrap()
    }

    /// Nothing but the app and the profile is left.
    fn assert_only(&self, contents: &[u8]) {
        assert_eq!(fs::read(&self.app).unwrap(), contents);
        assert_eq!(fs::read_dir(self.dir.path()).unwrap().count(), 2);
        assert!(self.journal().load().unwrap().is_none());
        assert_eq!(fs::read(self.dir.path().join("profile/evidence")).unwrap(), b"kept");
    }
}

#[test]
fn an_appimage_is_replaced_in_one_step_and_the_old_one_kept_until_the_new_one_works() {
    let f = Files::new();
    appimage::check_writable(&f.app).unwrap();
    let mut record = f.prepare();
    assert_eq!(fs::read(&f.app).unwrap(), b"old app");
    appimage::swap(&f.journal(), &mut record).unwrap();
    assert_eq!(fs::read(&f.app).unwrap(), NEW_APP);
    assert_eq!(fs::read(&record.retained).unwrap(), b"old app");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(fs::metadata(&f.app).unwrap().permissions().mode() & 0o777, 0o755);
    }
    // The new version starts, but its services fail twice: the old app stays.
    for _ in 0..2 {
        assert_eq!(kept::recover(&f.journal(), "2.0.0", &f.app).unwrap(), None);
        assert!(record.retained.exists());
    }
    // Opening the kept copy must not delete it either.
    let notice = kept::recover(&f.journal(), "1.0.0", &record.retained).unwrap().unwrap();
    assert!(notice.contains("kept copy of version 1.0.0"), "{notice}");
    assert!(!kept::confirm(&f.journal(), &record.retained).unwrap());
    assert!(record.retained.exists());
    assert!(kept::confirm(&f.journal(), &f.app).unwrap());
    f.assert_only(NEW_APP);
}

#[test]
fn a_stop_at_any_step_leaves_a_whole_app() {
    // While the files were being written.
    let f = Files::new();
    let mut record = f.prepare();
    f.journal().mark(&mut record, Stage::Retaining).unwrap();
    fs::write(kept::staged_path(&f.app), "half").unwrap();
    assert_eq!(kept::recover(&f.journal(), "1.0.0", &f.app).unwrap(), None);
    f.assert_only(b"old app");

    // Everything was ready, but the new file never took its place.
    let f = Files::new();
    f.prepare();
    let notice = kept::recover(&f.journal(), "1.0.0", &f.app).unwrap().unwrap();
    assert!(notice.contains("2.0.0 was not installed"), "{notice}");
    assert_eq!(fs::read(&f.app).unwrap(), b"old app");
    assert!(kept::confirm(&f.journal(), &f.app).unwrap());
    f.assert_only(b"old app");

    // The new file took its place, but that was never recorded.
    let f = Files::new();
    let record = f.prepare();
    fs::rename(kept::staged_path(&f.app), &f.app).unwrap();
    assert_eq!(kept::recover(&f.journal(), "2.0.0", &f.app).unwrap(), None);
    assert_eq!(f.journal().load().unwrap().unwrap().stage, Stage::Installed);
    assert!(record.retained.exists());

    // Cleaning up was cut off.
    fs::remove_file(&record.retained).unwrap();
    f.journal().mark(&mut record.clone(), Stage::Confirmed).unwrap();
    assert_eq!(kept::recover(&f.journal(), "2.0.0", &f.app).unwrap(), None);
    f.assert_only(NEW_APP);
}

#[test]
fn a_file_of_the_same_name_is_never_overwritten() {
    let f = Files::new();
    let mine = f.app.with_file_name("Cortex Case (previous 1.0.0).AppImage");
    fs::write(&mine, "mine").unwrap();
    assert!(appimage::prepare(&f.journal(), &f.app, "1.0.0", "2.0.0", NEW_APP).is_err());
    assert_eq!(fs::read(&mine).unwrap(), b"mine");
    fs::remove_file(&mine).unwrap();
    f.assert_only(b"old app");
}

#[test]
fn the_windows_program_folder_is_copied_whole_and_goes_once_the_new_version_works() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().canonicalize().unwrap();
    let program = root.join("Programs/Cortex Case");
    fs::create_dir_all(program.join("python/Lib")).unwrap();
    fs::write(program.join("cortex-case.exe"), "old").unwrap();
    fs::write(program.join("python/Lib/site.py"), "x = 1").unwrap();
    let journal = Journal::new(&root.join("profile"));
    let record = |retained: PathBuf| Record {
        stage: Stage::Retaining,
        bundle: program.clone(),
        retained,
        from: "1.0.0".into(),
        to: "2.0.0".into(),
    };
    let copy = |record: &Record| kept::copy_folder(&record.bundle, &record.retained);
    let kept_at = journal.retained_path(&program);
    let saved = kept::retain(&journal, record(kept_at.clone()), copy).unwrap();
    assert_eq!(fs::read(kept_at.join("python/Lib/site.py")).unwrap(), b"x = 1");
    // The installer was cut off after the first file. The kept copy opens and stays.
    fs::write(program.join("cortex-case.exe"), "new").unwrap();
    let notice = kept::recover(&journal, "1.0.0", &kept_at).unwrap().unwrap();
    assert!(notice.contains("Choose the update file again"), "{notice}");
    assert!(kept::is_kept(&saved, &kept_at) && !kept::confirm(&journal, &kept_at).unwrap());
    assert!(kept::confirm(&journal, &program).unwrap());
    assert!(!kept_at.exists() && program.join("cortex-case.exe").exists());

    // A copy that fails leaves no record and no half copy.
    let failed = kept::retain(&journal, record(kept_at.clone()), |record| {
        fs::create_dir_all(&record.retained)?;
        Err(std::io::Error::other("disk full"))
    });
    assert!(failed.is_err() && !kept_at.exists() && journal.load().unwrap().is_none());
}

#[test]
fn a_checked_deb_is_saved_beside_a_different_file_of_the_same_name() {
    let dir = tempfile::tempdir().unwrap();
    let name = |path: PathBuf| path.file_name().unwrap().to_str().unwrap().to_owned();
    let save = |bytes: &[u8]| name(deb::save(dir.path(), "2.0.0", bytes).unwrap());
    assert_eq!(save(DEB), "cortex-case_2.0.0.deb");
    assert_eq!(save(DEB), "cortex-case_2.0.0.deb");
    assert_eq!(save(b"other"), "cortex-case_2.0.0-2.deb");
    assert_eq!(fs::read(dir.path().join("cortex-case_2.0.0.deb")).unwrap(), DEB);
    assert!(deb::save(Path::new("/no such folder"), "2.0.0", DEB).is_err());
}
