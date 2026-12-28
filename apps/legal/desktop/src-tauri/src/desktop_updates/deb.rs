//! A .deb is installed by the administrator, never by the app. The checked package goes where the person can find
//! it, and their own software installer asks for the password.
use std::{
    fs, io,
    io::Write,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};

pub(super) fn folder(data_dir: &Path) -> PathBuf {
    dirs::download_dir()
        .filter(|dir| dir.is_dir())
        .or_else(dirs::home_dir)
        .unwrap_or_else(|| data_dir.to_path_buf())
}

/// Save the verified package without touching a different file of the same name.
pub(super) fn save(folder: &Path, version: &str, bytes: &[u8]) -> io::Result<PathBuf> {
    for copy in 1..100 {
        let suffix = if copy == 1 { String::new() } else { format!("-{copy}") };
        let path = folder.join(format!("cortex-case_{version}{suffix}.deb"));
        match fs::File::create_new(&path) {
            Ok(mut file) => {
                let written = file.write_all(bytes).and_then(|()| file.sync_all());
                if let Err(err) = written {
                    let _ = fs::remove_file(&path);
                    return Err(err);
                }
                return Ok(path);
            }
            Err(err) if err.kind() == io::ErrorKind::AlreadyExists => {
                if fs::read(&path).is_ok_and(|existing| existing == bytes) {
                    return Ok(path);
                }
            }
            Err(err) => return Err(err),
        }
    }
    Err(io::Error::from(io::ErrorKind::AlreadyExists))
}

/// Hand the file to the program this computer uses for packages.
pub(super) fn open(path: &Path) -> Result<(), String> {
    let failed = || {
        format!(
            "Could not open your software installer. Close Cortex Case and open {} from your files.",
            path.display()
        )
    };
    let mut child = Command::new("xdg-open").arg(path).spawn().map_err(|_| failed())?;
    let deadline = Instant::now() + Duration::from_secs(3);
    while Instant::now() < deadline {
        match child.try_wait() {
            Ok(Some(status)) => return status.success().then_some(()).ok_or_else(failed),
            Ok(None) => std::thread::sleep(Duration::from_millis(100)),
            Err(_) => return Err(failed()),
        }
    }
    // Still running: the installer itself is open.
    Ok(())
}
