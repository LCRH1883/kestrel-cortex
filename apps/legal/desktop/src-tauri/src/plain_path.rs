//! Paths for the bundled programs that cannot open every folder name on Windows.
//!
//! PostgreSQL, Tesseract and Ghostscript read paths in the computer's older local encoding, and the app and its data
//! live in the user's own folder. Someone called Zoë 서울 would otherwise have no database at all. Windows keeps a
//! second, short name for such folders (`C:\Users\ZO7F2A~1`), which every program can open.

use std::path::{Path, PathBuf};

/// `path` in letters every program can read, or `path` itself when it already is, when it does not exist, or when this
/// drive keeps no short names. Only Windows ever changes it.
pub fn plain(path: &Path) -> PathBuf {
    if is_plain(path) {
        return path.to_path_buf();
    }
    short_name(path).filter(|short| is_plain(short)).unwrap_or_else(|| path.to_path_buf())
}

pub fn is_plain(path: &Path) -> bool {
    path.to_str().is_some_and(str::is_ascii)
}

#[cfg(windows)]
fn short_name(path: &Path) -> Option<PathBuf> {
    use std::ffi::OsString;
    use std::os::windows::ffi::{OsStrExt, OsStringExt};
    use windows_sys::Win32::Storage::FileSystem::GetShortPathNameW;

    let long: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
    // First the length, with the closing zero, then the name without it.
    let needed = unsafe { GetShortPathNameW(long.as_ptr(), std::ptr::null_mut(), 0) };
    let mut short = vec![0u16; needed as usize];
    let written = unsafe { GetShortPathNameW(long.as_ptr(), short.as_mut_ptr(), needed) };
    (written > 0 && written < needed).then(|| PathBuf::from(OsString::from_wide(&short[..written as usize])))
}

#[cfg(not(windows))]
fn short_name(_path: &Path) -> Option<PathBuf> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_plain_or_missing_folder_is_left_alone() {
        for path in ["/tmp/example/Cortex Case", "/no such folder/Zoë 서울"] {
            assert_eq!(plain(Path::new(path)), PathBuf::from(path));
        }
        assert!(is_plain(Path::new("C:/Example/ZO7F2A~1")) && !is_plain(Path::new("C:/Example/서울")));
    }

    #[cfg(windows)]
    #[test]
    fn a_folder_with_unusual_letters_gets_a_name_every_program_can_open() {
        let parent = tempfile::tempdir().unwrap();
        let folder = parent.path().join("Zoë 서울").join("Cortex Case Data");
        std::fs::create_dir_all(&folder).unwrap();
        std::fs::write(folder.join("x"), "same folder").unwrap();
        let short = plain(&folder);
        assert!(is_plain(&short), "{}", short.display());
        assert_eq!(std::fs::read_to_string(short.join("x")).unwrap(), "same folder");
    }
}
