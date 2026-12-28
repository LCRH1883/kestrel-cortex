//! End to end: restore a backup with the real programs (database, server, worker) on a throwaway data folder, port and
//! database with made-up data, and stop things from outside at each point. Never the installed app: the config names
//! this checkout's backend and the runtime under `resources/`, and the test refuses the app's own database port.
//!
//! Ignored by default (needs `resources/`, takes minutes). Run with:
//!   cargo test --test restore_backup -- --ignored --nocapture --test-threads 1

#![cfg(unix)]

#[allow(dead_code)]
mod packaged_runtime;

use cortex_case_lib::config::DesktopConfig;
use cortex_case_lib::supervisor::{RestoreOutcome, RestoreRequest, RestoreState, RuntimeSupervisor};
use packaged_runtime::{available_port, get};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

const SETUP: &str = r#"
from django.contrib.auth import get_user_model
from caseorg_core.cases.models import Proceeding
from caseorg_core.tasks.models import Task
from caseorg_core.platform import backups
o = get_user_model().objects.create_superuser("owner", password="a-long-test-password")
c = Proceeding.objects.create(code="C1", label="Made up", court_file_number="F-1", is_synthetic=True)
Task.objects.create(proceeding=c, title="Old wording", created_by=o)
backups.create_backup(user=o)
Task.objects.update(title="New wording")
"#;

const CONFIRM: &str = r#"
from django.contrib.auth import get_user_model
from caseorg_core.platform import restore_plan
from caseorg_core.platform.models import BackupRecord
o = get_user_model().objects.get(username="owner")
p = restore_plan.prepare(BackupRecord.objects.filter(trigger="manual").latest("id"), user=o)
print("KEY", p.id, restore_plan.confirm(p.id, "RESTORE", user=o))
"#;

const STATE: &str = r#"
from caseorg_core.tasks.models import Task
from caseorg_core.platform import restore_databases, restore_work
print("STATE", Task.objects.get().title, "|", len(restore_databases.oids()), restore_work.exists())
"#;

fn config(data: &Path, port: u16) -> DesktopConfig {
    let src = Path::new(env!("CARGO_MANIFEST_DIR"));
    let res = src.join("resources");
    let text = |p: PathBuf| p.canonicalize().unwrap_or_else(|_| panic!("missing {}", p.display())).to_str().unwrap().to_string();
    let env = HashMap::from([
        ("CASEORG_DATA_DIR".to_string(), text(data.into())),
        ("POSTGRES_PORT".into(), port.to_string()),
        ("CASEORG_DESKTOP_BACKEND".into(), text(src.join("../../backend"))),
        ("CASEORG_DESKTOP_PYTHON".into(), text(res.join("python/bin/python3"))),
        ("CASEORG_DESKTOP_PG_BIN".into(), text(res.join("postgres/bin"))),
        ("CASEORG_TOOLS_DIR".into(), text(res.join("tools"))),
    ]);
    let cfg = DesktopConfig::from_env_map(&env, None);
    assert_ne!(cfg.postgres_port, 54329, "the installed app's database");
    assert!(cfg.data_dir.starts_with(data.canonicalize().unwrap()));
    cfg
}

/// Run a few lines of Python in the made-up profile, as the app itself would.
fn python(cfg: &DesktopConfig, code: &str) -> String {
    let secrets = cortex_case_lib::config::load_or_create_secrets(&cfg.data_dir).unwrap();
    let repo = cfg.backend_dir.ancestors().nth(3).unwrap();
    let paths = [cfg.backend_dir.clone(), repo.join("core"), repo.join("modules/legal")];
    let out = Command::new(&cfg.python_bin)
        .args(["-B", "manage.py", "shell", "-v", "0", "-c", code])
        .current_dir(&cfg.backend_dir)
        .env("PYTHONPATH", std::env::join_paths(paths).unwrap())
        .env("PATH", std::env::join_paths([cfg.pg_bin_dir.clone().unwrap(), "/usr/bin".into(), "/bin".into()]).unwrap())
        .env("LC_ALL", "en_US.UTF-8")
        .env("DJANGO_SETTINGS_MODULE", "config.settings")
        .env("CASEORG_VERSION", env!("CARGO_PKG_VERSION"))
        .env("CASEORG_MODE", "desktop")
        .env("CASEORG_EDITION", "desktop")
        .env("CASEORG_TOOLS_DIR", cfg.tools_dir.as_ref().unwrap())
        .env("DATA_DIR", &cfg.data_dir)
        .env("DJANGO_SECRET_KEY", &secrets.django_secret_key)
        .env("POSTGRES_DB", &cfg.postgres_db)
        .env("POSTGRES_USER", &cfg.postgres_user)
        .env("POSTGRES_PASSWORD", &secrets.postgres_password)
        .env("POSTGRES_HOST", &cfg.postgres_host)
        .env("POSTGRES_PORT", cfg.postgres_port.to_string())
        .output()
        .unwrap();
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    String::from_utf8_lossy(&out.stdout).into_owned()
}

fn line(text: &str, start: &str) -> String {
    text.lines().find_map(|l| l.strip_prefix(start)).unwrap_or_else(|| panic!("{start} not in {text}")).trim().to_string()
}

fn confirmed(cfg: &DesktopConfig) -> RestoreRequest {
    let said = line(&python(cfg, CONFIRM), "KEY");
    let (plan, key) = said.split_once(' ').unwrap();
    RestoreRequest { plan: plan.into(), word: "RESTORE".into(), key: key.into() }
}

/// "wording | number of databases, a plan is waiting".
fn state(cfg: &DesktopConfig) -> String {
    line(&python(cfg, STATE), "STATE")
}

const OLD_COPY: &str = "New wording | 1 False";
const RESTORED: &str = "Old wording | 1 False";

fn restore(sup: &mut RuntimeSupervisor, request: &RestoreRequest) -> RestoreOutcome {
    let said = sup.restore_backup(request).map_err(|e| e.message).expect("the app runs afterwards");
    let ready = get(&format!("{}/api/health/ready", said.server_url.trim_end_matches('/')));
    assert_eq!(ready.0, 200, "{ready:?}");
    assert!(sup.heal(), "every service runs");
    said
}

fn plan_state(data: &Path) -> String {
    let plan = std::fs::read_to_string(data.join("restore-points/backup-restore/plan.json")).unwrap_or_default();
    ["swapping", "finished", "ready"].into_iter().find(|s| plan.contains(&format!("\"state\": \"{s}\""))).unwrap_or("").into()
}

fn log(data: &Path) -> String {
    std::fs::read_to_string(data.join("logs/desktop.log")).unwrap_or_default()
}

fn wait_for(what: &str, mut ready: impl FnMut() -> bool) {
    let deadline = Instant::now() + Duration::from_secs(120);
    while !ready() {
        assert!(Instant::now() < deadline, "waited too long for: {what}");
        std::thread::sleep(Duration::from_millis(5));
    }
}

fn kill(pid: &str) {
    let _ = Command::new("/bin/kill").args(["-KILL", "--", pid]).status();
}

fn pid(data: &Path, name: &str) -> String {
    std::fs::read_to_string(data.join(name)).unwrap_or_default().trim().to_string()
}

/// The points where something is killed. "safety backup": a new file in the backups folder. "restored copy starting" is
/// after the swap, the files and the update.
const POINTS: [&str; 3] = ["safety backup", "swap", "restored copy starting"];

fn reached(point: &str, data: &Path, starts_before: usize) -> bool {
    match point {
        "swap" => plan_state(data) == "swapping",
        _ => plan_state(data) == "swapping" && log(data).matches("Starting local Django server").count() > starts_before,
    }
}

#[test]
#[ignore]
fn a_restore_with_the_real_programs() {
    std::env::set_var("CASEORG_RESTORE_WINDOW", "1");
    let tmp = tempfile::tempdir().unwrap();
    let data = tmp.path().canonicalize().unwrap();
    let cfg = config(&data, available_port());
    let mut sup = RuntimeSupervisor::new(cfg.clone());
    sup.start().map_err(|e| e.message).expect("runtime starts");
    python(&cfg, SETUP);

    // Wrong word, wrong key: nothing stops.
    let good = confirmed(&cfg);
    let server = pid(&data, "django.pid");
    for (word, key, says) in [("restore", &good.key, "Type RESTORE"), ("RESTORE", &"made up".to_string(), "not confirmed")] {
        let said = restore(&mut sup, &RestoreRequest { word: word.into(), key: key.clone(), plan: good.plan.clone() });
        assert!(said.state == RestoreState::Failed && said.message.unwrap().contains(says));
    }
    assert_eq!(pid(&data, "django.pid"), server);
    println!("wrong word, wrong key: refused");

    // An expired plan.
    let old = confirmed(&cfg);
    python(&cfg, "from caseorg_core.tasks.models import Task; Task.objects.update(title='New wording')");
    let said = restore(&mut sup, &old);
    assert!(said.message.unwrap().contains("Compare again"));
    assert_eq!(pid(&data, "django.pid"), server);
    println!("expired plan: refused");

    // A part of the app that does not leave the database: another program holds a connection.
    let request = confirmed(&cfg);
    let secrets = cortex_case_lib::config::load_or_create_secrets(&data).unwrap();
    let mut other = Command::new(cfg.pg_bin_dir.as_ref().unwrap().join("psql"))
        .args(["-h", "127.0.0.1", "-p", &cfg.postgres_port.to_string(), "-U", &cfg.postgres_user, "-d", &cfg.postgres_db])
        .env("PGPASSWORD", &secrets.postgres_password)
        .stdin(std::process::Stdio::piped()) // connected, and waiting for something to do
        .spawn()
        .unwrap();
    std::thread::sleep(Duration::from_secs(1));
    let said = restore(&mut sup, &request);
    assert!(said.state == RestoreState::Failed && said.message.unwrap().contains("still using the database"));
    let _ = other.kill();
    let _ = other.wait();
    assert_eq!(state(&cfg).split(" | ").next(), Some("New wording"));
    println!("a program that stays connected: refused, the app runs again");

    // The command is killed at each point: the app starts again on the old copy.
    for point in POINTS {
        let request = confirmed(&cfg);
        let starts = log(&data).matches("Starting local Django server").count();
        let watched = data.clone();
        let before = std::fs::read_dir(data.join("backups")).unwrap().count();
        let killer = std::thread::spawn(move || {
            wait_for(point, || match point {
                "safety backup" => std::fs::read_dir(watched.join("backups")).unwrap().count() > before,
                _ => reached(point, &watched, starts),
            });
            kill(&format!("-{}", pid(&watched, "restore.pid")));
        });
        let said = restore(&mut sup, &request);
        killer.join().unwrap();
        assert_eq!((said.state, state(&cfg).as_str()), (RestoreState::Restarted, OLD_COPY), "{point}");
        println!("the command killed at: {point} -> the old copy runs");
    }

    // The server of the restored copy is killed again and again: a service that will not start.
    let request = confirmed(&cfg);
    let starts = log(&data).matches("Starting local Django server").count();
    let watched = data.clone();
    let killer = std::thread::spawn(move || {
        wait_for("the restored copy starting", || reached("restored copy starting", &watched, starts));
        wait_for("its worker", || log(&watched).matches("Starting background worker").count() > starts);
        wait_for("its number", || !pid(&watched, "worker.pid").is_empty());
        kill(&format!("-{}", pid(&watched, "worker.pid")));
    });
    let said = restore(&mut sup, &request);
    killer.join().unwrap();
    let words = said.message.unwrap_or_default();
    assert!(said.state == RestoreState::Failed && words.contains("as it was before") && words.contains("worker stopped"), "{words}");
    assert_eq!(state(&cfg), OLD_COPY);
    println!("a worker that will not stay up: {words}");

    // It works.
    let request = confirmed(&cfg);
    let said = restore(&mut sup, &request);
    assert_eq!((said.state, state(&cfg).as_str()), (RestoreState::Done, RESTORED), "{:?}", said.message);
    println!("restored");
    sup.stop();
}

#[test]
#[ignore]
fn the_whole_app_killed_at_each_point_starts_on_the_old_copy() {
    std::env::set_var("CASEORG_RESTORE_WINDOW", "1");
    let tmp = tempfile::tempdir().unwrap();
    let data = tmp.path().canonicalize().unwrap();
    let port = available_port();
    let cfg = config(&data, port);
    let mut sup = RuntimeSupervisor::new(cfg.clone());
    sup.start().map_err(|e| e.message).expect("runtime starts");
    python(&cfg, SETUP);
    for point in &POINTS[1..] {
        // A comparison is dropped when the app starts, so the other process starts first and gets its request then.
        sup.stop();
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args(["--ignored", "--exact", "child_app_waits", "--nocapture"])
            .env("CASEORG_RESTORE_CHILD", &data)
            .env("CASEORG_RESTORE_CHILD_PORT", port.to_string())
            .spawn()
            .unwrap();
        wait_for("the app in its own process", || data.join("child-ready").exists());
        std::fs::remove_file(data.join("child-ready")).unwrap();
        let request = confirmed(&cfg);
        let starts = log(&data).matches("Starting local Django server").count();
        let asks = serde_json::json!({"plan": request.plan, "word": request.word, "key": request.key});
        std::fs::write(data.join("child-asks.part"), asks.to_string()).unwrap();
        std::fs::rename(data.join("child-asks.part"), data.join("child-asks")).unwrap();
        wait_for(point, || reached(point, &data, starts));
        kill(&child.id().to_string());
        let _ = child.wait();

        sup = RuntimeSupervisor::new(cfg.clone());
        sup.start().map_err(|e| e.message).expect("the app starts again");
        assert_eq!(state(&cfg), OLD_COPY, "{point}");
        println!("the whole app killed at: {point} -> the next start uses the old copy");
    }
    let request = confirmed(&cfg);
    assert_eq!(restore(&mut sup, &request).state, RestoreState::Done);
    assert_eq!(state(&cfg), RESTORED);
    sup.stop();
}

/// The "app" for `the_whole_app_killed…`: starts, says so, and carries out the request it finds.
#[test]
#[ignore]
fn child_app_waits() {
    let Some(data) = std::env::var_os("CASEORG_RESTORE_CHILD").map(PathBuf::from) else { return };
    let port = std::env::var("CASEORG_RESTORE_CHILD_PORT").unwrap().parse().unwrap();
    let mut sup = RuntimeSupervisor::new(config(&data, port));
    sup.start().map_err(|e| e.message).unwrap();
    std::fs::write(data.join("child-ready"), "").unwrap();
    wait_for("the request", || data.join("child-asks").exists());
    let asks = std::fs::read_to_string(data.join("child-asks")).unwrap();
    std::fs::remove_file(data.join("child-asks")).unwrap();
    let _ = sup.restore_backup(&serde_json::from_str(&asks).unwrap());
}
