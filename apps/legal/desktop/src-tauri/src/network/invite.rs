//! The invite code: where this computer is, which certificate it has, and a secret that works once. Written in letters
//! and digits that are hard to confuse, for reading out or typing over.

use super::identity::{sha256, Fingerprint};
use std::net::Ipv4Addr;

const PREFIX: &str = "CORTEX";
const LETTERS: &[u8; 32] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const VERSION: u8 = 1;
pub const MOST_ADDRESSES: usize = 3;

pub type Secret = [u8; 16];
/// The first half of the certificate's SHA-256.
pub type ShortPrint = [u8; 16];

pub struct Invitation {
    pub port: u16,
    pub print: ShortPrint,
    pub secret: Secret,
    pub addresses: Vec<Ipv4Addr>,
}

pub fn short(fingerprint: &Fingerprint) -> ShortPrint {
    fingerprint[..16].try_into().expect("16 of 32 bytes")
}

pub fn write(invitation: &Invitation) -> String {
    let addresses = &invitation.addresses[..invitation.addresses.len().min(MOST_ADDRESSES)];
    let mut bytes = vec![VERSION];
    bytes.extend(invitation.port.to_be_bytes());
    bytes.extend(invitation.print);
    bytes.extend(invitation.secret);
    bytes.push(addresses.len() as u8);
    for address in addresses {
        bytes.extend(address.octets());
    }
    let check = sha256(&bytes);
    bytes.extend(&check[..2]);

    let mut code = String::from(PREFIX);
    for (i, letter) in to_letters(&bytes).into_iter().enumerate() {
        if i % 5 == 0 {
            code.push('-');
        }
        code.push(letter);
    }
    code
}

/// Err is a sentence for the user.
pub fn read(typed: &str) -> Result<Invitation, String> {
    let wrong = || "This invite code is not complete or has a typing mistake. Copy it again from the other computer.".to_string();
    let mut letters = String::new();
    for c in typed.chars() {
        match c {
            c if c.is_whitespace() => {}
            '-' | '_' | '\u{2010}'..='\u{2015}' | '\u{2212}' | '\u{00AD}' | '\u{200B}' | '\u{FEFF}' => {}
            c => letters.push(match c.to_ascii_uppercase() {
                'O' => '0',
                'I' | 'L' => '1',
                c => c,
            }),
        }
    }
    // The prefix as it looks after O became 0. A code itself starts with "0", so the two cannot be mixed up.
    let body = letters.strip_prefix("C0RTEX").unwrap_or(&letters);
    if body.len() > 200 {
        return Err(wrong());
    }
    let bytes = from_letters(body).ok_or_else(wrong)?;
    let (data, check) = bytes.split_at_checked(bytes.len().wrapping_sub(2)).ok_or_else(wrong)?;
    if data.is_empty() || check != &sha256(data)[..2] {
        return Err(wrong());
    }
    if data[0] != VERSION {
        return Err("This invite code was made by another version of Cortex Case. Update both computers and make a new one.".into());
    }
    if data.len() < 36 {
        return Err(wrong());
    }
    let count = data[35] as usize;
    if count == 0 || count > MOST_ADDRESSES || data.len() != 36 + 4 * count {
        return Err(wrong());
    }
    let port = u16::from_be_bytes([data[1], data[2]]);
    if port == 0 {
        return Err(wrong());
    }
    Ok(Invitation {
        port,
        print: data[3..19].try_into().expect("16 bytes"),
        secret: data[19..35].try_into().expect("16 bytes"),
        addresses: data[36..].as_chunks::<4>().0.iter().map(|a| Ipv4Addr::from(*a)).collect(),
    })
}

fn to_letters(bytes: &[u8]) -> Vec<char> {
    let mut out = Vec::new();
    let (mut held, mut bits) = (0u32, 0);
    for byte in bytes {
        held = (held << 8) | u32::from(*byte);
        bits += 8;
        while bits >= 5 {
            bits -= 5;
            out.push(LETTERS[(held >> bits) as usize & 31] as char);
        }
        held &= (1 << bits) - 1;
    }
    if bits > 0 {
        out.push(LETTERS[(held << (5 - bits)) as usize & 31] as char);
    }
    out
}

fn from_letters(text: &str) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    let (mut held, mut bits) = (0u32, 0);
    for c in text.bytes() {
        let value = LETTERS.iter().position(|l| *l == c)? as u32;
        held = (held << 5) | value;
        bits += 5;
        if bits >= 8 {
            bits -= 8;
            out.push((held >> bits) as u8);
        }
        held &= (1 << bits) - 1;
    }
    // What is left over is filling: less than one letter, and zero.
    (bits < 5 && held == 0).then_some(out)
}
