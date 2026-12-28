//! Files saved from the app's windows, its own and those of a connected computer. A page chooses the name, so only its
//! last part is used, cleaned; the file goes into the user's Downloads folder, never over another one, and nothing opens
//! it. The page that asked then hears where it went.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, PoisonError};
use tauri::webview::DownloadEvent;
use tauri::{Runtime, Url, Webview};

const LONGEST: usize = 180;
const LONGEST_ENDING: usize = 20;

/// WebKit on macOS does not report the destination at completion. Keep each window's requests
/// separate and wait for all pathless completions for the same URL before naming any of them.
static UNDER_WAY: Mutex<Vec<Group>> = Mutex::new(Vec::new());

struct Group {
    window: String,
    url: Url,
    files: Vec<Pending>,
    pathless: usize,
    failed: bool,
}

struct Pending {
    part: PathBuf,
    target: PathBuf,
}

type Notice = (String, bool);

impl Pending {
    fn start(folder: &Path, suggested: &str, taken: &[&Path]) -> Option<Self> {
        if !folder.is_absolute() || !folder.is_dir() {
            return None;
        }
        let target = place(folder, suggested, taken)?;
        // The webview needs a destination that does not exist. Reserve a private, unique
        // directory instead. A crash during transfer leaves no apparent finished document.
        let id = crate::config::random_hex_token(16).ok()?;
        let dir = folder.join(format!(".cortex-{id}"));
        let mut builder = fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(&dir).ok()?;
        Some(Self { part: dir.join("download.part"), target })
    }

    fn finish(self, success: bool) -> Notice {
        let dir = self.part.parent().unwrap();
        let name = self.target.file_name().unwrap().to_string_lossy();
        let regular = fs::symlink_metadata(dir).is_ok_and(|m| m.is_dir())
            && fs::symlink_metadata(&self.part).is_ok_and(|m| m.is_file());
        let saved = if success && regular { self.publish() } else { None };
        // Never use a path supplied in a completion event for deletion. Do not recursively
        // remove anything the webview or the user may have put next to the partial file.
        if regular {
            let _ = fs::remove_file(&self.part);
        }
        let _ = fs::remove_dir(dir);
        saved.map_or_else(|| (name.into_owned(), false), |actual| (actual, true))
    }

    fn publish(&self) -> Option<String> {
        let folder = self.target.parent()?;
        let name = self.target.file_name()?.to_str()?;
        let (base, ending) = split(name);
        for n in 1..10_000 {
            let candidate = if n == 1 { name.to_string() } else { format!("{base} {n}{ending}") };
            // The name may have been taken after the request. A hard link creates a complete
            // file in one step, never overwrites and fails closed on unsupported filesystems.
            match fs::hard_link(&self.part, folder.join(&candidate)) {
                Ok(()) => return Some(candidate),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(_) => return None,
            }
        }
        None
    }
}

/// False refuses the download.
pub fn handle<R: Runtime>(page: &Webview<R>, event: DownloadEvent<'_>) -> bool {
    handle_in(dirs::download_dir(), page, event)
}

pub(crate) fn handle_in<R: Runtime>(folder: Option<PathBuf>, page: &Webview<R>, event: DownloadEvent<'_>) -> bool {
    let (allowed, news) = step(page.label(), folder, event);
    for (name, ok) in news {
        let _ = page.eval(script(&name, ok));
    }
    allowed
}

/// Whether to go on, and what to tell the page: the file's name, and whether it is there.
fn step(window: &str, folder: Option<PathBuf>, event: DownloadEvent<'_>) -> (bool, Vec<Notice>) {
    let mut groups = UNDER_WAY.lock().unwrap_or_else(PoisonError::into_inner);
    match event {
        DownloadEvent::Requested { url, destination } => {
            let suggested = destination.to_string_lossy().into_owned();
            let taken: Vec<_> = groups.iter().flat_map(|g| g.files.iter().map(|f| f.target.as_path())).collect();
            let Some(file) = folder.and_then(|f| Pending::start(&f, &suggested, &taken)) else {
                return (false, vec![(clean(last_part(&suggested)), false)]);
            };
            *destination = file.part.clone();
            if let Some(group) = groups.iter_mut().find(|g| g.window == window && g.url == url) {
                group.files.push(file);
            } else {
                groups.push(Group { window: window.into(), url, files: vec![file], pathless: 0, failed: false });
            }
            (true, vec![])
        }
        DownloadEvent::Finished { url, success, path } => {
            let Some(index) = groups.iter().position(|g| g.window == window && g.url == url) else {
                return (true, vec![(String::new(), false)]);
            };
            let group = &mut groups[index];
            let mut notices = Vec::new();
            if let Some(path) = path {
                // A path is useful only for identifying a request we already know about.
                if let Some(i) = group.files.iter().position(|f| f.part == path) {
                    notices.push(group.files.remove(i).finish(success));
                } else {
                    return (true, vec![(String::new(), false)]);
                }
            } else {
                group.pathless += 1;
                group.failed |= !success;
            }
            if group.pathless == group.files.len() {
                let group = groups.remove(index);
                // A pathless failure could be any one of the remaining files. Never guess.
                notices.extend(group.files.into_iter().map(|file| file.finish(!group.failed)));
            }
            (true, notices)
        }
        _ => (true, vec![]),
    }
}

fn script(name: &str, ok: bool) -> String {
    let detail = serde_json::json!({ "name": name, "ok": ok });
    format!("window.dispatchEvent(new CustomEvent(\"cortex-download\", {{ detail: {detail} }}))")
}

fn exists(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok() // also a link that leads nowhere
}

/// A free place directly in `folder`: "name.pdf", "name 2.pdf", "name 3.pdf" …
fn place(folder: &Path, suggested: &str, taken: &[&Path]) -> Option<PathBuf> {
    let name = clean(&without_number(folder, last_part(suggested)));
    let (base, ending) = split(&name);
    (1..10_000)
        .map(|n| folder.join(if n == 1 { name.clone() } else { format!("{base} {n}{ending}") }))
        .find(|path| !exists(path) && !taken.iter().any(|t| same_place(t, path)))
}

/// Mac and Windows folders take "A.pdf" and "a.pdf" for the same file.
fn same_place(a: &Path, b: &Path) -> bool {
    a.to_string_lossy().to_lowercase() == b.to_string_lossy().to_lowercase()
}

fn last_part(path: &str) -> &str {
    path.rsplit(['/', '\\']).next().unwrap_or_default()
}

/// The web view has already added " (1)" when the name was in use. Take it off again, to number in one way only.
fn without_number(folder: &Path, name: &str) -> String {
    for dot in [name.find('.'), name.rfind('.'), Some(name.len())].into_iter().flatten() {
        let (base, ending) = name.split_at(dot);
        let Some((start, number)) = base.strip_suffix(')').and_then(|b| b.rsplit_once(" (")) else { continue };
        let plain = format!("{start}{ending}");
        if !start.is_empty() && !number.is_empty() && number.bytes().all(|b| b.is_ascii_digit()) && exists(&folder.join(&plain)) {
            return plain;
        }
    }
    name.to_string()
}

/// A plain name that every system accepts, and that is not a hidden file.
fn clean(name: &str) -> String {
    let hidden = |c: char| matches!(c, '\u{200B}'..='\u{200F}' | '\u{2028}'..='\u{202E}' | '\u{2060}'..='\u{206F}' | '\u{FEFF}');
    let name: String = name
        .chars()
        .filter(|c| !c.is_control() && !hidden(*c))
        .map(|c| if matches!(c, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*') { '_' } else { c })
        .collect();
    let name = name.trim_start_matches(['.', ' ']).trim_end_matches(['.', ' ']);
    if name.is_empty() {
        return "Download".into();
    }
    let (base, ending) = split(name);
    // Names of devices on Windows, whatever follows the first dot.
    let device = base.split('.').next().unwrap_or_default().trim_end().to_ascii_uppercase();
    let numbered = |start: &str| device.strip_prefix(start).is_some_and(|n| n.chars().count() == 1 && n != "0");
    let reserved = matches!(device.as_str(), "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$") || numbered("COM") || numbered("LPT");
    let mut short = String::from(if reserved { "_" } else { "" });
    for c in base.chars() {
        if short.len() + c.len_utf8() + ending.len() > LONGEST {
            break;
        }
        short.push(c);
    }
    format!("{}{ending}", short.trim_end())
}

fn split(name: &str) -> (&str, &str) {
    match name.rfind('.') {
        Some(dot) if dot > 0 && name.len() - dot <= LONGEST_ENDING => name.split_at(dot),
        _ => (name, ""),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn whatever_the_name_the_file_stays_in_the_folder() {
        let dir = tempfile::tempdir().unwrap();
        let long = format!("{}.pdf", "é".repeat(400));
        for (suggested, wanted) in [
            ("letter.pdf", "letter.pdf"),
            ("/tmp/example/Downloads/letter.pdf", "letter.pdf"),
            ("../../etc/passwd", "passwd"),
            ("..\\..\\Start Menu\\run.bat", "run.bat"),
            ("C:\\Windows\\x.dll", "x.dll"),
            ("..", "Download"),
            ("", "Download"),
            ("folder/", "Download"),
            (".zshrc", "zshrc"),
            ("a:b*c?.txt", "a_b_c_.txt"),
            ("in\u{202E}fdp.exe\n", "infdp.exe"),
            ("nul", "_nul"),
            ("COM1.tar.gz", "_COM1.tar.gz"),
            ("command.txt", "command.txt"),
            ("report. . ", "report"),
            ("서울 계약서.pdf", "서울 계약서.pdf"),
        ] {
            let place = place(dir.path(), suggested, &[]).unwrap();
            assert_eq!(place, dir.path().join(wanted), "{suggested:?}");
        }
        for name in [long.as_str(), &"x".repeat(5000), &format!("a.{}", "b".repeat(5000))] {
            let place = place(dir.path(), name, &[]).unwrap();
            assert_eq!(place.parent(), Some(dir.path()));
            assert!(place.file_name().unwrap().len() <= LONGEST);
            fs::write(place, "").unwrap();
        }
        assert!(place(dir.path(), &long, &[]).unwrap().to_string_lossy().ends_with(" 2.pdf"));
    }

    fn start(window: &str, folder: Option<PathBuf>) -> (bool, PathBuf) {
        let url = "http://127.0.0.1:1/file".parse().unwrap();
        let mut to = PathBuf::from("/x/a.pdf");
        let (allowed, notices) = step(window, folder, DownloadEvent::Requested { url, destination: &mut to });
        assert_eq!(notices.is_empty(), allowed);
        (allowed, to)
    }

    fn end(window: &str, path: Option<PathBuf>, success: bool) -> Vec<Notice> {
        let url = "http://127.0.0.1:1/file".parse().unwrap();
        step(window, None, DownloadEvent::Finished { url, path, success }).1
    }

    #[test]
    fn the_page_hears_the_name_the_file_got() {
        let dir = tempfile::tempdir().unwrap();
        let here = dir.path();
        let ask = |folder| start("names", folder);
        for folder in [None, Some("relative".into()), Some(here.join("missing"))] {
            assert!(!ask(folder).0);
        }
        let (allowed, part) = ask(Some(here.into()));
        assert!(allowed);
        fs::write(&part, b"complete").unwrap();
        assert!(!here.join("a.pdf").exists());
        fs::write(here.join("a.pdf"), b"arrived meanwhile").unwrap();
        assert_eq!(end("names", None, true), [("a 2.pdf".into(), true)]);
        assert_eq!(fs::read(here.join("a.pdf")).unwrap(), b"arrived meanwhile");
        assert_eq!(fs::read(here.join("a 2.pdf")).unwrap(), b"complete");
        assert!(!part.parent().unwrap().exists());
        assert_eq!(end("names", None, true), [(String::new(), false)]);
    }

    #[test]
    fn failures_and_missing_files_never_appear_finished() {
        let dir = tempfile::tempdir().unwrap();
        let ask = || start("fail", Some(dir.path().into())).1;
        let part = ask();
        fs::write(&part, b"half").unwrap();
        let unrelated = part.with_file_name("other");
        fs::write(&unrelated, b"keep").unwrap();
        assert_eq!(end("fail", None, false), [("a.pdf".into(), false)]);
        assert!(!part.exists());
        assert_eq!(fs::read(&unrelated).unwrap(), b"keep");
        let absent = ask();
        assert_eq!(end("fail", Some(absent), true), [("a.pdf".into(), false)]);
        assert!(!dir.path().join("a.pdf").exists());
    }

    #[test]
    fn concurrent_downloads_can_finish_out_of_order() {
        let dir = tempfile::tempdir().unwrap();
        let ask = |window| start(window, Some(dir.path().into())).1;
        let first = ask("repeat");
        let second = ask("repeat");
        let third = ask("other");
        fs::write(&first, b"partial").unwrap();
        fs::write(&second, b"complete").unwrap();
        fs::write(&third, b"other window").unwrap();
        assert_eq!(end("other", None, true), [("a 3.pdf".into(), true)]);
        assert!(end("repeat", None, false).is_empty());
        assert_eq!(end("repeat", Some(second), true), [("a 2.pdf".into(), true), ("a.pdf".into(), false)]);
        assert!(!dir.path().join("a.pdf").exists());
        assert_eq!(fs::read(dir.path().join("a 2.pdf")).unwrap(), b"complete");
        assert_eq!(fs::read(dir.path().join("a 3.pdf")).unwrap(), b"other window");
    }

    #[test]
    fn ambiguous_interruption_and_unknown_paths_cannot_publish_a_partial_file() {
        let dir = tempfile::tempdir().unwrap();
        for text in ["partial", "complete"] {
            fs::write(start("ambiguous", Some(dir.path().into())).1, text).unwrap();
        }
        let user_file = dir.path().join("user.pdf");
        fs::write(&user_file, "user").unwrap();
        assert_eq!(end("ambiguous", Some(user_file.clone()), true), [(String::new(), false)]);
        assert!(end("ambiguous", None, true).is_empty());
        let notices = end("ambiguous", None, false);
        assert_eq!(notices.len(), 2);
        assert!(notices.iter().all(|(_, ok)| !ok));
        assert_eq!(fs::read(user_file).unwrap(), b"user");
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
    }

    #[cfg(unix)]
    #[test]
    fn stage_symlinks_are_never_published_or_unlinked() {
        let dir = tempfile::tempdir().unwrap();
        let target = dir.path().join("user.pdf");
        fs::write(&target, "user").unwrap();
        let part = start("links", Some(dir.path().into())).1;
        std::os::unix::fs::symlink(&target, &part).unwrap();
        assert_eq!(end("links", None, true), [("a.pdf".into(), false)]);
        assert!(part.is_symlink());
        assert_eq!(fs::read(target).unwrap(), b"user");
        assert!(!dir.path().join("a.pdf").exists());
    }

    #[test]
    fn a_name_cannot_become_script() {
        let script = script("\"});alert(1);//\\.pdf", true);
        assert_eq!(script, r#"window.dispatchEvent(new CustomEvent("cortex-download", { detail: {"name":"\"});alert(1);//\\.pdf","ok":true} }))"#);
    }

    #[test]
    fn no_file_is_written_over() {
        let dir = tempfile::tempdir().unwrap();
        let next = |suggested: &str, taken: &[&Path]| {
            place(dir.path(), suggested, taken).unwrap().file_name().unwrap().to_string_lossy().into_owned()
        };
        assert_eq!(next("a (1).pdf", &[]), "a (1).pdf", "its own name");
        fs::write(dir.path().join("a.pdf"), "").unwrap();
        assert_eq!(next("a.pdf", &[]), "a 2.pdf");
        assert_eq!(next("a (1).pdf", &[]), "a 2.pdf", "numbered by the web view");
        assert_eq!(next("a.pdf", &[&dir.path().join("A 2.pdf")]), "a 3.pdf", "another download is on its way there");
        fs::write(dir.path().join("a 2.pdf"), "").unwrap();
        assert_eq!(next("a.pdf", &[]), "a 3.pdf");
        fs::write(dir.path().join("v1.2 plan.pdf"), "").unwrap();
        assert_eq!(next("v1 (1).2 plan.pdf", &[]), "v1.2 plan 2.pdf");
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink("/nowhere/at/all", dir.path().join("link.pdf")).unwrap();
            assert_eq!(next("link.pdf", &[]), "link 2.pdf");
        }
    }
}
