//! AI provider keys in the Linux keyring (the Secret Service that GNOME Keyring, KWallet and KeePassXC offer).
//!
//! Unlike the Mac's keychain, the keyring does not tie a key to one program: other programs of the signed-in user can
//! read it while the keyring is open. This program still answers only the running app.

use super::{KeyError, Store};
use secret_service::blocking::{Item, SecretService};
use secret_service::{EncryptionType, Error};
use std::collections::HashMap;
use std::path::PathBuf;

pub struct Keyring {
    service: String,
    connection: SecretService<'static>,
}

fn trouble(error: Error) -> KeyError {
    match error {
        Error::Locked | Error::Prompt => KeyError::Locked,
        // No keyring program is running, or it has no keyring to save in.
        Error::Unavailable | Error::NoResult | Error::Zbus(_) => KeyError::Unavailable,
        _ => KeyError::Failed,
    }
}

impl Keyring {
    pub fn open(service: String) -> Result<Self, KeyError> {
        let connection = SecretService::connect(EncryptionType::Dh).map_err(trouble)?;
        Ok(Self { service, connection })
    }

    /// Saved items: all of this app's, or those of one name. Works while the keyring is locked.
    fn items(&self, name: Option<&str>) -> Result<Vec<Item<'_>>, KeyError> {
        let mut wanted = HashMap::from([("service", self.service.as_str())]);
        if let Some(name) = name {
            wanted.insert("account", name);
        }
        let found = self.connection.search_items(wanted).map_err(trouble)?;
        Ok(found.unlocked.into_iter().chain(found.locked).collect())
    }
}

impl Store for Keyring {
    fn list(&self) -> Result<Vec<String>, KeyError> {
        let mut names = Vec::new();
        for item in self.items(None)? {
            names.extend(item.get_attributes().map_err(trouble)?.remove("account"));
        }
        Ok(names)
    }

    fn get(&self, name: &str) -> Result<Option<String>, KeyError> {
        let Some(item) = self.items(Some(name))?.into_iter().next() else { return Ok(None) };
        // Unlocking would open a window, which a background job must never wait for.
        if item.is_locked().map_err(trouble)? {
            return Err(KeyError::Locked);
        }
        let key = item.get_secret().map_err(trouble)?;
        String::from_utf8(key).map(Some).map_err(|_| KeyError::Failed)
    }

    fn set(&self, name: &str, key: &str) -> Result<(), KeyError> {
        let keyring = self.connection.get_default_collection().map_err(trouble)?;
        if keyring.is_locked().map_err(trouble)? {
            return Err(KeyError::Locked);
        }
        let attributes = HashMap::from([("service", self.service.as_str()), ("account", name)]);
        let label = format!("{}: {name}", self.service);
        keyring.create_item(&label, attributes, key.as_bytes(), true, "text/plain").map(|_| ()).map_err(trouble)
    }

    fn remove(&self, name: &str) -> Result<(), KeyError> {
        for item in self.items(Some(name))? {
            if item.is_locked().map_err(trouble)? {
                return Err(KeyError::Locked);
            }
            item.delete().map_err(trouble)?;
        }
        Ok(())
    }
}

pub fn parent_of(pid: u32) -> Option<u32> {
    let status = std::fs::read_to_string(format!("/proc/{pid}/status")).ok()?;
    let parent = status.lines().find_map(|line| line.strip_prefix("PPid:"))?.trim().parse().ok()?;
    (parent > 1).then_some(parent)
}

pub fn program_of(pid: u32) -> Option<PathBuf> {
    std::fs::read_link(format!("/proc/{pid}/exe")).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Needs a session with an open keyring; scripts/check-linux-desktop.sh covers it in the packaged app too.
    #[test]
    #[ignore]
    fn saves_replaces_and_removes_in_the_keyring() {
        let store = Keyring::open(format!("Cortex Case test {}", std::process::id())).unwrap();
        let name = "provider:OPENAI_API_KEY";
        assert_eq!(store.list(), Ok(vec![]));
        assert_eq!(store.get(name), Ok(None));
        store.set(name, "synthetic-one").unwrap();
        store.set(name, "synthetic-two").unwrap();
        store.set("agent:codex", "synthetic-agent").unwrap();
        assert_eq!(store.get(name), Ok(Some("synthetic-two".into())));
        let mut names = store.list().unwrap();
        names.sort();
        assert_eq!(names, ["agent:codex", name]);
        store.remove(name).unwrap();
        store.remove(name).unwrap();
        assert_eq!(store.get(name), Ok(None));
        store.remove("agent:codex").unwrap();
        assert_eq!(store.list(), Ok(vec![]));
    }
}
