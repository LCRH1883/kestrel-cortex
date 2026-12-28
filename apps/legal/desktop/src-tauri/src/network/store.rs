//! What is remembered in `DATA_DIR/network/`: the switch, the port and the allowed computers (`share.json`), and the
//! computers this one connects to (`computers.json`).

use crate::config::ensure_private_dir;
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct ShareFile {
    pub on: bool,
    /// 0: not chosen yet.
    pub port: u16,
    pub computers: Vec<Allowed>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Allowed {
    pub id: String,
    pub name: String,
    pub fingerprint: String,
    pub added_at: String,
    pub last_seen: Option<String>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct ComputersFile {
    pub computers: Vec<Known>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Known {
    pub id: String,
    pub name: String,
    pub addresses: Vec<String>,
    pub port: u16,
    pub fingerprint: String,
    /// The port on this computer that its window uses, kept so the window has the same address next time.
    #[serde(default)]
    pub local_port: u16,
}

pub fn folder(data_dir: &Path) -> PathBuf {
    data_dir.join("network")
}

pub fn share_file(data_dir: &Path) -> PathBuf {
    folder(data_dir).join("share.json")
}

pub fn computers_file(data_dir: &Path) -> PathBuf {
    folder(data_dir).join("computers.json")
}

/// A missing or damaged file reads as "off, nobody allowed".
pub fn load<T: DeserializeOwned + Default>(path: &Path) -> T {
    fs::read(path).ok().and_then(|raw| serde_json::from_slice(&raw).ok()).unwrap_or_default()
}

/// Written beside and renamed, so a crash cannot leave half a list.
pub fn save<T: Serialize>(path: &Path, value: &T) -> Result<(), String> {
    let failed = |e: &dyn std::fmt::Display| format!("Could not save the sharing settings: {e}");
    let folder = path.parent().ok_or("Could not save the sharing settings.")?;
    ensure_private_dir(folder)?;
    let body = serde_json::to_vec_pretty(value).map_err(|e| failed(&e))?;
    let partial = path.with_extension("json.new");
    let _ = fs::remove_file(&partial);
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(&partial).map_err(|e| failed(&e))?;
    file.write_all(&body).and_then(|_| file.sync_all()).map_err(|e| failed(&e))?;
    drop(file);
    fs::rename(&partial, path).map_err(|e| failed(&e))
}

/// Only the owner may read it.
pub fn keep_private(path: &Path) {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
    }
    #[cfg(not(unix))]
    let _ = path; // The user's own folder, which other people on the computer cannot open.
}
