//! The local server's last port, kept in the data folder so its address normally stays the same after a restart.

use std::fs;
use std::io::ErrorKind;
use std::net::{Ipv4Addr, SocketAddr, TcpListener, TcpStream};
use std::path::Path;
use std::time::Duration;

const FILENAME: &str = "last-port";

/// The port of the last start, or 0 (any free port) when there is none.
pub fn load(data_dir: &Path) -> u16 {
    fs::read_to_string(data_dir.join(FILENAME))
        .ok()
        .and_then(|text| text.trim().parse().ok())
        .filter(|port| *port >= 1024)
        .unwrap_or(0)
}

pub fn save(data_dir: &Path, port: u16) -> std::io::Result<()> {
    if load(data_dir) == port {
        return Ok(());
    }
    // Written beside and renamed, so a crash cannot leave half a number.
    let partial = data_dir.join(format!("{FILENAME}.new"));
    fs::write(&partial, port.to_string())?;
    fs::rename(partial, data_dir.join(FILENAME))
}

/// True when nothing on this computer uses the port. Asks as well as binds: a program listening on every address does
/// not stop a bind to 127.0.0.1.
pub fn is_free(port: u16) -> bool {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let quiet = match TcpStream::connect_timeout(&address, Duration::from_millis(500)) {
        Ok(_) => false,
        Err(e) => e.kind() != ErrorKind::TimedOut,
    };
    quiet && TcpListener::bind(address).is_ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn remembers_the_last_port_and_ignores_a_damaged_file() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(load(dir.path()), 0);
        save(dir.path(), 41234).unwrap();
        assert_eq!(load(dir.path()), 41234);
        save(dir.path(), 41235).unwrap();
        assert_eq!(load(dir.path()), 41235);
        for bad in ["", "abc", "80", "70000", "-1"] {
            fs::write(dir.path().join(FILENAME), bad).unwrap();
            assert_eq!(load(dir.path()), 0, "{bad}");
        }
    }

    #[test]
    fn sees_a_taken_port() {
        let local = TcpListener::bind("127.0.0.1:0").unwrap();
        let everywhere = TcpListener::bind("0.0.0.0:0").unwrap();
        for held in [&local, &everywhere] {
            assert!(!is_free(held.local_addr().unwrap().port()));
        }
        let port = local.local_addr().unwrap().port();
        drop(local);
        assert!(is_free(port));
    }
}
