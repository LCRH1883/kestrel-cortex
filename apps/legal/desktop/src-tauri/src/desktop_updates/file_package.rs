//! Signed update files for Windows and Linux: the installer or package, then the same Tauri signature the Mac file
//! carries. Mac files keep their own reader in `offline_package.rs`.
use super::{installed::Kind, local::offline_package, signed_name};
use std::path::Path;
use tauri::Url;
use tauri_plugin_updater::{Error, Update, UpdaterBuilder};

fn choose_this(kind: Kind) -> String {
    format!("Choose the signed .{} update file.", kind.extension())
}

/// The first bytes of the kind of file the signed name promises.
fn looks_like(kind: Kind, bytes: &[u8]) -> bool {
    match kind {
        Kind::Windows => bytes.starts_with(b"MZ"),
        Kind::AppImage => bytes.starts_with(b"\x7fELF") && bytes.get(8..11) == Some(b"AI\x02"),
        Kind::Deb => bytes.starts_with(b"!<arch>\ndebian-binary"),
        Kind::Mac => false,
    }
}

/// The checks that apply however the update arrived. Call only after the signature was verified.
pub(super) fn suits(
    kind: Kind,
    signature: &str,
    bytes: &[u8],
    current: &str,
    same_version: bool,
) -> Result<(), String> {
    let signed = signed_name::read(signature).ok_or_else(|| choose_this(kind))?;
    signed_name::check(&signed, kind, std::env::consts::ARCH, current, same_version)?;
    if !looks_like(kind, bytes) {
        return Err("The program inside this update is damaged. Nothing was changed.".into());
    }
    Ok(())
}

pub(super) fn verify(
    builder: UpdaterBuilder,
    path: &Path,
    kind: Kind,
    current: &str,
    same_version: bool,
    update_error: impl Fn(Error) -> String,
) -> Result<(Update, Vec<u8>), String> {
    let extension = path.extension().and_then(|ext| ext.to_str()).unwrap_or_default();
    if extension != kind.extension() {
        let other = match extension {
            "cortexmac" => "This update is for a Mac. ",
            "cortexwin" => "This update is for Windows. ",
            "cortexlinux" => "This update is for Linux. ",
            "cortex" => "This update is for the server. ",
            _ => "",
        };
        return Err(format!("{other}{}", choose_this(kind)));
    }
    let mut bytes = offline_package::read(path, offline_package::MAX_BYTES)?;
    let signature = offline_package::split_signature(&mut bytes)
        .ok()
        .and_then(|sig| String::from_utf8(sig).ok())
        .map(|sig| sig.trim().to_owned())
        .ok_or_else(|| choose_this(kind))?;
    let announced = signed_name::read(&signature).ok_or_else(|| choose_this(kind))?.version;
    // The updater wants an address even for a file. Never call check() or download() on it.
    let placeholder = Url::parse("https://offline.invalid/package").unwrap();
    let update = builder
        .endpoints(vec![placeholder.clone()])
        .map_err(&update_error)?
        // Versions are compared below, once the signature proved them.
        .version_comparator(|_, _| true)
        .build()
        .map_err(&update_error)?
        .restore_update(serde_json::json!({
            "version": announced, "url": placeholder.as_str(), "signature": signature
        }))
        .ok()
        .flatten()
        .ok_or_else(|| choose_this(kind))?;
    update.verify(&bytes).map_err(&update_error)?;
    suits(kind, &update.signature, &bytes, current, same_version)?;
    Ok((update, bytes))
}
