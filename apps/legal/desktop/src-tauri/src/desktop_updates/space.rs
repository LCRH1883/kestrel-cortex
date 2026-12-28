//! Refuse a replacement before anything changes when the disk cannot hold the
//! extracted package and the retained copy. Mirrors the backend upgrade check in
//! core/caseorg_core/platform/upgrade.py: required size plus a 100 MB margin.
#[cfg(not(windows))]
use std::process::Command;
use std::{fs, io, path::Path};

const MARGIN: u64 = 100 * 1024 * 1024;
const MB: u64 = 1024 * 1024;
pub(super) const UNKNOWN: &str = "Could not check free disk space. Nothing was changed.";

/// The gzip trailer holds the uncompressed size modulo 2^32. The archive is
/// never smaller than the compressed bytes, so a wrapped value cannot hide it.
pub(super) fn extracted_estimate(archive: &[u8]) -> u64 {
    let isize = archive
        .len()
        .checked_sub(4)
        .and_then(|at| archive[at..].try_into().ok())
        .map(u32::from_le_bytes)
        .unwrap_or_default();
    u64::from(isize).max(archive.len() as u64)
}

/// Bytes under `path`, counting symlinks themselves rather than their targets.
pub(super) fn tree_size(path: &Path) -> io::Result<u64> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_dir() {
        return Ok(meta.len());
    }
    fs::read_dir(path)?.try_fold(0, |sum, entry| Ok(sum + tree_size(&entry?.path())?))
}

#[cfg(not(windows))]
fn parse_df(output: &str) -> Option<u64> {
    let fields: Vec<&str> = output.lines().nth(1)?.split_whitespace().collect();
    fields.get(3)?.parse::<u64>().ok()?.checked_mul(1024)
}

/// Available bytes for this person on the drive holding `path`.
#[cfg(windows)]
pub(super) fn free_bytes(path: &Path) -> io::Result<u64> {
    use std::os::windows::ffi::OsStrExt;
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    let mut free = 0u64;
    // SAFETY: the path ends with a zero, `free` outlives the call, and the other results may be null.
    let ok = unsafe {
        windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW(
            wide.as_ptr(),
            &mut free,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
        )
    };
    if ok == 0 { Err(io::Error::last_os_error()) } else { Ok(free) }
}

/// Available bytes on the volume holding `path`, using POSIX df output.
#[cfg(not(windows))]
pub(super) fn free_bytes(path: &Path) -> io::Result<u64> {
    let mut df = Command::new("/bin/df");
    #[cfg(target_os = "linux")]
    crate::appimage_env::outside(&mut df);
    let output = df.arg("-Pk").arg(path).output()?;
    if !output.status.success() {
        return Err(io::Error::other("df failed"));
    }
    parse_df(&String::from_utf8_lossy(&output.stdout))
        .ok_or_else(|| io::Error::other("unexpected df output"))
}

#[cfg(unix)]
fn same_volume(a: &Path, b: &Path) -> bool {
    use std::os::unix::fs::MetadataExt;
    matches!((fs::metadata(a), fs::metadata(b)), (Ok(x), Ok(y)) if x.dev() == y.dev())
}

#[cfg(not(unix))]
fn same_volume(a: &Path, b: &Path) -> bool {
    // The first part of a full Windows path names the drive.
    matches!((a.canonicalize(), b.canonicalize()), (Ok(x), Ok(y)) if x.components().next() == y.components().next())
}

pub(super) fn refusal(free: u64, needed: u64) -> Option<String> {
    (free < needed).then(|| {
        format!(
            "Not enough free disk space to install this update safely: {} MB free, {} MB needed. \
             Free some space and try again. Nothing was changed.",
            free / MB,
            needed / MB
        )
    })
}

/// The installer extracts beside the bundle; the retained copy goes in the
/// profile's update folder. Check each volume, or their sum when shared.
pub(super) fn check(
    archive: &[u8],
    bundle: &Path,
    retained_dir: &Path,
    free: impl Fn(&Path) -> io::Result<u64>,
) -> Result<(), String> {
    let install_volume = bundle.parent().unwrap_or(bundle);
    check_sizes(extracted_estimate(archive), bundle, install_volume, retained_dir, free)
}

/// `staging` bytes are written on the install volume, and a copy of `installed` in `retained_dir`.
pub(super) fn check_sizes(
    staging: u64,
    installed: &Path,
    install_volume: &Path,
    retained_dir: &Path,
    free: impl Fn(&Path) -> io::Result<u64>,
) -> Result<(), String> {
    let staging = staging + MARGIN;
    let retained = tree_size(installed).map_err(|_| UNKNOWN)? + MARGIN;
    fs::create_dir_all(retained_dir).map_err(|_| UNKNOWN)?;
    let checks = if same_volume(install_volume, retained_dir) {
        vec![(install_volume, staging + retained - MARGIN)]
    } else {
        vec![(install_volume, staging), (retained_dir, retained)]
    };
    for (path, needed) in checks {
        if let Some(message) = refusal(free(path).map_err(|_| UNKNOWN)?, needed) {
            return Err(message);
        }
    }
    Ok(())
}

#[cfg(all(test, not(windows)))]
mod tests {
    use super::*;

    #[test]
    fn df_output_and_gzip_trailer_are_parsed() {
        let df = "Filesystem 1024-blocks Used Available Capacity Mounted on\n\
                  /dev/disk3s5 100 40 60 40% /System/Volumes/Data\n";
        assert_eq!(parse_df(df), Some(60 * 1024));
        assert_eq!(parse_df("header only\n"), None);
        assert_eq!(extracted_estimate(&[0, 0, 0, 0, 0x00, 0x10, 0, 0]), 4096);
        // A wrapped trailer never reports less than the compressed size.
        assert_eq!(extracted_estimate(&[9; 6]), 0x0909_0909);
        assert_eq!(extracted_estimate(&[0; 10]), 10);
        assert_eq!(extracted_estimate(&[]), 0);
        let tmp = tempfile::tempdir().unwrap();
        assert!(free_bytes(tmp.path()).unwrap() > 0);
    }
}
