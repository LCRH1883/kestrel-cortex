//! An AppImage starts the app with settings that point Linux at the window libraries inside the AppImage. They are
//! right for the app's own window and wrong for every other program: the bundled Python, PostgreSQL and OCR tools bring
//! their own libraries, and a document opens in a program of the computer. Outside an AppImage nothing changes.

use std::collections::BTreeMap;
use std::ffi::OsString;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::process::Command;

/// Names the AppImage sets for itself, whatever their value.
const ITS_OWN: [&str; 6] = ["APPDIR", "APPIMAGE", "ARGV0", "OWD", "GTK_THEME", "APPIMAGE_GTK_THEME"];

/// Give a program about to be started the settings the person's session had. Call it before setting any others.
pub fn outside(cmd: &mut Command) {
    let Some(root) = std::env::var_os("APPDIR").filter(|root| root.len() > 1) else { return };
    for (name, value) in restored(std::env::vars_os(), &root) {
        match value {
            Some(value) => cmd.env(name, value),
            None => cmd.env_remove(name),
        };
    }
}

/// Only the settings that must change: without the folders inside `root`, or `None` when nothing else is left.
fn restored(
    settings: impl Iterator<Item = (OsString, OsString)>,
    root: &OsString,
) -> BTreeMap<OsString, Option<OsString>> {
    let inside = |part: &[u8]| {
        part.strip_prefix(root.as_bytes()).is_some_and(|rest| rest.is_empty() || rest[0] == b'/')
    };
    let mut changed = BTreeMap::new();
    for (name, value) in settings {
        if ITS_OWN.iter().any(|own| name == *own) {
            changed.insert(name, None);
            continue;
        }
        let parts: Vec<&[u8]> = value.as_bytes().split(|byte| *byte == b':').collect();
        if !parts.iter().any(|part| inside(part)) {
            continue;
        }
        let kept: Vec<&[u8]> = parts.into_iter().filter(|part| !part.is_empty() && !inside(part)).collect();
        // The AppImage adds /usr/share itself. Alone it would hide /usr/local/share, which is searched by default.
        let empty = kept.is_empty() || (name == "XDG_DATA_DIRS" && kept == [b"/usr/share"]);
        changed.insert(name, (!empty).then(|| OsString::from_vec(kept.join(&b':'))));
    }
    changed
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn removes_what_the_appimage_added_and_keeps_the_rest() {
        let settings = [
            ("APPDIR", "/tmp/.mount_a"),
            ("GTK_THEME", "Adwaita:light"),
            ("PYTHONHOME", "/tmp/.mount_a/usr/"),
            ("LD_LIBRARY_PATH", "/tmp/.mount_a/usr/lib/:/tmp/.mount_a/lib/:"),
            ("PATH", "/tmp/.mount_a/usr/bin/:/usr/local/bin:/usr/bin"),
            ("XDG_DATA_DIRS", "/tmp/.mount_a/usr/share:/usr/share:"),
            ("QT_PLUGIN_PATH", "/tmp/.mount_a/usr/lib/qt5:/opt/qt"),
            ("HOME", "/home/person"),
            ("OTHER", "/tmp/.mount_ab/usr"),
        ];
        let changed = restored(settings.into_iter().map(|(n, v)| (n.into(), v.into())), &"/tmp/.mount_a".into());
        let expected: BTreeMap<OsString, Option<OsString>> = [
            ("APPDIR", None),
            ("GTK_THEME", None),
            ("PYTHONHOME", None),
            ("LD_LIBRARY_PATH", None),
            ("PATH", Some("/usr/local/bin:/usr/bin")),
            ("XDG_DATA_DIRS", None),
            ("QT_PLUGIN_PATH", Some("/opt/qt")),
        ]
        .into_iter()
        .map(|(name, value)| (name.into(), value.map(Into::into)))
        .collect();
        assert_eq!(changed, expected);
    }
}
