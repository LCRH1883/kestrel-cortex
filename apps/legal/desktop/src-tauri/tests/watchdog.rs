//! End to end: start the real runtime on a throwaway data folder, kill its parts from outside, and check the
//! watchdog brings each back while the server answers in plain JSON meanwhile (never an error page).
//!
//! Needs a bundled runtime, so it is ignored by default. Run with:
//!   CASEORG_WATCHDOG_TEST_APP="/Applications/Cortex Case.app" cargo test --test watchdog -- --ignored --nocapture
//! The test harness launches the bundle’s runtime resources in a disposable profile.

mod packaged_runtime;

use cortex_case_lib::supervisor::RuntimeSupervisor;
use packaged_runtime::{available_port, bundle_config, get};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

fn pid(data: &Path, file: &str) -> String {
    std::fs::read_to_string(data.join(file))
        .unwrap()
        .trim()
        .to_string()
}

fn kill9(pid: &str) {
    assert!(Command::new("/bin/kill")
        .args(["-KILL", pid])
        .status()
        .unwrap()
        .success());
}

fn heal_until_ready(sup: &mut RuntimeSupervisor, url: &str) {
    let deadline = Instant::now() + Duration::from_secs(90);
    loop {
        assert!(sup.heal(), "the watchdog gave up");
        if get(&format!("{url}/api/health/ready")).0 == 200 {
            return;
        }
        assert!(Instant::now() < deadline, "did not come back");
        std::thread::sleep(Duration::from_millis(500));
    }
}

#[test]
#[ignore]
fn killed_parts_come_back_and_nothing_shows_an_error_page() {
    let app = PathBuf::from(
        std::env::var_os("CASEORG_WATCHDOG_TEST_APP").expect("set CASEORG_WATCHDOG_TEST_APP"),
    );
    let tmp = tempfile::tempdir().unwrap();
    let data = tmp.path();
    let cfg = bundle_config(&app, data, available_port());
    let index =
        std::fs::read_to_string(cfg.web_dist_dir.as_ref().unwrap().join("index.html")).unwrap();
    let mut sup = RuntimeSupervisor::new(cfg);
    let url = sup.start().map_err(|e| e.message).expect("runtime starts");
    let url = url.trim_end_matches('/').to_string();
    assert_eq!(get(&format!("{url}/api/health/ready")).0, 200);
    assert_eq!(get(&format!("{url}/")), (200, index));

    // 1. The database is killed from outside. On macOS launchd restarts it at once (it may already be back);
    //    meanwhile the server answers plain JSON, never an error page.
    kill9(&pid(data, "postgres.pid"));
    std::thread::sleep(Duration::from_millis(300));
    for path in ["/api/health/ready", "/api/proceedings"] {
        let (status, body) = get(&format!("{url}{path}"));
        assert!(matches!(status, 200 | 403 | 503), "{path}: {status} {body}");
        assert!(
            !body.contains("<html") && !body.contains("Traceback"),
            "{body}"
        );
        if status == 503 {
            assert!(body.contains("database_unavailable"), "{body}");
        }
    }
    heal_until_ready(&mut sup, &url);
    let log = std::fs::read_to_string(data.join("logs/desktop.log")).unwrap();
    if cfg!(target_os = "macos") {
        // launchd's record names who sent the kill: this test's /bin/kill.
        assert!(
            log.contains("[watchdog] The database stopped (exited due to SIGKILL | sent by kill["),
            "{log}"
        );
    } else {
        assert!(
            log.contains("[watchdog] The database stopped (killed by signal 9"),
            "{log}"
        );
    }

    // 2. The local server is killed: it comes back on the same address.
    kill9(&pid(data, "django.pid"));
    std::thread::sleep(Duration::from_millis(500));
    heal_until_ready(&mut sup, &url);
    assert_eq!(
        sup.server_url()
            .map(|u| u.trim_end_matches('/').to_string()),
        Some(url.clone())
    );

    // 3. The worker is killed: it is started again, and its old helper processes don't linger.
    let old_worker = pid(data, "worker.pid");
    kill9(&old_worker);
    std::thread::sleep(Duration::from_millis(500));
    heal_until_ready(&mut sup, &url);
    let left = Command::new("/usr/bin/pgrep")
        .args(["-g", &old_worker])
        .output()
        .unwrap();
    assert!(
        left.stdout.is_empty(),
        "old worker helpers left: {}",
        String::from_utf8_lossy(&left.stdout)
    );
    let log = std::fs::read_to_string(data.join("logs/desktop.log")).unwrap();
    assert!(log.contains("[watchdog] The local server stopped"), "{log}");
    assert!(
        log.contains("[watchdog] The background worker stopped"),
        "{log}"
    );

    // 4. Outside programs can't sign in to the database.
    let hba = std::fs::read_to_string(data.join("db/pg_hba.conf")).unwrap();
    assert!(hba.contains("reject") && !hba.contains("trust"));

    sup.stop();
}
