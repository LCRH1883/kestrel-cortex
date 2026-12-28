//! Certificates for tests, made anew each time as `manage.py network_identity` makes the real ones, so that no key is
//! kept with the code.

use crate::open_file::encode_base64;
use ring::rand::SystemRandom;
use ring::signature::{EcdsaKeyPair, KeyPair, ECDSA_P256_SHA256_ASN1_SIGNING};
use std::fs;
use std::path::Path;

/// One DER element: its kind, its length and what is in it.
fn der(kind: u8, parts: &[&[u8]]) -> Vec<u8> {
    let inside = parts.concat();
    let mut out = vec![kind];
    match inside.len() {
        short @ 0..=127 => out.push(short as u8),
        middle @ 128..=255 => out.extend([0x81, middle as u8]),
        long => out.extend([0x82, (long >> 8) as u8, long as u8]),
    }
    out.extend(inside);
    out
}

fn pem(what: &str, data: &[u8]) -> String {
    let text = encode_base64(data);
    let lines: Vec<_> = text.as_bytes().chunks(64).map(|line| std::str::from_utf8(line).unwrap()).collect();
    format!("-----BEGIN {what}-----\n{}\n-----END {what}-----\n", lines.join("\n"))
}

/// `identity.crt` and `identity.key` in `folder`.
pub fn write(folder: &Path) {
    let random = SystemRandom::new();
    let pkcs8 = EcdsaKeyPair::generate_pkcs8(&ECDSA_P256_SHA256_ASN1_SIGNING, &random).unwrap();
    let pair = EcdsaKeyPair::from_pkcs8(&ECDSA_P256_SHA256_ASN1_SIGNING, pkcs8.as_ref(), &random).unwrap();

    let ecdsa_with_sha256 = der(0x30, &[&[0x06, 8, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 4, 3, 2]]);
    let p256 = der(0x30, &[&[0x06, 7, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 2, 1], &[0x06, 8, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 3, 1, 7]]);
    let common_name = der(0x30, &[&[0x06, 3, 0x55, 4, 3], &der(0x0C, &[b"Test only"])]);
    let name = der(0x30, &[&der(0x31, &[&common_name])]);
    let valid = der(0x30, &[&der(0x17, &[b"250101000000Z"]), &der(0x17, &[b"491231235959Z"])]);
    let public_key = der(0x30, &[&p256, &der(0x03, &[&[0], pair.public_key().as_ref()])]);
    let not_an_authority = der(0x30, &[&[0x06, 3, 0x55, 0x1D, 0x13], &[0x01, 1, 0xFF], &der(0x04, &[&der(0x30, &[])])]);
    let body = der(0x30, &[
        &der(0xA0, &[&[0x02, 1, 2]]), // version 3
        &[0x02, 1, 1],
        &ecdsa_with_sha256,
        &name,
        &valid,
        &name,
        &public_key,
        &der(0xA3, &[&der(0x30, &[&not_an_authority])]),
    ]);
    let signature = pair.sign(&random, &body).unwrap();
    let certificate = der(0x30, &[&body, &ecdsa_with_sha256, &der(0x03, &[&[0], signature.as_ref()])]);
    fs::write(folder.join("identity.crt"), pem("CERTIFICATE", &certificate)).unwrap();
    fs::write(folder.join("identity.key"), pem("PRIVATE KEY", pkcs8.as_ref())).unwrap();
}
