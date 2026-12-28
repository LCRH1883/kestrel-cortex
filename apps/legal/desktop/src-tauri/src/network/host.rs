//! This app as the one that shares: whether it is on, who may connect, who is connected, and the invite of the moment.
//! `supervisor/share.rs` runs the second server and says here how far it is; `listener` asks here about every connection.

use super::identity::{hex, sha256, Fingerprint, Identity};
use super::invite::{self, Invitation, Secret};
use super::store::{self, Allowed, ShareFile};
use super::{addresses, awake::Awake, clean_name, computer_name, listener, lock};
use crate::config::random_hex_token;
use chrono::{DateTime, SecondsFormat, Utc};
use serde::Serialize;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tokio::task::AbortHandle;

const INVITE_LASTS: Duration = Duration::from_secs(15 * 60);
const WRONG_TRIES: u32 = 10;
/// A page that is only being read has no open connection for a while; it still counts as connected.
const STILL_THERE: Duration = Duration::from_secs(60);
const NOTE_EVERY: Duration = Duration::from_secs(60);

#[derive(Debug, Clone, Serialize)]
pub struct ShareStatus {
    pub on: bool,
    pub state: &'static str,
    pub problem: Option<String>,
    pub name: String,
    pub addresses: Vec<String>,
    pub port: Option<u16>,
    pub computers: Vec<ComputerRow>,
    pub invite: Option<InviteRow>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ComputerRow {
    pub id: String,
    pub name: String,
    pub added_at: String,
    pub last_seen: Option<String>,
    pub connected: bool,
}

/// Not `Debug`: the code must not end up in a log.
#[derive(Clone, Serialize)]
pub struct InviteRow {
    pub code: String,
    pub expires_at: String,
}

impl std::fmt::Debug for InviteRow {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "invite until {}", self.expires_at)
    }
}

/// How far the start with this number has come.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Progress {
    Coming,
    Up,
    Failed,
}

struct Invite {
    secret: Secret,
    row: InviteRow,
    expires: DateTime<Utc>,
    // Both clocks: this one is not changed by setting the time, the other goes on while the computer sleeps.
    made: Instant,
    wrong: u32,
}

impl Invite {
    fn is_over(&self) -> bool {
        self.made.elapsed() >= INVITE_LASTS || Utc::now() >= self.expires
    }
}

struct Open {
    computer: String,
    stop: AbortHandle,
}

struct Running {
    accept: AbortHandle,
    port: u16,
    fingerprint: Fingerprint,
    _awake: Option<Awake>,
}

struct Inner {
    file: ShareFile,
    /// Counts starts and stops, so that what belongs to an earlier start can no longer change anything.
    turn: u64,
    failed: bool,
    problem: Option<String>,
    running: Option<Running>,
    invite: Option<Invite>,
    open: HashMap<u64, Open>,
    next: u64,
    active: HashMap<String, Instant>,
    noted: HashMap<String, Instant>,
}

/// What has to be stopped, once the lock is given back: a connection that ends asks for it.
struct Ended {
    running: Option<Running>,
    open: HashMap<u64, Open>,
}

impl Ended {
    fn end(self) {
        if let Some(running) = self.running {
            running.accept.abort();
        }
        for connection in self.open.into_values() {
            connection.stop.abort();
        }
    }
}

impl Inner {
    fn shut(&mut self) -> Ended {
        self.turn += 1;
        self.failed = false;
        self.problem = None;
        self.invite = None;
        self.active.clear();
        Ended { running: self.running.take(), open: std::mem::take(&mut self.open) }
    }
}

pub struct Host {
    data_dir: PathBuf,
    inner: Mutex<Inner>,
}

/// One open connection of an allowed computer; dropping it takes it off the list.
pub struct Seat {
    host: Arc<Host>,
    number: u64,
}

impl Drop for Seat {
    fn drop(&mut self) {
        self.host.left(self.number);
    }
}

fn now() -> String {
    Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true)
}

impl Host {
    pub fn new(data_dir: &Path) -> Arc<Self> {
        Arc::new(Self {
            data_dir: data_dir.to_owned(),
            inner: Mutex::new(Inner {
                file: store::load(&store::share_file(data_dir)),
                turn: 0,
                failed: false,
                problem: None,
                running: None,
                invite: None,
                open: HashMap::new(),
                next: 0,
                active: HashMap::new(),
                noted: HashMap::new(),
            }),
        })
    }

    /// The owner's switch, also across restarts.
    pub fn wanted(&self) -> bool {
        lock(&self.inner).file.on
    }

    /// Switching off cuts every connection at once; the caller then stops the server behind it.
    pub fn set_on(&self, on: bool) -> Result<(), String> {
        {
            let mut inner = lock(&self.inner);
            let mut file = inner.file.clone();
            file.on = on;
            if on {
                store::save(&store::share_file(&self.data_dir), &file)?;
            }
            inner.file = file;
            if inner.running.is_none() {
                inner.problem = None;
            }
        }
        if !on {
            self.close();
            // Off now even when it cannot be saved; the error says that it may come back with the next start.
            store::save(&store::share_file(&self.data_dir), &lock(&self.inner).file)?;
        }
        Ok(())
    }

    /// A new start. An earlier problem stays on the screen until this one is up.
    pub fn begin(&self) -> u64 {
        let mut inner = lock(&self.inner);
        let problem = inner.problem.clone();
        let ended = inner.shut();
        inner.problem = problem;
        let turn = inner.turn;
        drop(inner);
        ended.end();
        turn
    }

    pub fn progress(&self) -> Progress {
        let inner = lock(&self.inner);
        match (&inner.running, inner.failed) {
            (Some(_), _) => Progress::Up,
            (None, true) => Progress::Failed,
            (None, false) => Progress::Coming,
        }
    }

    /// The second server answers on `backend`: let other computers in.
    pub fn open(self: &Arc<Self>, turn: u64, identity: &Identity, backend: u16) -> Result<(), String> {
        let remembered = {
            let inner = lock(&self.inner);
            if inner.turn != turn {
                return Ok(());
            }
            inner.file.port
        };
        let prepared = listener::prepare(identity, remembered)?;
        let awake = Awake::begin();
        let mut inner = lock(&self.inner);
        if inner.turn != turn {
            return Ok(()); // Switched off meanwhile.
        }
        let port = prepared.port;
        if inner.file.port != port {
            let mut file = inner.file.clone();
            file.port = port;
            store::save(&store::share_file(&self.data_dir), &file)?;
            inner.file = file;
        }
        let accept = listener::run(prepared, self.clone(), turn, backend);
        inner.running = Some(Running { accept, port, fingerprint: identity.fingerprint, _awake: awake });
        inner.problem = None;
        Ok(())
    }

    /// The start with this number did not work out, or what it started has stopped.
    pub fn fail(&self, turn: u64, problem: &str) {
        let mut inner = lock(&self.inner);
        if inner.turn != turn {
            return;
        }
        let ended = inner.shut();
        inner.failed = true;
        inner.problem = Some(problem.into());
        drop(inner);
        ended.end();
    }

    pub fn turn(&self) -> u64 {
        lock(&self.inner).turn
    }

    /// Stop listening and end every connection and the invite. The switch stays as it is.
    pub fn close(&self) {
        let ended = lock(&self.inner).shut();
        ended.end();
    }

    /// Asked for every connection, so a removed computer is out at once. `start` begins passing on; it is called while
    /// the list is held, so that a removal at the same moment either refuses the connection or finds it and ends it.
    pub fn admit(self: &Arc<Self>, turn: u64, who: &Fingerprint, start: impl FnOnce(Seat) -> AbortHandle) -> bool {
        let mut inner = lock(&self.inner);
        if inner.turn != turn || inner.running.is_none() {
            return false;
        }
        let who = hex(who);
        let Some(computer) = inner.file.computers.iter().find(|c| c.fingerprint == who).map(|c| c.id.clone()) else {
            return false;
        };
        inner.next += 1;
        let number = inner.next;
        let stop = start(Seat { host: self.clone(), number });
        self.note(&mut inner, &computer);
        inner.open.insert(number, Open { computer, stop });
        true
    }

    fn left(&self, number: u64) {
        let mut inner = lock(&self.inner);
        if let Some(open) = inner.open.remove(&number) {
            self.note(&mut inner, &open.computer);
        }
    }

    fn note(&self, inner: &mut Inner, computer: &str) {
        let Some(row) = inner.file.computers.iter_mut().find(|c| c.id == computer) else { return };
        row.last_seen = Some(now());
        inner.active.insert(computer.into(), Instant::now());
        if inner.noted.get(computer).is_none_or(|t| t.elapsed() >= NOTE_EVERY) {
            inner.noted.insert(computer.into(), Instant::now());
            let _ = store::save(&store::share_file(&self.data_dir), &inner.file);
        }
    }

    pub fn status(&self) -> ShareStatus {
        let mut inner = lock(&self.inner);
        if inner.invite.as_ref().is_some_and(Invite::is_over) {
            inner.invite = None;
        }
        let on = inner.file.on;
        let state = match (on, &inner.running, &inner.problem) {
            (false, _, _) => "off",
            (true, Some(_), _) => "on",
            (true, None, Some(_)) => "problem",
            (true, None, None) => "starting",
        };
        let connected = |id: &str| {
            inner.running.is_some()
                && (inner.open.values().any(|o| o.computer == id)
                    || inner.active.get(id).is_some_and(|t| t.elapsed() < STILL_THERE))
        };
        ShareStatus {
            on,
            state,
            problem: if on { inner.problem.clone() } else { None },
            name: computer_name(),
            addresses: addresses::own().iter().map(ToString::to_string).collect(),
            port: inner.running.as_ref().map(|r| r.port),
            computers: inner
                .file
                .computers
                .iter()
                .map(|c| ComputerRow {
                    id: c.id.clone(),
                    name: c.name.clone(),
                    added_at: c.added_at.clone(),
                    last_seen: c.last_seen.clone(),
                    connected: connected(&c.id),
                })
                .collect(),
            invite: inner.invite.as_ref().map(|i| i.row.clone()),
        }
    }

    pub fn invite(&self) -> Result<(), String> {
        self.invite_at(addresses::own())
    }

    pub(super) fn invite_at(&self, addresses: Vec<std::net::Ipv4Addr>) -> Result<(), String> {
        let mut inner = lock(&self.inner);
        let Some(running) = &inner.running else {
            return Err("Sharing is not running yet. Wait until it is on, then make the invite code.".into());
        };
        if addresses.is_empty() {
            return Err("This computer is not connected to a network. Connect it, then make the invite code.".into());
        }
        let mut secret = Secret::default();
        getrandom::fill(&mut secret).map_err(|_| "Could not make an invite code. Try again.")?;
        let code = invite::write(&Invitation {
            port: running.port,
            print: invite::short(&running.fingerprint),
            secret,
            addresses,
        });
        let expires = Utc::now() + INVITE_LASTS;
        let row = InviteRow { code, expires_at: expires.to_rfc3339_opts(SecondsFormat::Secs, true) };
        inner.invite = Some(Invite { secret, row, expires, made: Instant::now(), wrong: 0 });
        Ok(())
    }

    pub fn cancel_invite(&self) {
        lock(&self.inner).invite = None;
    }

    /// Someone hands in a secret. True: that computer is now allowed, and the invite is used up.
    pub fn pair(&self, turn: u64, offered: &str, name: &str, who: &Fingerprint) -> bool {
        let mut inner = lock(&self.inner);
        if inner.turn != turn || inner.running.is_none() {
            return false;
        }
        let Some(invite) = inner.invite.as_mut() else { return false };
        if invite.is_over() {
            inner.invite = None;
            return false;
        }
        if !same(offered, &hex(&invite.secret)) {
            invite.wrong += 1;
            if invite.wrong >= WRONG_TRIES {
                inner.invite = None;
            }
            return false;
        }
        let Ok(id) = random_hex_token(8) else { return false };
        let fingerprint = hex(who);
        let name = Some(clean_name(name)).filter(|n| !n.is_empty()).unwrap_or_else(|| "Another computer".into());
        let mut file = inner.file.clone();
        match file.computers.iter_mut().find(|c| c.fingerprint == fingerprint) {
            Some(known) => known.name = name,
            None => file.computers.push(Allowed { id, name, fingerprint, added_at: now(), last_seen: None }),
        }
        if store::save(&store::share_file(&self.data_dir), &file).is_err() {
            return false;
        }
        inner.file = file;
        inner.invite = None;
        true
    }

    /// Not allowed any more, and its open connections end now.
    pub fn remove(&self, id: &str) -> Result<(), String> {
        let (stops, saved) = {
            let mut inner = lock(&self.inner);
            inner.file.computers.retain(|c| c.id != id);
            inner.active.remove(id);
            inner.noted.remove(id);
            let saved = store::save(&store::share_file(&self.data_dir), &inner.file);
            let numbers: Vec<u64> = inner.open.iter().filter(|(_, o)| o.computer == id).map(|(n, _)| *n).collect();
            (numbers.iter().filter_map(|n| inner.open.remove(n)).collect::<Vec<_>>(), saved)
        };
        for connection in stops {
            connection.stop.abort();
        }
        saved
    }

    #[cfg(test)]
    pub(super) fn end_invite_time(&self) {
        if let Some(invite) = lock(&self.inner).invite.as_mut() {
            invite.expires = Utc::now();
        }
    }
}

/// Takes the same time however much of it is right: only the hashes are compared, and all of them.
fn same(offered: &str, secret: &str) -> bool {
    let (a, b) = (sha256(offered.as_bytes()), sha256(secret.as_bytes()));
    std::hint::black_box(a.iter().zip(&b).fold(0u8, |seen, (x, y)| seen | (x ^ y))) == 0
}
