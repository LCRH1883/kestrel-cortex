//! Qualify a candidate Mac bundle using a disposable profile created by the previous release.
//! Set CASEORG_UPGRADE_TEST_FROM and CASEORG_UPGRADE_TEST_TO to the extracted .app paths, then run:
//! cargo test --test desktop_upgrade -- --ignored --nocapture
//! CASEORG_UPGRADE_TEST_STAGED may point to a temporary bundle layout with a staged backend.
//! For a signed replacement set CASEORG_UPGRADE_TEST_PACKAGE and CASEORG_UPGRADE_TEST_PUBKEY
//! instead of CASEORG_UPGRADE_TEST_TO. Build the signed_desktop_swap example first.

#![cfg(target_os = "macos")]

mod packaged_runtime;

use cortex_case_lib::config::DesktopConfig;
use cortex_case_lib::supervisor::RuntimeSupervisor;
use packaged_runtime::{available_port, bundle_config, get};
use std::path::{Path, PathBuf};
use std::process::Command;

fn manage(cfg: &DesktopConfig, args: &[&str]) -> String {
    let secrets = cortex_case_lib::config::load_or_create_secrets(&cfg.data_dir).unwrap();
    let python_path = std::env::join_paths([
        cfg.backend_dir.join("core"),
        cfg.backend_dir.join("modules/legal"),
    ])
    .unwrap();
    let path = std::env::join_paths([
        cfg.pg_bin_dir.as_ref().unwrap().clone(),
        PathBuf::from("/usr/bin"),
        PathBuf::from("/bin"),
    ])
    .unwrap();
    let output = Command::new(&cfg.python_bin)
        .current_dir(&cfg.backend_dir)
        .env_clear()
        .env("PATH", path)
        .env("LC_ALL", "en_US.UTF-8")
        .env("PYTHONPATH", python_path)
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("CASEORG_MODE", "desktop")
        .env("DATA_DIR", &cfg.data_dir)
        .env("DJANGO_SECRET_KEY", secrets.django_secret_key)
        .env("POSTGRES_DB", &cfg.postgres_db)
        .env("POSTGRES_USER", &cfg.postgres_user)
        .env("POSTGRES_PASSWORD", secrets.postgres_password)
        .env("POSTGRES_HOST", &cfg.postgres_host)
        .env("POSTGRES_PORT", cfg.postgres_port.to_string())
        .arg("manage.py")
        .args(args)
        .output()
        .unwrap();
    let stdout = String::from_utf8(output.stdout).unwrap();
    assert!(
        output.status.success(),
        "{args:?}: {stdout}\n{}",
        String::from_utf8_lossy(&output.stderr)
    );
    stdout
}

fn bundle_version(app: &Path) -> String {
    let output = Command::new("/usr/bin/plutil")
        .args(["-extract", "CFBundleShortVersionString", "raw", "-o", "-"])
        .arg(app.join("Contents/Info.plist"))
        .output()
        .unwrap();
    assert!(output.status.success(), "missing bundle version: {app:?}");
    String::from_utf8(output.stdout).unwrap().trim().into()
}

fn release_version(value: &str) -> [u64; 3] {
    value
        .split('.')
        .map(|part| part.parse().expect("numeric release version component"))
        .collect::<Vec<_>>()
        .try_into()
        .expect("three release version components")
}

fn verify_backup(cfg: &DesktopConfig) {
    manage(
        cfg,
        &[
            "shell",
            "-c",
            r#"
from pathlib import Path
from django.conf import settings
from caseorg_core.platform import backups
from caseorg_core.platform.models import BackupRecord

record = BackupRecord.objects.filter(status=BackupRecord.Status.OK).latest("id")
archive = backups.resolve_archive_path(record)
assert archive.resolve().is_relative_to(Path(settings.DATA_DIR).resolve())
report = backups.restore_backup(archive, yes=False)
assert report["verified"] and not report["restored"] and report["vault_files"] > 0
"#,
        ],
    );
}

fn replace_copy(source: &Path, package: &Path, root: &Path) -> PathBuf {
    let copy = root.join("Cortex Case.app");
    let key =
        std::env::var_os("CASEORG_UPGRADE_TEST_PUBKEY").expect("set the publisher public key path");
    let helper =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("target/debug/examples/signed_desktop_swap");
    assert!(
        helper.is_file(),
        "build the signed_desktop_swap example before this test"
    );
    assert!(Command::new("/usr/bin/ditto")
        .arg(source)
        .arg(&copy)
        .status()
        .unwrap()
        .success());
    assert!(Command::new(helper)
        .arg(&copy)
        .arg(package)
        .arg(key)
        .status()
        .unwrap()
        .success());
    assert!(Command::new("/usr/bin/codesign")
        .args(["--verify", "--deep", "--strict"])
        .arg(&copy)
        .status()
        .unwrap()
        .success());
    assert!(Command::new(
        copy.join("Contents/MacOS/cortex-case")
            .canonicalize()
            .unwrap()
    )
    .arg("--check-update-package")
    .arg(package)
    .status()
    .unwrap()
    .success());
    copy
}

#[test]
#[ignore = "requires previous and candidate Mac app bundles"]
fn previous_bundle_data_survives_upgrade() {
    let old_app = PathBuf::from(
        std::env::var_os("CASEORG_UPGRADE_TEST_FROM").expect("set CASEORG_UPGRADE_TEST_FROM"),
    );
    let candidate = std::env::var_os("CASEORG_UPGRADE_TEST_TO").map(PathBuf::from);
    let package = std::env::var_os("CASEORG_UPGRADE_TEST_PACKAGE").map(PathBuf::from);
    assert_ne!(
        candidate.is_some(),
        package.is_some(),
        "select one candidate app or signed package"
    );
    let old_version = bundle_version(&old_app);
    for name in [
        "VAULT_DIR",
        "BACKUP_DIR",
        "AGENT_DATA_DIR",
        "RESTORE_POINT_DIR",
    ] {
        assert!(
            std::env::var_os(name).is_none_or(|value| value.is_empty()),
            "unset {name} before starting the isolated runtime"
        );
    }
    let tmp = tempfile::tempdir().unwrap();
    let port = available_port();
    let old_cfg = bundle_config(&old_app, tmp.path(), port);
    let staged_cfg = std::env::var_os("CASEORG_UPGRADE_TEST_STAGED")
        .map(PathBuf::from)
        .map(|app| bundle_config(&app, tmp.path(), port));
    let snapshot = [
        "shell",
        "-c",
        r#"
import json
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Blob
from caseorg_core.sync.models import Replica
from caseorg_core.sync.identity import uuid_for

cases = []
for case in Proceeding.objects.filter(is_synthetic=True).order_by("code"):
    identity = uuid_for(case)
    assert identity is not None, f"No sync identity for {case.code}"
    cases.append([case.pk, case.code, case.title, str(identity)])
blobs = list(Blob.objects.order_by("pk").values_list("pk", "sha256", "size", "relative_path"))
print(json.dumps({"replica": str(Replica.objects.get(pk=1).uuid), "cases": cases, "blobs": blobs}))
"#,
    ];

    let mut old = RuntimeSupervisor::new(old_cfg.clone());
    old.start()
        .map_err(|e| e.message)
        .expect("previous runtime starts");
    manage(&old_cfg, &["seed_demo"]);
    let before = manage(&old_cfg, &snapshot);
    let before: serde_json::Value = serde_json::from_str(before.lines().last().unwrap()).unwrap();
    let rows = before["cases"].as_array().unwrap();
    assert!(!rows.is_empty(), "previous runtime seeded no proceedings");
    assert!(
        !before["blobs"].as_array().unwrap().is_empty(),
        "no seeded blobs"
    );
    manage(&old_cfg, &["verify_vault", "--quiet"]);
    if package.is_some() {
        old.backup_for_update().expect("pre-install backup");
        verify_backup(&old_cfg);
    }
    old.stop();
    assert!(!tmp.path().join("db/postmaster.pid").try_exists().unwrap());

    let staging = tempfile::tempdir().unwrap();
    let new_app = candidate
        .unwrap_or_else(|| replace_copy(&old_app, package.as_ref().unwrap(), staging.path()));
    let new_version = bundle_version(&new_app);
    assert!(
        release_version(&old_version) < release_version(&new_version),
        "candidate {new_version} must follow previous release {old_version}"
    );
    let new_cfg = bundle_config(&new_app, tmp.path(), port);
    check_candidate(&new_cfg, &snapshot, &before);
    if let Some(cfg) = staged_cfg {
        check_candidate(&cfg, &snapshot, &before);
    }
    println!(
        "Packaged runtime {old_version} → {new_version}: {} proceedings preserved",
        rows.len()
    );
}

fn check_candidate(cfg: &DesktopConfig, snapshot: &[&str], before: &serde_json::Value) {
    let mut new = RuntimeSupervisor::new(cfg.clone());
    let url = new
        .start()
        .map_err(|e| {
            format!(
                "{}\n{}",
                e.message,
                std::fs::read_to_string(cfg.logs_dir().join("desktop.log")).unwrap_or_default()
            )
        })
        .expect("candidate runtime starts on the previous profile");
    let url = url.trim_end_matches('/');
    assert_eq!(get(&format!("{url}/api/health/ready")).0, 200);
    let index =
        std::fs::read_to_string(cfg.web_dist_dir.as_ref().unwrap().join("index.html")).unwrap();
    assert_eq!(get(&format!("{url}/")), (200, index));
    let (status, body) = get(&format!("{url}/api/meta"));
    assert_eq!(status, 200, "{body}");
    let meta: serde_json::Value = serde_json::from_str(&body).unwrap();
    assert_eq!(meta["schema"]["status"], "up_to_date", "{body}");
    let after = manage(cfg, snapshot);
    let after: serde_json::Value = serde_json::from_str(after.lines().last().unwrap()).unwrap();
    assert_eq!(after["cases"], before["cases"]);
    assert_eq!(after["replica"], before["replica"]);
    // Background extraction may add renditions while the original blobs remain unchanged.
    let after_blobs = after["blobs"].as_array().unwrap();
    for blob in before["blobs"].as_array().unwrap() {
        assert!(
            after_blobs.contains(blob),
            "original vault blob changed: {blob}"
        );
    }
    manage(cfg, &["verify_vault", "--quiet"]);
    println!("{}", manage(cfg, &["showmigrations", "sync"]));
    new.stop();
    println!("Schema {} is up to date", meta["schema"]["fingerprint"]);
}
