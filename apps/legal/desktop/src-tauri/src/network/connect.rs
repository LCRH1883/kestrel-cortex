//! The computers this one connects to: adding one with an invite code, and the tunnel behind its window.

use super::identity::{hex, Fingerprint, Identity};
use super::store::{self, ComputersFile, Known};
use super::tls::{self, Pin};
use super::tunnel::{self, Miss, Target};
use super::{clean_name, computer_name, invite, listener, lock, pairing, runtime};
use crate::config::random_hex_token;
use serde::Serialize;
use std::collections::HashMap;
use std::net::Ipv4Addr;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use tokio::task::AbortHandle;

const MOST_ADDRESSES: usize = 5;
const GONE: &str = "This computer is not in the list any more.";

#[derive(Debug, Clone, Serialize)]
pub struct ConnectRow {
    pub id: String,
    pub name: String,
    pub addresses: Vec<String>,
    pub port: u16,
    pub open: bool,
}

struct Inner {
    file: ComputersFile,
    tunnels: HashMap<String, (AbortHandle, u16)>,
}

pub struct Connect {
    file: PathBuf,
    inner: Mutex<Inner>,
    /// One pairing or opening at a time: a second click waits and finds the first one's result.
    busy: Mutex<()>,
}

impl Connect {
    pub fn new(data_dir: &Path) -> Arc<Self> {
        let file = store::computers_file(data_dir);
        let inner = Mutex::new(Inner { file: store::load(&file), tunnels: HashMap::new() });
        Arc::new(Self { file, inner, busy: Mutex::new(()) })
    }

    pub fn list(&self) -> Vec<ConnectRow> {
        let inner = lock(&self.inner);
        let row = |c: &Known| ConnectRow {
            id: c.id.clone(),
            name: c.name.clone(),
            addresses: c.addresses.clone(),
            port: c.port,
            open: inner.tunnels.contains_key(&c.id),
        };
        inner.file.computers.iter().map(row).collect()
    }

    /// Hand in the code, and remember the computer that accepted it. Waits for the network.
    pub fn add(&self, code: &str, name: &str, identity: &Identity) -> Result<(), String> {
        let _one = lock(&self.busy);
        let invitation = invite::read(code)?;
        if invitation.print == invite::short(&identity.fingerprint) {
            return Err("This invite code is from this computer. Use it on the other one.".into());
        }
        let name = Some(clean_name(name)).filter(|n| !n.is_empty()).unwrap_or_else(computer_name);
        let target = Target {
            addresses: invitation.addresses.iter().map(ToString::to_string).collect(),
            port: invitation.port,
            pin: Pin::Short(invitation.print),
        };
        let (answer, address, fingerprint) = runtime().block_on(async {
            let (stream, address) = tunnel::dial(&target, identity, tls::PAIR).await.map_err(|miss| match miss {
                Miss::Another => "A different computer answered at this address. Make a new invite code on the other computer.",
                _ => "The other computer cannot be reached. Check that both are on the same network, that Cortex Case is open \
there, and that its firewall allows Cortex Case.",
            })?;
            let print = tls::peer(stream.get_ref().1).ok_or("The other computer did not say who it is.")?;
            let answer = pairing::hand_in(stream, &invitation.secret, &name)
                .await
                .map_err(|_| "The other computer ended the connection. Try again.")?;
            Ok::<_, String>((answer, address, print))
        })?;
        let host = answer.ok_or("The other computer does not accept this code. It works once, for 15 minutes. Make a new one there.")?;
        self.remember(host, first(&address, target.addresses), target.port, &fingerprint)
    }

    fn remember(&self, name: String, addresses: Vec<String>, port: u16, fingerprint: &Fingerprint) -> Result<(), String> {
        let name = if name.is_empty() { "Another computer".into() } else { name };
        let fingerprint = hex(fingerprint);
        let id = random_hex_token(8)?;
        self.change(|file| {
            match file.computers.iter_mut().find(|c| c.fingerprint == fingerprint) {
                Some(known) => (known.name, known.addresses, known.port) = (name, addresses, port),
                None => file.computers.push(Known { id, name, addresses, port, fingerprint, local_port: 0 }),
            }
            Ok(())
        })
    }

    fn change(&self, edit: impl FnOnce(&mut ComputersFile) -> Result<(), String>) -> Result<(), String> {
        let mut inner = lock(&self.inner);
        let mut file = inner.file.clone();
        edit(&mut file)?;
        store::save(&self.file, &file)?;
        inner.file = file;
        Ok(())
    }

    /// Reach the computer and open its tunnel. The port on this computer, and the computer's name. Waits for the network.
    pub fn open(self: &Arc<Self>, id: &str, identity: Arc<Identity>) -> Result<(u16, String), String> {
        let _one = lock(&self.busy);
        let known = self.known(id).ok_or(GONE)?;
        if let Some((_, port)) = lock(&self.inner).tunnels.get(id) {
            return Ok((*port, known.name));
        }
        let target = self.target(id).ok_or(GONE)?;
        let name = &known.name;
        let address = runtime().block_on(tunnel::check(&target, &identity)).map_err(|miss| match miss {
            Miss::Away => format!(
                "{name} cannot be reached. Check that both computers are on the same network and that sharing is on there. \
If its address has changed, correct it here."
            ),
            Miss::Another => format!(
                "A different computer answered at the address of {name}. Correct the address, or connect again with a new \
invite code."
            ),
            Miss::Refused => format!(
                "{name} ended the connection. This computer may have been removed there. If so, connect again with a new \
invite code."
            ),
        })?;
        let socket = listener::bind(Ipv4Addr::LOCALHOST, known.local_port).map_err(|e| format!("Could not open the connection: {e}"))?;
        let port = socket.local_addr().map_err(|e| e.to_string())?.port();
        self.change(|file| {
            let row = file.computers.iter_mut().find(|c| c.id == id).ok_or(GONE)?;
            row.local_port = port;
            row.addresses = first(&address, std::mem::take(&mut row.addresses));
            Ok(())
        })?;
        let tunnel = tunnel::run(socket, self.clone(), id.into(), identity);
        lock(&self.inner).tunnels.insert(id.into(), (tunnel, port));
        Ok((port, known.name))
    }

    /// The window has closed: nothing on this computer leads there any more.
    pub fn close(&self, id: &str) {
        let tunnel = lock(&self.inner).tunnels.remove(id);
        if let Some((tunnel, _)) = tunnel {
            tunnel.abort();
        }
    }

    /// `typed`: an IPv4 address or a name, and a port if it is another one. Tried first from now on.
    pub fn set_address(&self, id: &str, typed: &str) -> Result<(), String> {
        let (address, port) = read_address(typed)?;
        self.change(|file| {
            let row = file.computers.iter_mut().find(|c| c.id == id).ok_or(GONE)?;
            row.addresses = first(&address, std::mem::take(&mut row.addresses));
            row.port = port.unwrap_or(row.port);
            Ok(())
        })
    }

    pub fn forget(&self, id: &str) -> Result<(), String> {
        self.close(id);
        self.change(|file| {
            file.computers.retain(|c| c.id != id);
            Ok(())
        })
    }

    fn known(&self, id: &str) -> Option<Known> {
        lock(&self.inner).file.computers.iter().find(|c| c.id == id).cloned()
    }

    pub(super) fn target(&self, id: &str) -> Option<Target> {
        let known = self.known(id)?;
        let mut print = Fingerprint::default();
        if known.fingerprint.len() != 64 || !known.fingerprint.is_ascii() {
            return None;
        }
        for (byte, pair) in print.iter_mut().zip(known.fingerprint.as_bytes().as_chunks::<2>().0) {
            *byte = u8::from_str_radix(std::str::from_utf8(pair).ok()?, 16).ok()?;
        }
        Some(Target { addresses: known.addresses, port: known.port, pin: Pin::Full(print) })
    }

    /// The address that answered goes first, so the next connection does not wait for the others.
    pub(super) fn worked(&self, id: &str, address: &str) {
        let mut inner = lock(&self.inner);
        if let Some(row) = inner.file.computers.iter_mut().find(|c| c.id == id) {
            if row.addresses.first().is_some_and(|a| a != address) {
                row.addresses = first(address, std::mem::take(&mut row.addresses));
            }
        }
    }
}

fn first(address: &str, others: Vec<String>) -> Vec<String> {
    let mut out = vec![address.to_string()];
    out.extend(others.into_iter().filter(|a| a != address));
    out.truncate(MOST_ADDRESSES);
    out
}

fn read_address(typed: &str) -> Result<(String, Option<u16>), String> {
    let wrong = || "Type an address like 192.168.1.20 or a computer name, with :port at the end if it needs one.".to_string();
    let typed = typed.trim();
    let (host, port) = match typed.split_once(':') {
        Some((host, port)) => (host, Some(port.parse::<u16>().ok().filter(|p| *p != 0).ok_or_else(wrong)?)),
        None => (typed, None),
    };
    let numbers_only = host.chars().all(|c| c.is_ascii_digit() || c == '.');
    let part = |p: &str| {
        !p.is_empty()
            && p.len() <= 63
            && !p.starts_with('-')
            && !p.ends_with('-')
            && p.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
    };
    let fine = if numbers_only {
        host.parse::<Ipv4Addr>().is_ok()
    } else {
        host.len() <= 253 && host.trim_end_matches('.').split('.').all(part)
    };
    if fine { Ok((host.to_ascii_lowercase(), port)) } else { Err(wrong()) }
}
