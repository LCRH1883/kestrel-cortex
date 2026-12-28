//! The connecting side: reaching the other computer, and the local port whose bytes go there.

use super::connect::Connect;
use super::identity::Identity;
use super::listener::{HANDSHAKE, PIECE};
use super::tls::{self, Pin};
use super::runtime;
use std::net::TcpListener as StdListener;
use std::sync::Arc;
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::Semaphore;
use tokio::task::{AbortHandle, JoinSet};
use tokio::time::timeout;
use tokio_rustls::{client::TlsStream, TlsConnector};

/// How often a connection that was ended before anything was sent is tried again.
const TRIES: u32 = 4;
const REACH: Duration = Duration::from_secs(5);
const FIRST_ANSWER: Duration = Duration::from_secs(20);
/// Fewer than the other side allows to be unfinished at a time, so a busy page is never turned away.
const AT_ONCE: usize = 4;

pub struct Target {
    pub addresses: Vec<String>,
    pub port: u16,
    pub pin: Pin,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Miss {
    /// Nothing answers.
    Away,
    /// Something answers with another certificate.
    Another,
    /// The connection is made and then ended: this computer is not let in, or there are too many at once.
    Refused,
}

/// The first address behind which the right computer is. Its certificate has been checked when this returns.
pub async fn dial(target: &Target, identity: &Identity, protocol: &[u8]) -> Result<(TlsStream<TcpStream>, String), Miss> {
    let config = tls::client(identity, target.pin, protocol).map_err(|_| Miss::Away)?;
    let connector = TlsConnector::from(Arc::new(config));
    let mut miss = Miss::Away;
    for address in &target.addresses {
        let Ok(Ok(stream)) = timeout(REACH, TcpStream::connect((address.as_str(), target.port))).await else { continue };
        tls::prepare(&stream);
        match timeout(HANDSHAKE, connector.connect(tls::no_name(), stream)).await {
            Ok(Ok(stream)) if stream.get_ref().1.alpn_protocol() == Some(protocol) => return Ok((stream, address.clone())),
            Ok(Err(e)) if tls::is_another_computer(&e) => miss = Miss::Another,
            _ if miss == Miss::Away => miss = Miss::Refused,
            _ => {}
        }
    }
    Err(miss)
}

/// Ask for the smallest page: only then is it sure that the other side lets this computer in and its app answers.
pub async fn check(target: &Target, identity: &Identity) -> Result<String, Miss> {
    let (mut stream, address) = dial(target, identity, tls::TUNNEL).await?;
    let answered = timeout(FIRST_ANSWER, async {
        stream.write_all(b"GET /api/health/live HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n").await?;
        let mut start = [0u8; 12];
        stream.read_exact(&mut start).await?;
        std::io::Result::Ok(start.starts_with(b"HTTP/1.") && start.ends_with(b" 200"))
    })
    .await;
    match answered {
        Ok(Ok(true)) => Ok(address),
        _ => Err(Miss::Refused),
    }
}

pub fn run(socket: StdListener, connect: Arc<Connect>, id: String, identity: Arc<Identity>) -> AbortHandle {
    runtime().spawn(serve(socket, connect, id, identity)).abort_handle()
}

/// Ends, with everything it carries, when the window closes.
async fn serve(socket: StdListener, connect: Arc<Connect>, id: String, identity: Arc<Identity>) {
    let Ok(socket) = TcpListener::from_std(socket) else { return };
    let gate = Arc::new(Semaphore::new(AT_ONCE));
    let mut carried = JoinSet::new();
    loop {
        while carried.try_join_next().is_some() {}
        let Ok((stream, _)) = socket.accept().await else {
            tokio::time::sleep(Duration::from_millis(100)).await;
            continue;
        };
        carried.spawn(carry(stream, connect.clone(), id.clone(), identity.clone(), gate.clone()));
    }
}

async fn carry(mut window: TcpStream, connect: Arc<Connect>, id: String, identity: Arc<Identity>, gate: Arc<Semaphore>) {
    let _ = window.set_nodelay(true);
    let mut far = {
        let Ok(_one) = gate.acquire().await else { return };
        // Read each time: the address may have been corrected meanwhile.
        let Some(target) = connect.target(&id) else { return };
        let mut tried = 1;
        loop {
            match dial(&target, &identity, tls::TUNNEL).await {
                Ok((far, address)) => {
                    connect.worked(&id, &address);
                    break far;
                }
                Err(Miss::Refused) if tried < TRIES => {
                    tokio::time::sleep(Duration::from_millis(200) * tried).await;
                    tried += 1;
                }
                Err(_) => return,
            }
        }
    };
    let _ = tokio::io::copy_bidirectional_with_sizes(&mut window, &mut far, PIECE, PIECE).await;
}
