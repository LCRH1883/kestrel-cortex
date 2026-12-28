//! This computer's certificate and key. `manage.py network_identity` makes them once; other computers know this one by
//! the certificate's SHA-256.

use super::{store, tls};
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer};
use std::fs;
use std::path::Path;

pub type Fingerprint = [u8; 32];

pub struct Identity {
    pub(super) certificate: CertificateDer<'static>,
    pub(super) key: PrivateKeyDer<'static>,
    pub(super) fingerprint: Fingerprint,
}

impl Identity {
    /// None when it was not made yet or does not work as a pair.
    pub fn load(data_dir: &Path) -> Option<Self> {
        let folder = store::folder(data_dir);
        let key_file = folder.join("identity.key");
        let certificate = CertificateDer::from_pem_slice(&fs::read(folder.join("identity.crt")).ok()?).ok()?;
        let key = PrivateKeyDer::from_pem_slice(&fs::read(&key_file).ok()?).ok()?;
        store::keep_private(&key_file);
        let identity = Self { fingerprint: fingerprint(&certificate), certificate, key };
        tls::server(&identity).ok()?; // refuses a key that belongs to another certificate
        Some(identity)
    }
}

pub fn fingerprint(certificate: &CertificateDer<'_>) -> Fingerprint {
    sha256(certificate.as_ref())
}

pub fn sha256(data: &[u8]) -> [u8; 32] {
    let digest = ring::digest::digest(&ring::digest::SHA256, data);
    digest.as_ref().try_into().expect("SHA-256 has 32 bytes")
}

pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
