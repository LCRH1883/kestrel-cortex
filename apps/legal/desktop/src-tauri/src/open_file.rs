use crate::updater::AppState;
use serde::Serialize;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone, Serialize)]
pub struct OpenedFileResult {
    pub path: PathBuf,
    /// Previous local working copy that differs from the downloaded version.
    pub preserved_path: Option<PathBuf>,
    pub filename: String,
    pub editable: bool,
    pub mtime_ms: u64,
}

#[derive(Debug, Clone, Serialize)]
pub struct EditedFileCheck {
    pub changed: bool,
    pub mtime_ms: u64,
    pub content_base64: Option<String>,
}

/// Sanitize a filename to a single safe basename with its original extension preserved.
pub fn sanitize_filename(raw: &str) -> String {
    let base = Path::new(raw)
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("document");
    let cleaned: String = base
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_' | ' ') {
                c
            } else {
                '_'
            }
        })
        .collect();
    let trimmed = cleaned.trim().trim_start_matches('.');
    if trimmed.is_empty() {
        "document".to_string()
    } else if trimmed.len() > 140 {
        // Keep extension when truncating long names.
        if let Some(dot) = trimmed.rfind('.') {
            let ext = &trimmed[dot..];
            let stem_max = 140usize.saturating_sub(ext.len());
            format!("{}{}", &trimmed[..stem_max], ext)
        } else {
            trimmed[..140].to_string()
        }
    } else {
        trimmed.to_string()
    }
}

pub fn sanitize_key(raw: &str) -> String {
    let cleaned: String = raw
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
        .take(80)
        .collect();
    if cleaned.is_empty() {
        "item".to_string()
    } else {
        cleaned
    }
}

fn mtime_millis(path: &Path) -> Result<u64, String> {
    let meta = fs::metadata(path).map_err(|e| format!("Could not read metadata: {e}"))?;
    let modified = meta
        .modified()
        .map_err(|e| format!("Could not read modification time: {e}"))?;
    let dur = modified.duration_since(UNIX_EPOCH).unwrap_or_default();
    Ok(dur.as_millis() as u64)
}

fn now_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

pub fn decode_base64(input: &str) -> Result<Vec<u8>, String> {
    let mut out = Vec::with_capacity(input.len() * 3 / 4);
    let mut buf: u32 = 0;
    let mut bits: u8 = 0;

    for b in input.bytes() {
        if b.is_ascii_whitespace() {
            continue;
        }
        if b == b'=' {
            break;
        }
        let val = match b {
            b'A'..=b'Z' => b - b'A',
            b'a'..=b'z' => b - b'a' + 26,
            b'0'..=b'9' => b - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            _ => return Err("Invalid base64 character".into()),
        };
        buf = (buf << 6) | (val as u32);
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push(((buf >> bits) & 0xff) as u8);
        }
    }
    Ok(out)
}

pub fn encode_base64(bytes: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = if chunk.len() > 1 { chunk[1] as u32 } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] as u32 } else { 0 };
        let n = (b0 << 16) | (b1 << 8) | b2;
        out.push(TABLE[((n >> 18) & 0x3f) as usize] as char);
        out.push(TABLE[((n >> 12) & 0x3f) as usize] as char);
        if chunk.len() > 1 {
            out.push(TABLE[((n >> 6) & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(TABLE[(n & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
    }
    out
}

/// Keep the original layout for the first copy. If an editor may still own
/// that path, put each divergent download in a new directory with the same
/// filename. The newest copy remains discoverable after a desktop restart.
fn latest_edit(dir: &Path, filename: &str) -> std::io::Result<(u64, PathBuf)> {
    let mut highest = 0;
    let mut latest = (0, dir.join(filename));
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let name = entry.file_name();
        let Some(number) = name
            .to_str()
            .and_then(|s| s.strip_prefix("copy-"))
            .and_then(|s| s.parse::<u64>().ok())
        else {
            continue;
        };
        highest = highest.max(number);
        if number > latest.0 && entry.file_type()?.is_dir() {
            let path = entry.path().join(filename);
            if path.try_exists()? {
                latest = (number, path);
            }
        }
    }
    Ok((highest, latest.1))
}

pub fn write_cached_file(
    data_dir: &Path,
    filename: &str,
    bytes: &[u8],
    editable: bool,
    edit_key: Option<&str>,
) -> Result<OpenedFileResult, String> {
    let safe_name = sanitize_filename(filename);
    let target_dir = if editable {
        let key = sanitize_key(edit_key.unwrap_or("draft"));
        data_dir.join("open-cache").join("editing").join(key)
    } else {
        data_dir.join("open-cache").join("readonly")
    };
    fs::create_dir_all(&target_dir)
        .map_err(|e| format!("Could not prepare local file cache: {e}"))?;
    let root = fs::canonicalize(data_dir).map_err(|e| e.to_string())?;
    if !fs::canonicalize(&target_dir)
        .map_err(|e| e.to_string())?
        .starts_with(root)
    {
        return Err("Refusing to open a file outside the local data folder.".into());
    }

    let mut preserved_path = None;
    let path = if editable {
        let (number, previous) = latest_edit(&target_dir, &safe_name)
            .map_err(|e| format!("Could not locate the previous working copy: {e}"))?;
        if previous.try_exists().map_err(|e| e.to_string())? {
            if !fs::symlink_metadata(&previous)
                .map_err(|e| e.to_string())?
                .is_file()
            {
                return Err("The working copy is not a regular file.".into());
            }
            let mtime_ms = mtime_millis(&previous)?;
            if fs::read(&previous).map_err(|e| format!("Could not read the working copy: {e}"))?
                == bytes
            {
                return Ok(OpenedFileResult {
                    path: previous,
                    preserved_path: None,
                    filename: safe_name,
                    editable,
                    mtime_ms,
                });
            }
            preserved_path = Some(previous);
            let next = number
                .checked_add(1)
                .ok_or("Too many local working copies.")?;
            let copy = target_dir.join(format!("copy-{next}"));
            fs::create_dir(&copy)
                .map_err(|e| format!("Could not create a new working copy: {e}"))?;
            copy.join(&safe_name)
        } else {
            previous
        }
    } else {
        target_dir.join(format!("{}-{}", now_millis(), safe_name))
    };

    let mut file =
        fs::File::create_new(&path).map_err(|e| format!("Could not create temporary file: {e}"))?;
    file.write_all(bytes)
        .map_err(|e| format!("Could not write temporary file: {e}"))?;

    if !editable {
        let mut perms = file.metadata().map_err(|e| e.to_string())?.permissions();
        perms.set_readonly(true);
        file.set_permissions(perms)
            .map_err(|e| format!("Could not protect temporary file: {e}"))?;
    }

    drop(file);
    let mtime_ms = mtime_millis(&path)?;
    Ok(OpenedFileResult {
        path,
        preserved_path,
        filename: safe_name,
        editable,
        mtime_ms,
    })
}

fn launch_default_app(path: &Path) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    let status = Command::new("open").arg(path).spawn();

    #[cfg(target_os = "windows")]
    let status = Command::new("cmd")
        .args(["/C", "start", ""])
        .arg(path)
        .spawn();

    #[cfg(all(unix, not(target_os = "macos")))]
    let status = Command::new("xdg-open").arg(path).spawn();

    status
        .map(|_| ())
        .map_err(|e| format!("Could not launch default application: {e}"))
}

pub fn check_cached_edit(
    data_dir: &Path,
    path_str: &str,
    last_mtime_ms: u64,
) -> Result<EditedFileCheck, String> {
    let edit_root = data_dir.join("open-cache").join("editing");
    let canonical_root = fs::canonicalize(&edit_root)
        .map_err(|_| "Edit cache directory does not exist".to_string())?;
    let target = PathBuf::from(path_str);
    let canonical_target = fs::canonicalize(&target)
        .map_err(|e| format!("Edited file is no longer accessible: {e}"))?;

    if !canonical_target.starts_with(&canonical_root) {
        return Err("Refusing to inspect path outside the Cortex Case edit cache.".into());
    }

    let mtime = mtime_millis(&canonical_target)?;
    if mtime <= last_mtime_ms {
        return Ok(EditedFileCheck {
            changed: false,
            mtime_ms: mtime,
            content_base64: None,
        });
    }

    let bytes =
        fs::read(&canonical_target).map_err(|e| format!("Could not read saved file: {e}"))?;
    if bytes.is_empty() {
        return Ok(EditedFileCheck {
            changed: false,
            mtime_ms: last_mtime_ms,
            content_base64: None,
        });
    }

    Ok(EditedFileCheck {
        changed: true,
        mtime_ms: mtime,
        content_base64: Some(encode_base64(&bytes)),
    })
}

#[tauri::command]
pub fn open_file_in_default_app(
    state: tauri::State<'_, AppState>,
    filename: String,
    content_base64: String,
    editable: bool,
    edit_key: Option<String>,
) -> Result<OpenedFileResult, String> {
    let bytes = decode_base64(&content_base64)?;
    let opened = write_cached_file(
        &state.data_dir,
        &filename,
        &bytes,
        editable,
        edit_key.as_deref(),
    )?;
    launch_default_app(&opened.path)?;
    Ok(opened)
}

#[tauri::command]
pub fn check_edited_file(
    state: tauri::State<'_, AppState>,
    path: String,
    last_mtime_ms: u64,
) -> Result<EditedFileCheck, String> {
    check_cached_edit(&state.data_dir, &path, last_mtime_ms)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn base64_roundtrip() {
        let samples: &[&[u8]] = &[b"", b"a", b"ab", b"abc", b"hello world\x00\xff\xfe"];
        for s in samples {
            let enc = encode_base64(s);
            let dec = decode_base64(&enc).expect("decode should succeed");
            assert_eq!(dec.as_slice(), *s);
        }
    }

    #[test]
    fn sanitize_strips_traversal_and_keeps_extension() {
        assert_eq!(sanitize_filename("../../secret.pdf"), "secret.pdf");
        assert_eq!(
            sanitize_filename("letter: draft?.docx"),
            "letter_ draft_.docx"
        );
        assert_eq!(sanitize_filename("..."), "document");
    }

    #[test]
    fn reopening_preserves_each_divergent_copy_and_reuses_unchanged_downloads() {
        let dir = tempdir().unwrap();
        let open =
            || write_cached_file(dir.path(), "draft.md", b"server", true, Some("draft-1")).unwrap();
        let first = open();
        assert!(first.preserved_path.is_none());
        assert_eq!(open().path, first.path);
        fs::write(&first.path, b"unsynced").unwrap();
        let second = open();
        assert_eq!(second.preserved_path.as_ref(), Some(&first.path));
        assert_ne!(first.path, second.path);
        assert_eq!(open().path, second.path);
        fs::write(&second.path, b"another edit").unwrap();
        let third = open();
        assert_eq!(third.preserved_path.as_ref(), Some(&second.path));
        assert_eq!(fs::read(first.path).unwrap(), b"unsynced");
        assert_eq!(fs::read(second.path).unwrap(), b"another edit");
        assert_eq!(fs::read(&third.path).unwrap(), b"server");
        let reopened = open();
        assert_eq!(reopened.path, third.path);
        assert!(reopened.preserved_path.is_none());
        assert_eq!(reopened.mtime_ms, third.mtime_ms);
        assert_eq!(reopened.path.file_name().unwrap(), "draft.md");
    }

    #[test]
    fn readonly_and_editable_cache_behavior() {
        let dir = tempdir().unwrap();
        let ro_path = write_cached_file(dir.path(), "vault.pdf", b"%PDF-1.4", false, None)
            .unwrap()
            .path;
        assert!(fs::metadata(&ro_path).unwrap().permissions().readonly());

        let opened = write_cached_file(
            dir.path(),
            "draft.docx",
            b"initial-bytes",
            true,
            Some("draft-42"),
        )
        .unwrap();
        let ed_path = opened.path;
        let mtime = opened.mtime_ms;
        assert!(!fs::metadata(&ed_path).unwrap().permissions().readonly());

        // Unchanged check returns changed = false
        let same = check_cached_edit(dir.path(), ed_path.to_str().unwrap(), mtime).unwrap();
        assert!(!same.changed);

        // Path outside editing dir is rejected
        let outside = check_cached_edit(dir.path(), ro_path.to_str().unwrap(), 0);
        assert!(outside.is_err());

        // Simulated save with older last_mtime returns updated bytes
        fs::write(&ed_path, b"updated-bytes").unwrap();
        let updated = check_cached_edit(
            dir.path(),
            ed_path.to_str().unwrap(),
            mtime.saturating_sub(5000),
        )
        .unwrap();
        assert!(updated.changed);
        assert_eq!(
            decode_base64(&updated.content_base64.unwrap()).unwrap(),
            b"updated-bytes"
        );
    }
}
