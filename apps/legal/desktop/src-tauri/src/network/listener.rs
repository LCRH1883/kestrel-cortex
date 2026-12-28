//! The open port of the computer that shares. It turns away strangers and passes an allowed computer's bytes to the
//! second local server, unread.

use super::host::{Host, Seat};
use super::identity::Identity;
use super::{addresses, lock, pairing, runtime, tls};
use std::collections::HashMap;
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpListener as StdListener};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{OwnedSemaphorePermit, Semaphore};
use tokio::task::{AbortHandle, JoinSet};
use tokio::time::timeout;
use tokio_rustls::{server::TlsStream, TlsAcceptor};

pub const HANDSHAKE: Duration = Duration::from_secs(8);
const LOCAL_CONNECT: Duration = Duration::from_secs(10);
const MOST_OPEN: usize = 128;
const MOST_WAITING: usize = 8;
pub const PIECE: usize = 64 * 1024;

pub struct Prepared {
    pub port: u16,
    socket: StdListener,
    acceptor: TlsAcceptor,
}

/// Open the remembered port, or any free one when another program has it.
pub fn prepare(identity: &Identity, remembered: u16) -> Result<Prepared, String> {
    let config = tls::server(identity).map_err(|_| "This computer's network identity cannot be used.")?;
    allow_enough_files();
    let socket = bind(Ipv4Addr::UNSPECIFIED, remembered)
        .map_err(|e| format!("Could not open a port on this computer's network: {e}"))?;
    let port = socket.local_addr().map_err(|e| e.to_string())?.port();
    Ok(Prepared { port, socket, acceptor: TlsAcceptor::from(Arc::new(config)) })
}

/// The wait is for an earlier socket of this app on the same port, which closes a moment after it is told to.
pub fn bind(address: Ipv4Addr, remembered: u16) -> std::io::Result<StdListener> {
    let mut socket = None;
    if remembered != 0 {
        for _ in 0..10 {
            socket = StdListener::bind((address, remembered)).ok();
            if socket.is_some() {
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }
    let socket = match socket {
        Some(socket) => socket,
        None => StdListener::bind((address, 0))?,
    };
    socket.set_nonblocking(true)?;
    Ok(socket)
}

/// A Mac app starts with room for 256 open files, and each connection takes two.
fn allow_enough_files() {
    #[cfg(unix)]
    // SAFETY: both calls get a valid pointer to a local value.
    unsafe {
        const ENOUGH: libc::rlim_t = 1024;
        let mut limit = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
        if libc::getrlimit(libc::RLIMIT_NOFILE, &mut limit) == 0 && limit.rlim_cur < ENOUGH {
            limit.rlim_cur = ENOUGH.min(limit.rlim_max);
            libc::setrlimit(libc::RLIMIT_NOFILE, &limit);
        }
    }
}

pub fn run(prepared: Prepared, host: Arc<Host>, turn: u64, backend: u16) -> AbortHandle {
    runtime().spawn(accept(prepared, host, turn, backend)).abort_handle()
}

async fn accept(prepared: Prepared, host: Arc<Host>, turn: u64, backend: u16) {
    let Ok(socket) = TcpListener::from_std(prepared.socket) else {
        host.fail(turn, "Could not open a port on this computer's network.");
        return;
    };
    let open = Arc::new(Semaphore::new(MOST_OPEN));
    let waiting = Arc::new(Waiting::default());
    // Dropped with this task, which ends every unfinished handshake too.
    let mut greetings = JoinSet::new();
    loop {
        while greetings.try_join_next().is_some() {}
        let Ok((stream, from)) = socket.accept().await else {
            tokio::time::sleep(Duration::from_millis(100)).await; // Too many open files, for example.
            continue;
        };
        if !addresses::is_private(from.ip()) {
            continue;
        }
        let Ok(place) = open.clone().try_acquire_owned() else { continue };
        let Some(turnstile) = waiting.enter(from.ip()) else { continue };
        greetings.spawn(greet(prepared.acceptor.clone(), stream, turnstile, place, host.clone(), turn, backend));
    }
}

async fn greet(
    acceptor: TlsAcceptor,
    stream: TcpStream,
    turnstile: Turnstile,
    place: OwnedSemaphorePermit,
    host: Arc<Host>,
    turn: u64,
    backend: u16,
) {
    tls::prepare(&stream);
    let Ok(Ok(stream)) = timeout(HANDSHAKE, acceptor.accept(stream)).await else { return };
    let connection = stream.get_ref().1;
    let Some(who) = tls::peer(connection) else { return };
    let protocol = connection.alpn_protocol().map(<[u8]>::to_vec);
    match protocol.as_deref() {
        Some(tls::TUNNEL) => {
            drop(turnstile);
            host.admit(turn, &who, |seat| runtime().spawn(pass_on(stream, backend, seat, place)).abort_handle());
        }
        // Anyone may try a code, so until it is answered it counts like an unfinished handshake.
        Some(tls::PAIR) => {
            pairing::answer(stream, &host, turn, &who).await;
            drop(turnstile);
        }
        _ => {}
    }
}

/// No time limit: a long upload, a long answer and a quiet page are all fine.
async fn pass_on(mut stream: TlsStream<TcpStream>, backend: u16, _seat: Seat, _place: OwnedSemaphorePermit) {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, backend));
    let Ok(Ok(mut server)) = timeout(LOCAL_CONNECT, TcpStream::connect(address)).await else { return };
    let _ = server.set_nodelay(true);
    let _ = tokio::io::copy_bidirectional_with_sizes(&mut stream, &mut server, PIECE, PIECE).await;
}

/// Unfinished handshakes and codes being handed in, counted per address, so one computer cannot take every place.
#[derive(Default)]
struct Waiting(Mutex<HashMap<IpAddr, usize>>);

struct Turnstile(Arc<Waiting>, IpAddr);

impl Waiting {
    fn enter(self: &Arc<Self>, address: IpAddr) -> Option<Turnstile> {
        let mut counts = lock(&self.0);
        let count = counts.entry(address).or_default();
        if *count >= MOST_WAITING {
            return None;
        }
        *count += 1;
        Some(Turnstile(self.clone(), address))
    }
}

impl Drop for Turnstile {
    fn drop(&mut self) {
        let mut counts = lock(&self.0 .0);
        if let Some(count) = counts.get_mut(&self.1) {
            *count -= 1;
            if *count == 0 {
                counts.remove(&self.1);
            }
        }
    }
}
