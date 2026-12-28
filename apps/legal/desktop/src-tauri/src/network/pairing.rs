//! Handing in an invite code: one line each way, after which the connection ends.

use super::host::Host;
use super::identity::{hex, Fingerprint};
use super::invite::Secret;
use super::{clean_name, computer_name};
use serde::{Deserialize, Serialize};
use std::time::Duration;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::time::timeout;

const LONGEST_LINE: u64 = 1024;
const TALK: Duration = Duration::from_secs(10);

/// Not `Debug`: the secret must not end up in a log.
#[derive(Serialize, Deserialize)]
struct Offer {
    /// 32 hex digits.
    secret: String,
    name: String,
}

#[derive(Serialize, Deserialize)]
struct Answer {
    ok: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    name: Option<String>,
}

pub async fn answer(mut stream: impl AsyncRead + AsyncWrite + Unpin, host: &Host, turn: u64, who: &Fingerprint) {
    let _ = timeout(TALK, async {
        let offer: Offer = read_line(&mut stream).await?;
        let ok = host.pair(turn, &offer.secret, &offer.name, who);
        write_line(&mut stream, &Answer { ok, name: ok.then(computer_name) }).await
    })
    .await;
}

/// The other computer's name, or None when it does not accept the code.
pub async fn hand_in(mut stream: impl AsyncRead + AsyncWrite + Unpin, secret: &Secret, name: &str) -> std::io::Result<Option<String>> {
    timeout(TALK, async {
        write_line(&mut stream, &Offer { secret: hex(secret), name: name.into() }).await?;
        let answer: Answer = read_line(&mut stream).await?;
        Ok(answer.ok.then(|| clean_name(&answer.name.unwrap_or_default())))
    })
    .await?
}

async fn read_line<T: for<'a> Deserialize<'a>>(stream: &mut (impl AsyncRead + Unpin)) -> std::io::Result<T> {
    let mut line = Vec::new();
    let mut limited = stream.take(LONGEST_LINE);
    loop {
        match limited.read_u8().await? {
            b'\n' => break,
            byte => line.push(byte),
        }
    }
    Ok(serde_json::from_slice(&line)?)
}

async fn write_line(stream: &mut (impl AsyncWrite + Unpin), value: &impl Serialize) -> std::io::Result<()> {
    let mut line = serde_json::to_vec(value)?;
    line.push(b'\n');
    stream.write_all(&line).await?;
    stream.shutdown().await
}
