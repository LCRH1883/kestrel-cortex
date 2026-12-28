//! AI provider keys in this computer's own password store: the login keychain on a Mac, Credential Manager on
//! Windows, the keyring on Linux. What follows is about the Mac; `linux.rs` and `windows.rs` say what differs there.
//!
//! The Python server and worker ask for a key by starting this app's own signed program with `--key-store` and one JSON
//! line on standard input; the answer is one JSON line on standard output. Nothing is ever on the command line.
//! The app's program does the keychain work, not the bundled Python, because macOS ties a saved key to the program that
//! saved it: other Python programs must not get it, and only this program can check who asks.
//! Builds without a Developer ID (all builds so far) are signed ad hoc. macOS takes each one for a new program, so after
//! an update `get` answers "refused" and the key must be saved again. `set` replaces the old item.
//!
//! No keychain window is ever shown (it would hang a background job); a locked or refused keychain is an answer.
//! Only a process started by the running app may ask, so another program cannot use this app to read the keys.

#[cfg(target_os = "linux")]
mod linux;
#[cfg(target_os = "windows")]
mod windows;

use crate::config::resolve_data_dir;
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::Read;
use std::path::Path;

pub const COMMAND: &str = "--key-store";
const MAX_REQUEST: u64 = 16 * 1024;
const SERVICE: &str = "Cortex Case AI keys";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum KeyError {
    /// The login keychain is locked.
    Locked,
    /// macOS will not open this saved key for this copy of the app.
    Refused,
    /// The request did not come from the running app.
    NotAllowed,
    Unavailable,
    BadRequest,
    Failed,
}

impl KeyError {
    fn code(self) -> &'static str {
        match self {
            KeyError::Locked => "locked",
            KeyError::Refused => "refused",
            KeyError::NotAllowed => "not_allowed",
            KeyError::Unavailable => "unavailable",
            KeyError::BadRequest => "bad_request",
            KeyError::Failed => "failed",
        }
    }
}

// No Debug: it holds the key.
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "lowercase", deny_unknown_fields)]
enum Request {
    List,
    Get { name: String },
    Set { name: String, key: String },
    Remove { name: String },
}

trait Store {
    /// The names that have a saved key. Never opens a key.
    fn list(&self) -> Result<Vec<String>, KeyError>;
    fn get(&self, name: &str) -> Result<Option<String>, KeyError>;
    fn set(&self, name: &str, key: &str) -> Result<(), KeyError>;
    fn remove(&self, name: &str) -> Result<(), KeyError>;
}

/// `provider:OPENAI_API_KEY` or `agent:claude`.
fn valid_name(name: &str) -> bool {
    name.len() <= 200
        && name.split_once(':').is_some_and(|(kind, rest)| {
            matches!(kind, "provider" | "agent")
                && !rest.is_empty()
                && rest.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
        })
}

fn answer(store: &dyn Store, raw: &str) -> Value {
    let result = match serde_json::from_str::<Request>(raw) {
        Err(_) => Err(KeyError::BadRequest),
        Ok(Request::List) => store.list().map(|names| json!({"ok": true, "names": names})),
        Ok(Request::Get { name } | Request::Set { name, .. } | Request::Remove { name }) if !valid_name(&name) => {
            Err(KeyError::BadRequest)
        }
        Ok(Request::Get { name }) => store.get(&name).map(|key| json!({"ok": true, "key": key})),
        Ok(Request::Set { name, key }) if !key.is_empty() => store.set(&name, &key).map(|()| json!({"ok": true})),
        Ok(Request::Set { .. }) => Err(KeyError::BadRequest),
        Ok(Request::Remove { name }) => store.remove(&name).map(|()| json!({"ok": true})),
    };
    result.unwrap_or_else(refusal)
}

fn refusal(error: KeyError) -> Value {
    json!({"ok": false, "error": error.code()})
}

/// `cortex-case --key-store`: answer one request and stop. Never opens a window, the database or any service.
pub fn run_command() {
    let mut raw = String::new();
    let reply = match std::io::stdin().take(MAX_REQUEST).read_to_string(&mut raw) {
        Ok(_) => answer_from_this_computer(&raw),
        Err(_) => refusal(KeyError::BadRequest),
    };
    println!("{reply}");
}

/// The usual data folder has the plain name. Another folder (a test copy) has its own keys.
fn service_name(data_dir: &str) -> String {
    if data_dir.is_empty() || Path::new(data_dir) == resolve_data_dir(None) {
        SERVICE.into()
    } else {
        format!("{SERVICE} ({data_dir})")
    }
}

fn answer_from_this_computer(raw: &str) -> Value {
    #[cfg(target_os = "linux")]
    use linux::{parent_of, program_of, Keyring as Saved};
    #[cfg(target_os = "macos")]
    use macos::{parent_of, program_of, Keychain as Saved};
    #[cfg(target_os = "windows")]
    use windows::{parent_of, program_of, CredentialManager as Saved};

    if !started_by_this_app(parent_of, program_of) {
        return refusal(KeyError::NotAllowed);
    }
    match Saved::open(service_name(&std::env::var("DATA_DIR").unwrap_or_default())) {
        Ok(store) => answer(&store, raw),
        Err(error) => refusal(error),
    }
}

/// True when a parent, grandparent… of this process is this same program: the running app.
fn started_by_this_app<P: PartialEq>(parent_of: fn(u32) -> Option<u32>, program_of: fn(u32) -> Option<P>) -> bool {
    let me = std::process::id();
    program_of(me).is_some_and(|own| {
        std::iter::successors(parent_of(me), |pid| parent_of(*pid))
            .take(32)
            .any(|pid| program_of(pid).as_ref() == Some(&own))
    })
}

#[cfg(target_os = "macos")]
mod macos {
    use super::{KeyError, Store};
    use security_framework::base::Error;
    use security_framework::item::{ItemClass, ItemSearchOptions, Limit, Reference, SearchResult};
    use security_framework::os::macos::keychain::{KeychainUserInteractionLock, SecKeychain};
    use std::path::PathBuf;

    const NOT_FOUND: i32 = -25300; // errSecItemNotFound
    const UNLOCKED: u32 = 1; // kSecUnlockStateStatus

    #[link(name = "Security", kind = "framework")]
    extern "C" {
        fn SecKeychainGetStatus(keychain: *const std::ffi::c_void, status: *mut u32) -> i32;
    }

    pub struct Keychain {
        keychain: SecKeychain,
        service: String,
        locked: bool,
        // Dropping it would allow keychain windows again.
        _no_windows: KeychainUserInteractionLock,
    }

    fn refused(_error: Error) -> KeyError {
        KeyError::Refused
    }

    impl Keychain {
        pub fn open(service: String) -> Result<Self, KeyError> {
            let no_windows = SecKeychain::disable_user_interaction().map_err(|_| KeyError::Failed)?;
            let keychain = SecKeychain::default().map_err(|_| KeyError::Failed)?;
            let mut status = 0;
            // Null means the default keychain, the one opened above.
            let code = unsafe { SecKeychainGetStatus(std::ptr::null(), &mut status) };
            Ok(Self { keychain, service, locked: code == 0 && status & UNLOCKED == 0, _no_windows: no_windows })
        }

        #[cfg(test)]
        pub fn at(keychain: SecKeychain, locked: bool) -> Self {
            let no_windows = SecKeychain::disable_user_interaction().unwrap();
            Self { keychain, service: "Cortex Case test".into(), locked, _no_windows: no_windows }
        }

        fn search(&self) -> ItemSearchOptions {
            let mut options = ItemSearchOptions::new();
            options
                .keychains(std::slice::from_ref(&self.keychain))
                .class(ItemClass::generic_password())
                .service(&self.service);
            options
        }

        fn has(&self, name: &str) -> Result<bool, KeyError> {
            Ok(self.list()?.iter().any(|n| n == name))
        }

        fn unlocked(&self) -> Result<(), KeyError> {
            if self.locked { Err(KeyError::Locked) } else { Ok(()) }
        }
    }

    impl Store for Keychain {
        fn list(&self) -> Result<Vec<String>, KeyError> {
            // Attributes only: this needs no permission and works while the keychain is locked.
            match self.search().load_attributes(true).limit(Limit::All).search() {
                Ok(found) => Ok(found.iter().filter_map(|r| r.simplify_dict()?.remove("acct")).collect()),
                Err(e) if e.code() == NOT_FOUND => Ok(vec![]),
                Err(_) => Err(KeyError::Failed),
            }
        }

        fn get(&self, name: &str) -> Result<Option<String>, KeyError> {
            if !self.has(name)? {
                return Ok(None);
            }
            self.unlocked()?;
            let (password, _item) = self.keychain.find_generic_password(&self.service, name).map_err(refused)?;
            String::from_utf8(password.as_ref().to_vec()).map(Some).map_err(|_| KeyError::Failed)
        }

        fn set(&self, name: &str, key: &str) -> Result<(), KeyError> {
            self.unlocked()?;
            if self.keychain.set_generic_password(&self.service, name, key.as_bytes()).is_ok() {
                return Ok(());
            }
            // A key saved by a differently signed copy cannot be changed, only replaced.
            self.remove(name)?;
            self.keychain.add_generic_password(&self.service, name, key.as_bytes()).map_err(|_| KeyError::Failed)
        }

        fn remove(&self, name: &str) -> Result<(), KeyError> {
            match self.search().account(name).load_refs(true).limit(Limit::All).search() {
                Ok(found) => {
                    for result in found {
                        if let SearchResult::Ref(Reference::KeychainItem(item)) = result {
                            item.delete();
                        }
                    }
                }
                Err(e) if e.code() == NOT_FOUND => return Ok(()),
                Err(_) => return Err(KeyError::Failed),
            }
            // delete() reports nothing, so look again.
            if self.has(name)? { Err(KeyError::Failed) } else { Ok(()) }
        }
    }

    pub fn parent_of(pid: u32) -> Option<u32> {
        // SAFETY: proc_bsdinfo is plain data and the size given is its own.
        let mut info: libc::proc_bsdinfo = unsafe { std::mem::zeroed() };
        let size = std::mem::size_of::<libc::proc_bsdinfo>() as i32;
        let got = unsafe { libc::proc_pidinfo(pid as i32, libc::PROC_PIDTBSDINFO, 0, (&raw mut info).cast(), size) };
        (got == size && info.pbi_ppid > 1).then_some(info.pbi_ppid)
    }

    pub fn program_of(pid: u32) -> Option<PathBuf> {
        let mut buf = vec![0u8; libc::PROC_PIDPATHINFO_MAXSIZE as usize];
        // SAFETY: the buffer is as long as the size given.
        let len = unsafe { libc::proc_pidpath(pid as i32, buf.as_mut_ptr().cast(), buf.len() as u32) };
        (len > 0).then(|| PathBuf::from(String::from_utf8_lossy(&buf[..len as usize]).into_owned()))
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use security_framework::os::macos::keychain::CreateOptions;
        use std::process::Command;
        use std::sync::{Mutex, MutexGuard};

        /// "No keychain windows" is one switch for the whole program, so these tests take turns.
        static TURN: Mutex<()> = Mutex::new(());

        /// A keychain file in a temporary folder. The login keychain is never opened.
        struct TempKeychain {
            _turn: MutexGuard<'static, ()>,
            path: PathBuf,
            _dir: tempfile::TempDir,
        }

        impl TempKeychain {
            fn new() -> (Self, SecKeychain) {
                let turn = TURN.lock().unwrap_or_else(|e| e.into_inner());
                let dir = tempfile::tempdir().unwrap();
                let path = dir.path().canonicalize().unwrap().join("cortex-test.keychain-db");
                let keychain = CreateOptions::new().password("synthetic").create(&path).unwrap();
                (Self { _turn: turn, path, _dir: dir }, keychain)
            }
        }

        impl Drop for TempKeychain {
            fn drop(&mut self) {
                // Also takes it off the user's keychain list.
                let _ = Command::new("/usr/bin/security").arg("delete-keychain").arg(&self.path).status();
            }
        }

        #[test]
        fn saves_replaces_and_removes_in_a_temporary_keychain() {
            let (_file, keychain) = TempKeychain::new();
            let store = Keychain::at(keychain, false);
            let name = "provider:OPENAI_API_KEY";
            assert_eq!(store.list(), Ok(vec![]));
            assert_eq!(store.get(name), Ok(None));
            store.set(name, "synthetic-one").unwrap();
            store.set("agent:codex", "synthetic-agent").unwrap();
            store.set(name, "synthetic-two").unwrap();
            assert_eq!(store.get(name), Ok(Some("synthetic-two".into())));
            let mut names = store.list().unwrap();
            names.sort();
            assert_eq!(names, ["agent:codex", name]);
            store.remove(name).unwrap();
            store.remove(name).unwrap();
            assert_eq!(store.get(name), Ok(None));
            assert_eq!(store.get("agent:codex"), Ok(Some("synthetic-agent".into())));
        }

        #[test]
        fn a_key_saved_by_another_program_is_refused_without_a_window_and_can_be_replaced() {
            let (file, keychain) = TempKeychain::new();
            let name = "provider:OPENAI_API_KEY";
            let added = Command::new("/usr/bin/security")
                .args(["add-generic-password", "-s", "Cortex Case test", "-a", name, "-w", "synthetic-other"])
                .args(["-T", "/usr/bin/security"])
                .arg(&file.path)
                .status()
                .unwrap();
            assert!(added.success());
            let store = Keychain::at(keychain, false);
            assert_eq!(store.list(), Ok(vec![name.to_string()]));
            assert_eq!(store.get(name), Err(KeyError::Refused));
            store.set(name, "synthetic-new").unwrap();
            assert_eq!(store.get(name), Ok(Some("synthetic-new".into())));
        }

        #[test]
        fn a_locked_keychain_answers_at_once() {
            let (file, keychain) = TempKeychain::new();
            Keychain::at(keychain.clone(), false).set("agent:claude", "synthetic").unwrap();
            assert!(Command::new("/usr/bin/security").arg("lock-keychain").arg(&file.path).status().unwrap().success());
            // Even if the lock is not noticed first, macOS refuses at once and shows nothing.
            assert_eq!(Keychain::at(keychain.clone(), false).get("agent:claude"), Err(KeyError::Refused));
            let locked = Keychain::at(keychain, true);
            assert_eq!(locked.list(), Ok(vec!["agent:claude".to_string()]));
            assert_eq!(locked.get("agent:claude"), Err(KeyError::Locked));
            assert_eq!(locked.set("agent:claude", "other"), Err(KeyError::Locked));
            assert_eq!(locked.get("agent:codex"), Ok(None));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::collections::BTreeMap;

    #[derive(Default)]
    struct Fake(RefCell<BTreeMap<String, String>>);

    impl Store for Fake {
        fn list(&self) -> Result<Vec<String>, KeyError> {
            Ok(self.0.borrow().keys().cloned().collect())
        }
        fn get(&self, name: &str) -> Result<Option<String>, KeyError> {
            Ok(self.0.borrow().get(name).cloned())
        }
        fn set(&self, name: &str, key: &str) -> Result<(), KeyError> {
            self.0.borrow_mut().insert(name.into(), key.into());
            Ok(())
        }
        fn remove(&self, name: &str) -> Result<(), KeyError> {
            self.0.borrow_mut().remove(name);
            Ok(())
        }
    }

    #[test]
    fn answers_requests() {
        let store = Fake::default();
        let ask = |raw: &str| answer(&store, raw);
        assert_eq!(ask(r#"{"op":"get","name":"agent:claude"}"#), json!({"ok": true, "key": null}));
        assert_eq!(ask(r#"{"op":"set","name":"agent:claude","key":"synthetic"}"#), json!({"ok": true}));
        assert_eq!(ask(r#"{"op":"list"}"#), json!({"ok": true, "names": ["agent:claude"]}));
        assert_eq!(ask(r#"{"op":"get","name":"agent:claude"}"#), json!({"ok": true, "key": "synthetic"}));
        assert_eq!(ask(r#"{"op":"remove","name":"agent:claude"}"#), json!({"ok": true}));
        assert_eq!(ask(r#"{"op":"list"}"#), json!({"ok": true, "names": []}));
    }

    #[test]
    fn bad_requests_are_refused_without_repeating_them() {
        let store = Fake::default();
        for raw in [
            "",
            "synthetic",
            r#"{"op":"set","name":"agent:claude","key":""}"#,
            r#"{"op":"set","name":"other:thing","key":"synthetic"}"#,
            r#"{"op":"get","name":"provider:"}"#,
            r#"{"op":"get","name":"provider:A B"}"#,
        ] {
            assert_eq!(answer(&store, raw), json!({"ok": false, "error": "bad_request"}), "{raw}");
        }
        assert!(store.0.borrow().is_empty());
    }

    #[test]
    fn another_data_folder_has_its_own_keys() {
        let usual = resolve_data_dir(None);
        assert_eq!(service_name(""), SERVICE);
        assert_eq!(service_name(usual.to_str().unwrap()), SERVICE);
        assert_eq!(service_name("/tmp/copy"), "Cortex Case AI keys (/tmp/copy)");
    }

    #[test]
    #[cfg(unix)]
    fn only_a_process_started_by_the_app_may_ask() {
        #[cfg(target_os = "linux")]
        use super::linux::{parent_of, program_of};
        #[cfg(target_os = "macos")]
        use super::macos::{parent_of, program_of};
        use std::process::Command;
        // Run again by this program, through a shell (as the worker is one step away from the app).
        if std::env::var_os("KEY_STORE_TEST_CHILD").is_some() {
            assert!(started_by_this_app(parent_of, program_of));
            return;
        }
        // This test program was started by cargo or a shell, not by a copy of itself.
        assert!(!started_by_this_app(parent_of, program_of));
        let again = Command::new("/bin/sh")
            .args(["-c", "\"$0\" --exact key_store::tests::only_a_process_started_by_the_app_may_ask; exit $?"])
            .arg(std::env::current_exe().unwrap())
            .env("KEY_STORE_TEST_CHILD", "1")
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&again.stdout).into_owned();
        assert!(again.status.success() && said.contains("1 passed"), "{said}");
        let me = std::process::id();
        assert!(program_of(me).is_some());
        let mut child = Command::new("/bin/sleep").arg("30").spawn().unwrap();
        assert_eq!(parent_of(child.id()), Some(me));
        let _ = child.kill();
        let _ = child.wait();
    }
}
