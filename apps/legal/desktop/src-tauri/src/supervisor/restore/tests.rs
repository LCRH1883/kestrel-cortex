//! The talk with `manage.py restore_backup`, with stand-ins (/bin/sh) for the server, the worker and the command.
//! `tests/restore_backup.rs` does the same with the real programs and a throwaway database.

use super::*;
use crate::config::DesktopConfig;
use std::fs;
use std::net::TcpListener;
use std::process::Command;
use tempfile::{tempdir, TempDir};

/// A stand-in `manage.py`. The "server" answers every request; `worker-dies` and `server-dies` make them stop at once;
/// `script` is what the restore command does, with `ask` to put a question and read the answer.
const MANAGE: &str = r#"
case "$1" in
  serve_desktop)
    [ -e server-dies ] && exit 1
    echo "server" >> calls
    exec "$PERL" server.pl ;;
  qcluster) echo "worker" >> calls; [ -e worker-dies ] && exit 3; exec /bin/sleep 60 ;;
  restore_backup)
    read -r first; echo "$first" > first
    ask() { echo "{\"restore\":\"$1\"}"; read -r answer; echo "$1 $answer" >> answers; }
    echo "pikepdf says hello"
    . ./script ;;
esac
"#;

const SERVER: &str = r#"
use IO::Socket::INET; $| = 1;
my $s = IO::Socket::INET->new(Listen => 5, LocalAddr => "127.0.0.1", ReuseAddr => 1) or die;
my $p = $s->sockport; print "{\"status\":\"ready\",\"url\":\"http://127.0.0.1:$p\",\"port\":$p}\n";
while (my $c = $s->accept) { while (<$c>) { last if /^\r?\n$/ } print $c "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"; close $c }
"#;

fn desk(script: &str) -> (TempDir, RuntimeSupervisor) {
    let tmp = tempdir().unwrap();
    let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
    cfg.data_dir = tmp.path().to_owned();
    cfg.backend_dir = tmp.path().to_owned();
    cfg.python_bin = "/bin/sh".into();
    cfg.postgres_port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
    RuntimeSupervisor::prepare_directories(tmp.path()).unwrap();
    fs::write(tmp.path().join("manage.py"), MANAGE.replace("$PERL", "/usr/bin/perl")).unwrap();
    fs::write(tmp.path().join("server.pl"), SERVER).unwrap();
    fs::write(tmp.path().join("script"), script).unwrap();
    let mut sup = RuntimeSupervisor::new(cfg);
    sup.start_and_prove().unwrap();
    (tmp, sup)
}

fn text(tmp: &TempDir, name: &str) -> String {
    fs::read_to_string(tmp.path().join(name)).unwrap_or_default()
}

fn ask() -> RestoreRequest {
    RestoreRequest { plan: "p1".into(), word: "RESTORE".into(), key: "k1".into() }
}

const WHOLE: &str = "ask stop; ask start; echo '{\"restore\":\"done\",\"safety_backup\":\"x\"}'";
const UNDONE: &str = "ask stop; ask start; ask start; echo '{\"restore\":\"failed\",\"message\":\"Not done.\",\"running\":true}'";

#[test]
fn the_services_stop_and_start_when_asked() {
    let (tmp, mut sup) = desk(WHOLE);
    let old = (sup.django.as_ref().unwrap().id(), sup.worker.as_ref().unwrap().id());
    let done = sup.restore_backup(&ask()).map_err(|e| e.message).unwrap();
    assert_eq!((done.state, done.message), (RestoreState::Done, None));
    assert_eq!(Some(done.server_url.as_str()), sup.server_url());
    assert_eq!(text(&tmp, "first").trim(), r#"{"key":"k1","plan":"p1","word":"RESTORE"}"#);
    assert_eq!(text(&tmp, "answers"), "stop {\"ok\":true}\nstart {\"ok\":true}\n");
    assert!(!group_alive(old.0) && !group_alive(old.1));
    assert!(sup.heal() && !tmp.path().join("restore.pid").exists());
}

#[test]
fn a_refusal_comes_back_in_its_own_words_and_nothing_stops() {
    let (_tmp, mut sup) = desk("echo '{\"restore\":\"failed\",\"message\":\"Type RESTORE.\",\"running\":true}'");
    let server = sup.django.as_ref().unwrap().id();
    let said = sup.restore_backup(&ask()).map_err(|e| e.message).unwrap();
    assert_eq!((said.state, said.message.as_deref()), (RestoreState::Failed, Some("Type RESTORE.")));
    assert_eq!(sup.django.as_ref().unwrap().id(), server);
}

#[test]
fn a_worker_or_server_that_will_not_start_is_told_and_the_old_ones_run_again() {
    for (part, words) in [("worker-dies", "The background worker stopped again"), ("server-dies", "exited before becoming ready")] {
        // The part dies on the restored copy only: the command removes the reason when it puts the old copy back.
        let script = format!("ask stop; touch {part}; ask start; rm {part}; {}", UNDONE.replacen("ask stop; ask start; ", "", 1));
        let (tmp, mut sup) = desk(&script);
        let said = sup.restore_backup(&ask()).map_err(|e| e.message).unwrap();
        assert_eq!((said.state, said.message.as_deref()), (RestoreState::Failed, Some("Not done.")));
        let answers = text(&tmp, "answers");
        assert!(answers.contains("start {\"message\":") && answers.contains(words), "{answers}");
        assert!(answers.ends_with("start {\"ok\":true}\n"));
        assert!(sup.django.as_mut().unwrap().try_wait().unwrap().is_none());
        assert!(sup.worker.as_mut().unwrap().try_wait().unwrap().is_none());
    }
}

#[test]
fn a_worker_that_ignores_being_asked_to_stop_is_ended() {
    let (tmp, mut sup) = desk(WHOLE);
    sup.stop_worker();
    let mut stubborn = Command::new("/bin/sh");
    stubborn.args(["-c", "trap '' TERM; (trap '' TERM; while :; do /bin/sleep 1; done) & while :; do /bin/sleep 1; done"]);
    let child = stubborn.process_group(0).spawn().unwrap();
    let pid = child.id();
    sup.worker = Some(child);
    std::thread::sleep(Duration::from_millis(300));
    let done = sup.restore_backup(&ask()).map_err(|e| e.message).unwrap();
    assert_eq!(done.state, RestoreState::Done);
    assert!(!group_alive(pid), "it or what it started is still there");
    assert!(text(&tmp, "answers").starts_with("stop {\"ok\":true}"));
}

#[test]
fn a_command_that_stops_talking_makes_the_app_start_again() {
    // With no database here the start itself fails, which is what the window then shows.
    for script in ["ask stop; exit 9", "ask stop; kill -9 $$"] {
        let (tmp, mut sup) = desk(script);
        sup.config.backend_dir = tmp.path().join("gone after the command");
        fs::create_dir(&sup.config.backend_dir).unwrap();
        for f in ["manage.py", "script"] {
            fs::copy(tmp.path().join(f), sup.config.backend_dir.join(f)).unwrap();
        }
        fs::write(sup.config.backend_dir.join("server-dies"), "").unwrap();
        let err = sup.restore_backup(&ask()).err().expect("no server: not running");
        assert!(err.message.contains("exited before becoming ready"), "{}", err.message);
        assert!(text(&tmp, "logs/desktop.log").contains("Running manage.py upgrade before server startup"));
    }
}

#[test]
fn nothing_is_tried_while_the_app_is_not_running() {
    let mut cfg = DesktopConfig::from_env_map(&Default::default(), None);
    cfg.data_dir = tempdir().unwrap().path().join("data");
    let mut sup = RuntimeSupervisor::new(cfg);
    let said = sup.restore_backup(&ask()).map_err(|e| e.message).unwrap();
    assert_eq!(said.state, RestoreState::Failed);
    assert!(said.message.unwrap().contains("Nothing was changed"));
}

#[test]
fn an_unfinished_restore_stops_the_start_in_plain_words() {
    let (tmp, mut sup) = desk(WHOLE);
    fs::write(tmp.path().join("manage.py"), "exit 7\n").unwrap();
    let err = sup.run_database_upgrade(&load_or_create_secrets(tmp.path()).unwrap()).unwrap_err();
    assert!(err.message.contains("did not finish") && err.message.contains("Nothing was changed"));
    assert!(!sup.restore_available());
}
