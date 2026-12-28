//! Both computers in one program, over real TLS on this computer's own addresses, with a small web server standing in
//! for the app's second one.

use super::invite::{self, Invitation};
use super::tls::{self, Pin};
use super::tunnel::{self, Miss, Target};
use super::{addresses, clean_name, made_up, runtime, Connect, Host, Identity, Progress};
use rustls::{ClientConfig, RootCertStore};
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tempfile::{tempdir, TempDir};
use tokio::io::{AsyncReadExt, AsyncWriteExt};

const HERE: Ipv4Addr = Ipv4Addr::LOCALHOST;
const BIG: usize = 20 * 1024 * 1024;

/// A data folder with an identity of its own.
fn computer() -> (TempDir, Arc<Identity>) {
    let dir = tempdir().unwrap();
    fs::create_dir(dir.path().join("network")).unwrap();
    made_up::write(&dir.path().join("network"));
    let identity = Arc::new(Identity::load(dir.path()).unwrap());
    (dir, identity)
}

/// The stand-in web server, and how many connections have reached it.
fn web_server() -> (u16, Arc<AtomicUsize>) {
    let socket = TcpListener::bind((HERE, 0)).unwrap();
    let port = socket.local_addr().unwrap().port();
    let reached = Arc::new(AtomicUsize::new(0));
    let count = reached.clone();
    std::thread::spawn(move || {
        for stream in socket.incoming().flatten() {
            count.fetch_add(1, Ordering::SeqCst);
            std::thread::spawn(move || answer(stream));
        }
    });
    (port, reached)
}

fn answer(stream: TcpStream) -> Option<()> {
    let mut out = stream.try_clone().ok()?;
    let mut reader = BufReader::new(stream);
    loop {
        let mut request = String::new();
        reader.read_line(&mut request).ok().filter(|n| *n > 0)?;
        let mut length = 0;
        loop {
            let mut line = String::new();
            reader.read_line(&mut line).ok().filter(|n| *n > 0)?;
            if let Some((_, n)) = line.to_ascii_lowercase().split_once("content-length:") {
                length = n.trim().parse().unwrap();
            }
            if line.trim().is_empty() {
                break;
            }
        }
        let mut body = vec![0; length];
        reader.read_exact(&mut body).ok()?;
        let path = request.split(' ').nth(1)?.to_string();
        let reply = match path.as_str() {
            "/hold" => {
                out.write_all(b"holding").ok()?;
                let _ = reader.read(&mut [0]); // until the other side goes
                return None;
            }
            "/big" => big(),
            "/up" => super::identity::hex(&super::identity::sha256(&body)).into_bytes(),
            _ => path.into_bytes(),
        };
        write!(out, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n", reply.len()).ok()?;
        out.write_all(&reply).ok()?;
    }
}

fn big() -> Vec<u8> {
    (0..BIG).map(|i| (i * 7 % 251) as u8).collect()
}

struct Pair {
    host_dir: TempDir,
    host: Arc<Host>,
    host_identity: Arc<Identity>,
    turn: u64,
    port: u16,
    backend: u16,
    reached: Arc<AtomicUsize>,
    laptop_dir: TempDir,
    laptop: Arc<Connect>,
    laptop_identity: Arc<Identity>,
}

impl Pair {
    /// Sharing is on; nobody is allowed yet.
    fn new() -> Self {
        let (host_dir, host_identity) = computer();
        let (laptop_dir, laptop_identity) = computer();
        let (backend, reached) = web_server();
        let host = Host::new(host_dir.path());
        host.set_on(true).unwrap();
        assert_eq!(host.status().state, "starting");
        let turn = host.begin();
        host.open(turn, &host_identity, backend).unwrap();
        let port = host.status().port.unwrap();
        let laptop = Connect::new(laptop_dir.path());
        Self { host_dir, host, host_identity, turn, port, backend, reached, laptop_dir, laptop, laptop_identity }
    }

    fn code(&self) -> String {
        self.host.invite_at(vec![HERE]).unwrap();
        self.host.status().invite.unwrap().code
    }

    fn joined() -> (Self, String) {
        let pair = Self::new();
        pair.laptop.add(&pair.code(), "Office laptop", &pair.laptop_identity).unwrap();
        let id = pair.laptop.list()[0].id.clone();
        (pair, id)
    }

    fn open(&self, id: &str) -> u16 {
        self.laptop.open(id, self.laptop_identity.clone()).unwrap().0
    }

    fn reached(&self) -> usize {
        self.reached.load(Ordering::SeqCst)
    }

    fn target(&self, pin: Pin) -> Target {
        Target { addresses: vec![HERE.to_string()], port: self.port, pin }
    }
}

fn soon(what: &str, mut done: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(5);
    while !done() {
        assert!(Instant::now() < until, "not in time: {what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn get(port: u16, path: &str) -> Vec<u8> {
    let mut answer = ureq::get(format!("http://127.0.0.1:{port}{path}")).call().unwrap();
    answer.body_mut().with_config().limit(BIG as u64 + 1).read_to_vec().unwrap()
}

/// A connection that the stand-in server keeps open.
fn held(port: u16) -> TcpStream {
    let mut stream = TcpStream::connect((HERE, port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    stream.write_all(b"GET /hold HTTP/1.1\r\n\r\n").unwrap();
    let mut said = [0; 7];
    stream.read_exact(&mut said).unwrap();
    assert_eq!(&said, b"holding");
    stream
}

/// Ended, as opposed to quiet: waiting longer than the time limit is an error of another kind.
fn is_cut(stream: &mut TcpStream) -> bool {
    match stream.read(&mut [0]) {
        Ok(n) => n == 0,
        Err(e) => e.kind() == std::io::ErrorKind::ConnectionReset,
    }
}

#[test]
fn an_allowed_computer_gets_through_with_large_files_and_many_requests() {
    let (pair, id) = Pair::joined();
    assert_eq!(pair.reached(), 0, "pairing stays outside the app");
    let port = pair.open(&id);
    assert_eq!(get(port, "/hello"), b"/hello");
    assert!(get(port, "/big") == big());
    let digest = ureq::post(format!("http://127.0.0.1:{port}/up")).send(&big()[..]).unwrap().body_mut().read_to_string().unwrap();
    assert_eq!(digest, super::identity::hex(&super::identity::sha256(&big())));

    let many: Vec<_> = (0..40).map(|i| std::thread::spawn(move || (get(port, &format!("/{i}")), i))).collect();
    for one in many {
        let (said, i) = one.join().unwrap();
        assert_eq!(said, format!("/{i}").into_bytes());
    }

    let status = pair.host.status();
    assert_eq!((status.state, status.computers.len(), status.invite.is_none()), ("on", 1, true));
    let row = &status.computers[0];
    assert!(row.connected && row.last_seen.is_some() && row.name == "Office laptop");
    assert!(pair.laptop.list()[0].open);
}

#[test]
fn nobody_else_reaches_the_app() {
    let (pair, _) = Pair::joined();
    let (_dir, stranger) = computer();
    let right = Pin::Full(pair.host_identity.fingerprint);

    // An unknown certificate, with the right key for it.
    assert_eq!(runtime().block_on(tunnel::check(&pair.target(right), &stranger)), Err(Miss::Refused));
    // The wrong computer at the address: the laptop finds out before it sends anything.
    for pin in [Pin::Full(stranger.fingerprint), Pin::Short(invite::short(&stranger.fingerprint))] {
        assert_eq!(runtime().block_on(tunnel::check(&pair.target(pin), &pair.laptop_identity)), Err(Miss::Another));
    }

    runtime().block_on(async {
        // An allowed computer that speaks something else, and one that does not say what it speaks.
        for protocol in [&b"http/1.1"[..], b""] {
            let mut config = tls::client(&pair.laptop_identity, right, protocol).unwrap();
            config.alpn_protocols.retain(|p| !p.is_empty());
            assert!(ask(&pair, config).await.is_none(), "{protocol:?}");
        }
        // No certificate at all.
        let mut config = tls::client(&pair.laptop_identity, right, tls::TUNNEL).unwrap();
        config.client_auth_cert_resolver = without_certificate();
        assert!(ask(&pair, config).await.is_none());
        // An unknown certificate cannot use the way in for invite codes to reach the app either.
        assert!(ask(&pair, tls::client(&stranger, right, tls::PAIR).unwrap()).await.is_none_or(|said| said.contains("false")));
    });
    // Not encrypted.
    let mut plain = TcpStream::connect((HERE, pair.port)).unwrap();
    plain.write_all(b"GET / HTTP/1.1\r\n\r\n").unwrap();
    let mut said = Vec::new();
    let _ = plain.read_to_end(&mut said);
    assert!(!said.starts_with(b"HTTP"));

    std::thread::sleep(Duration::from_millis(300));
    assert_eq!(pair.reached(), 0);
}

fn without_certificate() -> Arc<dyn rustls::client::ResolvesClientCert> {
    #[allow(deprecated)]
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    ClientConfig::builder_with_provider(provider)
        .with_protocol_versions(&[&rustls::version::TLS13])
        .unwrap()
        .with_root_certificates(RootCertStore::empty())
        .with_no_client_auth()
        .client_auth_cert_resolver
}

/// What comes back for a request, if anything does.
async fn ask(pair: &Pair, config: ClientConfig) -> Option<String> {
    let stream = tokio::net::TcpStream::connect((HERE, pair.port)).await.ok()?;
    let mut stream = tokio_rustls::TlsConnector::from(Arc::new(config)).connect(tls::no_name(), stream).await.ok()?;
    stream.write_all(b"GET /hello HTTP/1.1\r\n\r\n").await.ok()?;
    let mut said = Vec::new();
    let _ = stream.read_to_end(&mut said).await;
    (!said.is_empty()).then(|| String::from_utf8_lossy(&said).into_owned())
}

#[test]
fn an_invite_works_once_and_not_for_ever() {
    let pair = Pair::new();
    let (other_dir, other) = computer();
    let second = Connect::new(other_dir.path());
    let refused = |code: &str| {
        let error = second.add(code, "", &other).unwrap_err();
        assert!(error.contains("does not accept this code"), "{error}");
    };

    let code = pair.code();
    pair.laptop.add(&code, "Office\u{7} laptop\u{202E}", &pair.laptop_identity).unwrap();
    assert_eq!(pair.host.status().computers[0].name, "Office laptop");
    refused(&code);

    let expired = pair.code();
    pair.host.end_invite_time();
    refused(&expired);
    let cancelled = pair.code();
    pair.host.cancel_invite();
    refused(&cancelled);
    let replaced = pair.code();
    let current = pair.code();
    refused(&replaced);

    // The same computer again: still one entry on both sides, with the new name.
    pair.laptop.add(&current, "Laptop", &pair.laptop_identity).unwrap();
    let computers = pair.host.status().computers;
    assert_eq!((computers.len(), computers[0].name.as_str()), (1, "Laptop"));
    assert_eq!(pair.laptop.list().len(), 1);
    assert_eq!(pair.reached(), 0);

    let error = pair.laptop.add(&pair.code(), "", &pair.host_identity).unwrap_err();
    assert!(error.contains("from this computer"), "{error}");
}

#[test]
fn ten_wrong_tries_end_the_invite() {
    for (wrong, still_good) in [(9, true), (10, false)] {
        let pair = Pair::new();
        let secret = invite::read(&pair.code()).unwrap().secret;
        let who = pair.laptop_identity.fingerprint;
        for i in 0..wrong {
            assert!(!pair.host.pair(pair.turn, &format!("{i:032x}"), "x", &who));
        }
        assert_eq!(pair.host.status().invite.is_some(), still_good);
        assert_eq!(pair.host.pair(pair.turn, &super::identity::hex(&secret), "x", &who), still_good);
        assert_eq!(pair.host.status().computers.len(), usize::from(still_good));
    }
}

#[test]
fn removing_a_computer_cuts_what_it_has_open() {
    let (pair, id) = Pair::joined();
    let port = pair.open(&id);
    let mut stream = held(port);
    let before = pair.reached();
    pair.host.remove(&pair.host.status().computers[0].id).unwrap();
    assert!(is_cut(&mut stream));
    assert!(pair.host.status().computers.is_empty());

    let mut next = TcpStream::connect((HERE, port)).unwrap();
    next.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    let _ = next.write_all(b"GET /hello HTTP/1.1\r\n\r\n");
    assert!(is_cut(&mut next));
    assert_eq!(pair.reached(), before);
    pair.laptop.close(&id);
    assert!(pair.laptop.open(&id, pair.laptop_identity.clone()).unwrap_err().contains("ended the connection"));
    // Also after a restart of the app.
    assert!(Host::new(pair.host_dir.path()).status().computers.is_empty());
}

#[test]
fn switching_off_cuts_everything_and_the_port_stays_the_same() {
    let (pair, id) = Pair::joined();
    let mut stream = held(pair.open(&id));
    pair.host.set_on(false).unwrap();
    assert!(is_cut(&mut stream));
    assert_eq!((pair.host.status().state, pair.host.status().port), ("off", None));
    soon("the port is closed", || TcpStream::connect((HERE, pair.port)).is_err());
    pair.laptop.close(&id);
    assert!(pair.laptop.open(&id, pair.laptop_identity.clone()).unwrap_err().contains("cannot be reached"));

    // What belongs to the earlier start can change nothing any more.
    pair.host.open(pair.turn, &pair.host_identity, pair.backend).unwrap();
    pair.host.fail(pair.turn, "late");
    assert_eq!(pair.host.status().state, "off");

    pair.host.set_on(true).unwrap();
    let turn = pair.host.begin();
    pair.host.fail(turn, "It broke.");
    let status = pair.host.status();
    assert_eq!((status.state, status.problem.as_deref(), pair.host.progress()), ("problem", Some("It broke."), Progress::Failed));
    let turn = pair.host.begin();
    assert_eq!((pair.host.status().state, pair.host.progress()), ("problem", Progress::Coming), "shown until it is up again");
    pair.host.open(turn, &pair.host_identity, pair.backend).unwrap();
    let status = pair.host.status();
    assert_eq!((status.state, status.problem, status.port), ("on", None, Some(pair.port)));
    pair.open(&id);
}

#[test]
fn closing_the_window_ends_its_tunnel_and_the_next_one_has_the_same_address() {
    let (pair, id) = Pair::joined();
    let port = pair.open(&id);
    assert_eq!(pair.open(&id), port, "a second click");
    let mut stream = held(port);
    pair.laptop.close(&id);
    assert!(is_cut(&mut stream));
    assert!(!pair.laptop.list()[0].open);
    soon("the tunnel is closed", || TcpStream::connect((HERE, port)).is_err());

    // The app was closed and opened again; the address of the other computer has changed meanwhile.
    let laptop = Connect::new(pair.laptop_dir.path());
    assert_eq!(laptop.open(&id, pair.laptop_identity.clone()).unwrap().0, port);
    laptop.close(&id);
    laptop.set_address(&id, &format!("LocalHost:{}", pair.port)).unwrap();
    assert_eq!(laptop.list()[0].addresses, ["localhost", "127.0.0.1"]);
    laptop.open(&id, pair.laptop_identity.clone()).unwrap();
    laptop.forget(&id).unwrap();
    assert!(laptop.list().is_empty() && laptop.set_address(&id, "10.0.0.1").is_err());
}

#[test]
fn unfinished_handshakes_are_few_and_short() {
    let (pair, id) = Pair::joined();
    let started = Instant::now();
    let mut silent: Vec<_> = (0..8).map(|_| TcpStream::connect((HERE, pair.port)).unwrap()).collect();
    for stream in &silent {
        stream.set_read_timeout(Some(Duration::from_secs(12))).unwrap();
    }
    std::thread::sleep(Duration::from_millis(300));
    let mut ninth = TcpStream::connect((HERE, pair.port)).unwrap();
    ninth.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
    assert!(is_cut(&mut ninth), "turned away at once");
    assert!(silent.iter_mut().all(is_cut));
    assert!(started.elapsed() >= Duration::from_secs(7), "each had its time");
    pair.open(&id);
}

#[test]
fn codes_being_handed_in_are_few_per_computer_too() {
    let (pair, id) = Pair::joined();
    let (_dir, stranger) = computer();
    let target = pair.target(Pin::Full(pair.host_identity.fingerprint));
    let dial = || runtime().block_on(tunnel::dial(&target, &stranger, tls::PAIR));
    // Each says nothing after the handshake.
    let waiting: Vec<_> = (0..8).map(|_| dial().unwrap()).collect();
    std::thread::sleep(Duration::from_millis(300));
    assert_eq!(dial().err(), Some(Miss::Refused));
    drop(waiting);
    soon("the places are free again", || dial().is_ok());
    pair.open(&id);
}

/// For trying the whole way by hand, with a share process that is already running. Stays until the file is deleted.
#[test]
#[ignore = "needs a running share process"]
fn a_tunnel_to_a_running_share_process() {
    let backend: u16 = std::env::var("CORTEX_SHARE_BACKEND").expect("set CORTEX_SHARE_BACKEND").parse().unwrap();
    let file = std::path::PathBuf::from(std::env::var_os("CORTEX_SHARE_PORT_FILE").expect("set CORTEX_SHARE_PORT_FILE"));
    let (host_dir, host_identity) = computer();
    let (laptop_dir, laptop_identity) = computer();
    let host = Host::new(host_dir.path());
    host.set_on(true).unwrap();
    host.open(host.begin(), &host_identity, backend).unwrap();
    host.invite_at(vec![HERE]).unwrap();
    let laptop = Connect::new(laptop_dir.path());
    laptop.add(&host.status().invite.unwrap().code, "Test laptop", &laptop_identity).unwrap();
    let id = laptop.list()[0].id.clone();
    let (port, _) = laptop.open(&id, laptop_identity).unwrap();
    // Renamed into place, so whoever waits for the file never reads half a number.
    let partial = file.with_extension("new");
    fs::write(&partial, port.to_string()).unwrap();
    fs::rename(&partial, &file).unwrap();
    println!("The other computer's app is at http://127.0.0.1:{port}/ until {} is deleted.", file.display());

    let until = Instant::now() + Duration::from_secs(15 * 60);
    while file.exists() && Instant::now() < until {
        std::thread::sleep(Duration::from_millis(200));
    }
    laptop.close(&id);
    host.close();
    let _ = fs::remove_file(&file);
}

#[cfg(unix)]
#[test]
fn what_is_kept_is_for_the_owner_only_and_the_code_is_nowhere_in_it() {
    use super::store;
    use std::os::unix::fs::PermissionsExt;
    let (pair, id) = Pair::joined();
    pair.open(&id);
    let code = pair.code();
    let secret = super::identity::hex(&invite::read(&code).unwrap().secret);
    for (dir, name) in [(&pair.host_dir, "share.json"), (&pair.laptop_dir, "computers.json")] {
        let folder = dir.path().join("network");
        assert_eq!(fs::metadata(&folder).unwrap().permissions().mode() & 0o777, 0o700);
        for file in [name, "identity.key"] {
            assert_eq!(fs::metadata(folder.join(file)).unwrap().permissions().mode() & 0o777, 0o600, "{file}");
        }
        let text = fs::read_to_string(folder.join(name)).unwrap();
        assert!(!text.contains(&secret) && !text.contains("CORTEX"));
    }
    assert!(!format!("{:?}", pair.host.status()).contains(&code));
    let known: store::ComputersFile = store::load(&store::computers_file(pair.laptop_dir.path()));
    assert_eq!(known.computers[0].fingerprint, super::identity::hex(&pair.host_identity.fingerprint), "the full one");

    fs::write(store::share_file(pair.host_dir.path()), "{ half").unwrap();
    let damaged = Host::new(pair.host_dir.path()).status();
    assert!(!damaged.on && damaged.computers.is_empty());
}

fn invitation(addresses: usize) -> Invitation {
    let addresses = (0..addresses as u8).map(|i| Ipv4Addr::new(192, 168, 1, 20 + i)).collect();
    Invitation { port: 51820, print: [0xA7; 16], secret: *b"\0\x01made-up-secret", addresses }
}

#[test]
fn an_invite_code_survives_being_typed() {
    for count in 1..=3 {
        let code = invite::write(&invitation(count));
        assert!(code.starts_with("CORTEX-0") && code.split('-').skip(1).all(|group| group.len() <= 5), "{code}");
        let sloppy = code.to_lowercase().replace('0', "o").replace('1', "l").replace('-', " – ").replacen('l', "I", 1);
        for typed in [code.clone(), format!("\n {}\r\n", sloppy), code.replace('-', "\n"), code.replacen("CORTEX-", "", 1)] {
            let read = invite::read(&typed).unwrap();
            let wanted = invitation(count);
            assert_eq!((read.port, read.print, read.secret, read.addresses), (wanted.port, wanted.print, wanted.secret, wanted.addresses));
        }
    }
    assert_eq!(invite::read(&invite::write(&invitation(5))).unwrap().addresses.len(), 3);
}

#[test]
fn a_wrong_invite_code_is_noticed() {
    let code = invite::write(&invitation(2));
    let mut missed = 0;
    for at in "CORTEX-".len()..code.len() {
        if code.as_bytes()[at] == b'-' {
            continue;
        }
        let other = if code.as_bytes()[at] == b'7' { "8" } else { "7" };
        let mut slip = code.clone();
        slip.replace_range(at..=at, other);
        missed += usize::from(invite::read(&slip).is_ok());
    }
    assert_eq!(missed, 0, "one wrong letter");
    for bad in ["", "CORTEX-", "CORTEX", "U", "hello", "서울", &code[..code.len() - 1], &format!("{code}0"), &"0".repeat(5000)] {
        assert!(invite::read(bad).is_err(), "{bad}");
    }
    assert!(invite::read(&invite::write(&invitation(0))).is_err());
}

#[test]
fn only_local_networks_count() {
    let private = [
        "10.1.2.3", "172.16.0.1", "172.31.255.1", "192.168.0.9", "169.254.3.4", "127.0.0.1", "::1", "fd12::1", "fc00::1", "fe80::1",
        "febf::1", "::ffff:192.168.1.1",
    ];
    let public = [
        "8.8.8.8", "172.32.0.1", "172.15.0.1", "192.169.0.1", "100.64.0.1", "0.0.0.0", "2001:db8::1", "::", "fec0::1", "::ffff:8.8.8.8",
    ];
    for address in private {
        assert!(addresses::is_private(address.parse().unwrap()), "{address}");
    }
    for address in public {
        assert!(!addresses::is_private(address.parse().unwrap()), "{address}");
    }
    assert!(addresses::own().iter().all(|a| addresses::is_private((*a).into()) && !a.is_loopback()));
}

#[test]
fn addresses_are_read_as_people_type_them() {
    let (pair, id) = Pair::joined();
    let first = |typed: &str| {
        pair.laptop.set_address(&id, typed).map(|_| {
            let row = pair.laptop.list().remove(0);
            format!("{}:{}", row.addresses[0], row.port)
        })
    };
    let port = pair.port;
    assert_eq!(first(" 192.168.1.20 ").unwrap(), format!("192.168.1.20:{port}"));
    assert_eq!(first("front-desk.local:5000").unwrap(), "front-desk.local:5000");
    assert_eq!(pair.laptop.list()[0].addresses, ["front-desk.local", "192.168.1.20", "127.0.0.1"]);
    for bad in ["", "300.1.1.1", "1.2.3", "a b", "http://x", "x:0", "x:99999", "x:", ":80", "-x", "a..b", "x/y", "x@y"] {
        assert!(first(bad).is_err(), "{bad}");
    }
    assert_eq!(clean_name(&format!("  a\n{}", "é".repeat(100))).chars().count(), 60);
    let _: SocketAddr = (HERE, port).into();
}
