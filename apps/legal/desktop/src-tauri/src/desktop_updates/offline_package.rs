//! Shared parser and verifier for the signed offline desktop package.
use std::{fs, io::Read, path::Path};
use tauri::Url;
use tauri_plugin_updater::{Error, Update, UpdaterBuilder};

const INVALID: &str = if cfg!(target_os = "macos") {
    "Select the signed .cortexmac update."
} else {
    "Could not read the update file. Choose it again."
};
const BAD_PACKAGE: &str =
    "Could not verify this package. Check its version, size and matching signature.";
pub(crate) const MAX_BYTES: u64 = 1024 * 1024 * 1024;

pub(crate) fn read(path: &Path, limit: u64) -> Result<Vec<u8>, String> {
    let meta = path.symlink_metadata().map_err(|_| INVALID)?;
    if !meta.is_file() || meta.len() == 0 || meta.len() > limit {
        return Err(BAD_PACKAGE.into());
    }
    let mut buf = Vec::with_capacity(meta.len() as usize);
    fs::File::open(path)
        .map_err(|_| INVALID)?
        .take(limit + 1)
        .read_to_end(&mut buf)
        .map_err(|_| BAD_PACKAGE)?;
    if buf.len() as u64 != meta.len() {
        return Err(BAD_PACKAGE.into());
    }
    Ok(buf)
}

// A single-file update carries the same Tauri signature after the archive.
pub(crate) fn split_signature(bytes: &mut Vec<u8>) -> Result<Vec<u8>, String> {
    let offset = bytes.len().checked_sub(4).ok_or(INVALID)?;
    let len = u32::from_be_bytes(bytes[offset..].try_into().map_err(|_| INVALID)?) as usize;
    if len == 0 || len > 16384 || len >= offset {
        return Err(INVALID.into());
    }
    bytes.truncate(offset);
    Ok(bytes.split_off(offset - len))
}

fn version(path: &Path) -> Result<&str, String> {
    let value = path
        .file_name()
        .and_then(|n| n.to_str())
        .and_then(|name| name.strip_prefix("CORTEX-CASE-"))
        .and_then(|name| {
            name.strip_suffix(".app.tar.gz")
                .or_else(|| name.strip_suffix(".cortexmac"))
        })
        .ok_or(INVALID)?;
    if value.split('.').count() != 3
        || !value
            .split('.')
            .all(|part| part.parse::<u64>().is_ok_and(|n| n.to_string() == part))
    {
        return Err(INVALID.into());
    }
    Ok(value)
}

/// Restore metadata in memory without contacting the network. The updater binds
/// the filename version to the signed trusted comment.
pub fn verify(
    builder: UpdaterBuilder,
    path: &Path,
    preflight: bool,
    update_error: impl Fn(Error) -> String,
) -> Result<(Update, Vec<u8>), String> {
    let version = version(path)?;
    let mut bytes = read(path, MAX_BYTES)?;
    let sig = if path.extension().is_some_and(|ext| ext == "cortexmac") {
        split_signature(&mut bytes)?
    } else {
        read(&path.with_extension("gz.sig"), 16384)?
    };
    let signature = String::from_utf8(sig)
        .map_err(|_| INVALID)?
        .trim()
        .to_owned();
    // The plugin requires a URL in its metadata, even for an offline update.
    // Never call check() or download() with this updater.
    let placeholder = Url::parse("https://offline.invalid/package").unwrap();
    let updater = builder
        .endpoints(vec![placeholder.clone()])
        .map_err(&update_error)?
        .version_comparator(move |current, remote| {
            if preflight {
                remote.version == current
            } else {
                remote.version > current
            }
        })
        .build()
        .map_err(&update_error)?;
    let update = updater
        .restore_update(serde_json::json!({
            "version":version, "url":placeholder.as_str(), "signature":signature
        }))
        .map_err(|_| INVALID)?
        .ok_or(if preflight {
            "The package must match this exact desktop version."
        } else {
            "Choose a newer release. This version is already installed or older."
        })?;
    update.verify(&bytes).map_err(&update_error)?;
    Ok((update, bytes))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn single_file_update_preserves_signed_bytes() {
        let mut data = b"archivesig\0\0\0\x03".to_vec();
        assert_eq!(split_signature(&mut data).unwrap(), b"sig");
        assert_eq!(data, b"archive");
        assert!(split_signature(&mut vec![0; 4]).is_err());
        assert!(split_signature(&mut vec![255; 8]).is_err());
        assert_eq!(
            version(Path::new("CORTEX-CASE-0.9.25.cortexmac")).unwrap(),
            "0.9.25"
        );
    }

    #[test]
    fn truncated_single_file_package_never_yields_the_signed_pair() {
        let archive = b"\x1f\x8b\x08synthetic archive".to_vec();
        let sig = b"untrusted comment: synthetic\nsignature".to_vec();
        let full = [&archive[..], &sig, &(sig.len() as u32).to_be_bytes()].concat();
        let mut whole = full.clone();
        assert_eq!(split_signature(&mut whole).unwrap(), sig);
        assert_eq!(whole, archive);
        for cut in 1..full.len() {
            let mut part = full[..full.len() - cut].to_vec();
            if let Ok(found) = split_signature(&mut part) {
                assert!(found != sig || part != archive, "cut {cut}");
            }
        }
        // A file shorter on disk than the expected package is read as is and
        // then fails the signature check; an empty one is refused outright.
        let file = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(file.path(), &full[..full.len() / 2]).unwrap();
        assert_eq!(read(file.path(), MAX_BYTES).unwrap().len(), full.len() / 2);
    }

    #[test]
    fn package_version_is_strict() {
        assert_eq!(
            version(Path::new("CORTEX-CASE-0.9.22.app.tar.gz")).unwrap(),
            "0.9.22"
        );
        for name in [
            "other.app.tar.gz",
            "CORTEX-CASE-1.2.app.tar.gz",
            "CORTEX-CASE-1.02.3.app.tar.gz",
            "CORTEX-CASE-1.2.3.app.tar.gz.sig",
        ] {
            assert!(version(Path::new(name)).is_err());
        }
    }

    #[test]
    fn empty_large_and_nonregular_files_are_rejected_before_reading() {
        let file = tempfile::NamedTempFile::new().unwrap();
        assert!(read(file.path(), 8).is_err());
        file.as_file().set_len(9).unwrap();
        assert!(read(file.path(), 8).is_err());
        assert!(read(file.path().parent().unwrap(), 8).is_err());
        assert!(read(file.path(), 9).is_ok());
    }
}
