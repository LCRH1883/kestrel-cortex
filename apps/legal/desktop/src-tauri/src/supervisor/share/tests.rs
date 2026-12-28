//! The second server's life beside the app's own, with stand-ins (/bin/sh) as in `restore/tests.rs`.

use super::*;
use crate::config::DesktopConfig;
use std::fs;
use tempfile::{tempdir, TempDir};

const MANAGE: &str = r#"
case "$1" in
  serve_desktop)
    if [ "$CASEORG_NETWORK_SHARE" = 1 ]; then
      echo "$@" >> shares; [ -e share-dies ] && exit 1
    fi
    exec /usr/bin/perl server.pl ;;
  network_identity)
    echo made >> identities; mkdir -p network
    cp made-up/identity.crt made-up/identity.key network/ ;;
  qcluster) exec /bin/sleep 60 ;;
  restore_backup)
    read -r first
    for word in stop start; do echo "{\"restore\":\"$word\"}"; read -r answer; [ -e share.pid ] && echo "$word" >> still-there; done
    echo '{"restore":"done"}' ;;
esac
"#;

const SERVER: &str = r#"
use IO::Socket::INET; $| = 1;
my $s = IO::Socket::INET->new(Listen => 5, LocalAddr => "127.0.0.1", ReuseAddr => 1) or die;
my $p = $s->sockport; print "{\"status\":\"ready\",\"url\":\"http://127.0.0.1:$p\",\"port\":$p}\n";
while (my $c = $s->accept) { while (<$c>) { last if /^\r?\n$/ } print $c "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"; close $c }
"#;

/// The app runs; sharing was never switched on.
fn desk() -> (TempDir, RuntimeSupervisor) {
    let tmp = tempdir().unwrap();
    let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
    cfg.data_dir = tmp.path().to_owned();
    cfg.backend_dir = tmp.path().to_owned();
    cfg.python_bin = "/bin/sh".into();
    RuntimeSupervisor::prepare_directories(tmp.path()).unwrap();
    fs::create_dir(tmp.path().join("made-up")).unwrap();
    crate::network::made_up::write(&tmp.path().join("made-up"));
    fs::write(tmp.path().join("manage.py"), MANAGE).unwrap();
    fs::write(tmp.path().join("server.pl"), SERVER).unwrap();
    let mut sup = RuntimeSupervisor::new(cfg);
    let secrets = load_or_create_secrets(tmp.path()).unwrap();
    let ready = sup.start_django_on_any_port(&secrets).unwrap();
    sup.start_worker(&secrets, &ready.url).unwrap();
    sup.server_url = Some(ready.url);
    (tmp, sup)
}

fn switch(sup: &mut RuntimeSupervisor, on: bool) {
    sup.share.host.set_on(on).unwrap();
    sup.share_switched();
}

fn until(sup: &RuntimeSupervisor, state: &str) {
    let late = Instant::now() + Duration::from_secs(10);
    while sup.share.host.status().state != state {
        assert!(Instant::now() < late, "not {state}: {:?}", sup.share.host.status());
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn lines(tmp: &TempDir, name: &str) -> usize {
    fs::read_to_string(tmp.path().join(name)).unwrap_or_default().lines().count()
}

fn alive(sup: &mut RuntimeSupervisor) -> bool {
    [&mut sup.django, &mut sup.worker].into_iter().all(|c| matches!(c.as_mut().unwrap().try_wait(), Ok(None)))
}

#[test]
fn it_starts_when_switched_on_and_stops_when_switched_off() {
    let (tmp, mut sup) = desk();
    assert!(sup.heal());
    assert_eq!((lines(&tmp, "shares"), sup.share.host.status().state), (0, "off"));
    switch(&mut sup, true);
    until(&sup, "on");
    assert_eq!((lines(&tmp, "shares"), lines(&tmp, "identities")), (1, 1));
    assert!(tmp.path().join("share.pid").exists() && sup.heal());
    let main = sup.django.as_ref().unwrap().id();

    switch(&mut sup, false);
    assert!(sup.share.server.is_none() && !tmp.path().join("share.pid").exists());
    assert!(sup.heal() && alive(&mut sup) && sup.django.as_ref().unwrap().id() == main);

    // On again: the same identity. Then the app closes, and the switch is remembered.
    switch(&mut sup, true);
    until(&sup, "on");
    assert_eq!(lines(&tmp, "identities"), 1);
    sup.stop();
    assert!(sup.share.server.is_none() && sup.share.host.wanted());
    assert_eq!(sup.share.host.status().state, "starting");
}

#[test]
fn its_troubles_never_touch_the_app() {
    let (tmp, mut sup) = desk();
    let main = (sup.django.as_ref().unwrap().id(), sup.worker.as_ref().unwrap().id());
    fs::write(tmp.path().join("share-dies"), "").unwrap();
    switch(&mut sup, true);
    until(&sup, "problem");
    for failures in 1..=6 {
        assert!(sup.heal(), "the app itself is well");
        assert_eq!((sup.share.failures, sup.failed_heals), (failures, 0));
        assert!(sup.share.server.is_none() && sup.share.again.is_some_and(|at| at > Instant::now()));
        assert!(sup.heal());
        assert_eq!(lines(&tmp, "shares"), failures as usize, "not before its time");
        sup.share.again = None;
        assert!(sup.heal());
        assert_eq!(sup.share.host.status().state, "problem", "no flicker while trying again");
        let late = Instant::now() + Duration::from_secs(10);
        while sup.share.host.progress() == Progress::Coming && Instant::now() < late {
            std::thread::sleep(Duration::from_millis(10));
        }
    }
    fs::remove_file(tmp.path().join("share-dies")).unwrap();
    sup.heal();
    sup.share.again = None;
    sup.heal();
    until(&sup, "on");

    // Killed from outside: noticed, and back after a wait.
    let pid = sup.share.server.as_ref().unwrap().id().to_string();
    let _ = Command::new("/bin/kill").args(["-KILL", &pid]).status();
    std::thread::sleep(Duration::from_millis(200));
    assert!(sup.heal());
    assert_eq!(sup.share.host.status().state, "problem");
    sup.share.again = None;
    assert!(sup.heal());
    until(&sup, "on");
    assert_eq!((sup.django.as_ref().unwrap().id(), sup.worker.as_ref().unwrap().id()), main);
    assert!(alive(&mut sup));
}

#[test]
fn it_is_away_during_a_restore_and_comes_back() {
    let (tmp, mut sup) = desk();
    switch(&mut sup, true);
    until(&sup, "on");
    let old = sup.share.server.as_ref().unwrap().id();
    let request = crate::supervisor::RestoreRequest { plan: "p".into(), word: "RESTORE".into(), key: "k".into() };
    let done = sup.restore_backup(&request).map_err(|e| e.message).unwrap();
    assert_eq!(done.state, crate::supervisor::RestoreState::Done);
    assert!(!tmp.path().join("still-there").exists(), "not while the copies change, nor before the new one is proven");
    assert_ne!(sup.share.server.as_ref().unwrap().id(), old);
    until(&sup, "on");
}

#[test]
fn a_leftover_of_an_earlier_run_is_ended_and_the_app_s_server_is_not() {
    let (tmp, mut sup) = desk();
    let mut left = Command::new("/bin/sh");
    let mut left = left.args(["-c", "/bin/sleep 60; :", "manage.py", "serve_desktop"]).process_group(0).spawn().unwrap();
    sup.write_pid_file(PID_FILE, left.id());
    sup.remove_pid_file("django.pid");
    sup.remove_pid_file("worker.pid");
    // This program is its parent, so it has to be collected before it counts as gone.
    let gone = std::thread::spawn(move || left.wait().unwrap());
    std::thread::sleep(Duration::from_millis(100));
    sup.cleanup_stale_processes();
    assert!(!gone.join().unwrap().success() && !tmp.path().join("share.pid").exists());
    assert!(alive(&mut sup));
}

#[test]
fn the_server_gets_none_of_the_settings_that_open_the_other_one() {
    let (tmp, sup) = desk();
    let secrets = load_or_create_secrets(tmp.path()).unwrap();
    let cmd = sup.share_command(&secrets);
    let set = |name: &str| cmd.get_envs().find(|(n, _)| *n == name).map(|(_, v)| v.map(|v| v.to_owned()));
    for name in NOT_FOR_SHARING {
        assert_eq!(set(name), Some(None), "{name}");
    }
    assert_eq!(set("CASEORG_NETWORK_SHARE"), Some(Some("1".into())));
    let own = sup.django_command(&secrets);
    assert!(own.get_envs().any(|(n, v)| n == "CASEORG_NETWORK_SHARE" && v.is_none()));
}

#[test]
fn it_waits_longer_each_time() {
    let waits: Vec<u64> = (1..=9).map(|n| wait_after(n).as_secs()).collect();
    assert_eq!(waits, [5, 10, 20, 40, 80, 160, 300, 300, 300]);
    assert_eq!(wait_after(u32::MAX).as_secs(), 300);
}
