use super::*;

fn release() -> Pin {
    Pin {
        version: "1.2.3".into(),
        package: Url::parse("https://updates.example.test/1.2.3/app.tar.gz").unwrap(),
        signature: "checked-signature".into(),
    }
}

#[test]
fn only_the_trusted_bundled_window_can_install() {
    assert!(trusted(PANEL, ASSET));
    assert!(!trusted("main", ASSET));
    assert!(!trusted("paired-updates", ASSET));
    assert!(!trusted(PANEL, "https://localhost/desktop-updates.html"));
    assert!(!trusted(PANEL, "tauri://localhost/updates.html"));
}

#[test]
fn feed_and_download_must_use_the_same_https_origin_without_secrets() {
    let feed = secure_url("https://updates.example.test/latest.json").unwrap();
    assert!(permitted_package(&feed, &release().package, "signed"));
    assert!(!permitted_package(&feed, &release().package, "  "));
    for bad in [
        "http://updates.example.test/app",
        "ftp://updates.example.test/app",
        "https://user@updates.example.test/app",
        "https://updates.example.test/app?key=example",
        "https://updates.example.test/app#example",
    ] {
        assert!(secure_url(bad).is_err());
        assert!(!permitted_package(
            &feed,
            &Url::parse(bad).unwrap(),
            "signed"
        ));
    }
    for other in [
        "https://updates.example.test.other.test/app",
        "https://updates.example.test:3000/app",
    ] {
        assert!(!permitted_package(
            &feed,
            &Url::parse(other).unwrap(),
            "signed"
        ));
    }
    assert!(secure_url("").is_err());
}

#[test]
fn empty_or_invalid_private_ca_never_falls_back_to_system_roots() {
    assert!(certificates(None).unwrap().is_none());
    assert!(certificates(Some("")).is_err());
    assert!(certificates(Some("not a certificate")).is_err());
}

#[test]
fn one_check_can_authorize_only_one_installation() {
    let mut state = Status::default();
    assert!(state.begin_install(0).is_err());
    state.begin_check().unwrap();
    let old = state.generation;
    assert!(state.begin_check().is_err());
    assert!(state.begin_install(old).is_err());
    state.progress = Progress::default();
    state.checked = Some(release());
    state.begin_check().unwrap();
    assert!(state.checked.is_none());
    state.progress = Progress::default();
    state.checked = Some(release());
    assert!(state.begin_install(old).is_err());
    assert_eq!(state.begin_install(state.generation).unwrap(), release());
    assert!(state.begin_check().is_err());
    state.progress = Progress::default();
    assert!(state.begin_install(state.generation).is_err());
}

#[test]
fn any_release_change_invalidates_the_confirmation() {
    let pin = release();
    assert!(ensure_unchanged(&pin, release()).is_ok());
    for changed in [
        Pin {
            version: "1.2.4".into(),
            ..release()
        },
        Pin {
            signature: "changed".into(),
            ..release()
        },
        Pin {
            package: Url::parse("https://updates.example.test/other").unwrap(),
            ..release()
        },
    ] {
        assert_eq!(ensure_unchanged(&pin, changed).unwrap_err(), CHANGED);
    }
}

#[test]
fn verification_failures_do_not_display_remote_content() {
    let message = update_error(Error::SignatureUtf8("remote text".into()));
    assert!(message.contains("signature"));
    assert!(!message.contains("remote text"));
    assert!(!update_error(Error::Network("remote data".into())).contains("remote data"));
}

#[test]
fn replacement_requires_shutdown_and_distinguishes_failed_rollback() {
    use replacement::Outcome;
    assert_eq!(
        replacement::attempt(false, || panic!("database is still running")),
        Outcome::RestartPrevious
    );
    assert_eq!(replacement::attempt(true, || Ok(())), Outcome::Installed);
    assert_eq!(
        replacement::attempt(true, || Err(Error::TempDirNotOnSameMountPoint)),
        Outcome::RestartPrevious
    );
    let recovery = std::path::PathBuf::from("/tmp/synthetic/Cortex Case.app");
    assert_eq!(
        replacement::attempt(true, || Err(Error::PreviousAppNotRestored(
            recovery.clone()
        ))),
        Outcome::RestoreManually(recovery)
    );
}
