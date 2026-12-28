//! What an update is for, read from its signature. The signing tool records the name of the file it signed, for
//! example `CORTEX-CASE-0.15.0-linux-x86_64.deb`, and the signature covers that name. The name of the chosen file
//! on disk proves nothing and is not used.
use super::installed::Kind;

const NOT_OURS: &str = "This file is not a Cortex Case update. Nothing was changed.";

#[derive(Debug, Eq, PartialEq)]
pub(super) struct Signed {
    pub file: String,
    pub version: String,
}

/// The signed file name and version. Trust them only after the signature itself was verified.
pub(super) fn read(signature: &str) -> Option<Signed> {
    let text = String::from_utf8(crate::open_file::decode_base64(signature).ok()?).ok()?;
    let comment = text.lines().nth(2)?.strip_prefix("trusted comment: ")?;
    let field = |name: &str| comment.split('\t').find_map(|part| part.strip_prefix(name));
    Some(Signed { file: field("file:")?.into(), version: field("version:")?.into() })
}

/// Exactly three plain numbers, so equal versions always look equal.
fn numbers(version: &str) -> Option<[u64; 3]> {
    let parts: Vec<u64> = version
        .split('.')
        .map(|part| part.parse().ok().filter(|n: &u64| n.to_string() == part))
        .collect::<Option<_>>()?;
    parts.try_into().ok()
}

fn system(os: &str) -> Option<&'static str> {
    match os {
        "darwin" => Some("a Mac"),
        "windows" => Some("Windows"),
        "linux" => Some("Linux"),
        _ => None,
    }
}

fn processor(arch: &str) -> Option<&'static str> {
    match arch {
        "x86_64" => Some("an Intel or AMD (x86_64)"),
        "aarch64" => Some("an ARM (aarch64)"),
        _ => None,
    }
}

/// Refuse, in plain words, an update that is not a newer Cortex Case for this computer. `same_version` is the
/// release check, which wants the version it runs.
pub(super) fn check(
    signed: &Signed,
    kind: Kind,
    arch: &str,
    current: &str,
    same_version: bool,
) -> Result<(), String> {
    let name = signed.file.strip_prefix("CORTEX-CASE-").ok_or(NOT_OURS)?;
    let rest = name
        .strip_prefix(signed.version.as_str())
        .and_then(|rest| rest.strip_prefix('-'))
        .ok_or(NOT_OURS)?;
    let (platform, artifact) = rest.split_once('.').ok_or(NOT_OURS)?;
    let (os, built_for) = platform.split_once('-').ok_or(NOT_OURS)?;
    let its_system = system(os).ok_or(NOT_OURS)?;
    let its_processor = processor(built_for).ok_or(NOT_OURS)?;
    if os != kind.os() {
        return Err(format!(
            "This update is for {its_system}. This computer runs {}. Choose the file for this computer.",
            system(kind.os()).unwrap_or("another system")
        ));
    }
    if built_for != arch {
        return Err(format!(
            "This update is for a computer with {its_processor} processor. This computer has {} processor. \
             Choose the file for this computer.",
            processor(arch).unwrap_or("another")
        ));
    }
    if artifact != kind.artifact() {
        return Err(match (kind, artifact) {
            (Kind::AppImage, "deb") => "This update is for the installed .deb package. This copy of Cortex Case is \
                 an AppImage. Choose the AppImage update.".into(),
            (Kind::Deb, "AppImage") => "This update is for the AppImage. This copy of Cortex Case was installed as \
                 a .deb package. Choose the .deb update.".into(),
            _ => NOT_OURS.to_string(),
        });
    }
    let update = numbers(&signed.version).ok_or(NOT_OURS)?;
    let installed = numbers(current).ok_or("Could not read the version of this app. Nothing was changed.")?;
    if same_version {
        return (update == installed)
            .then_some(())
            .ok_or_else(|| "The package must match this exact desktop version.".into());
    }
    if update == installed {
        return Err(format!("Version {current} is already installed. Choose a newer release."));
    }
    if update < installed {
        return Err(format!(
            "This file holds version {}, which is older than the installed version {current}. Choose a newer release.",
            signed.version
        ));
    }
    Ok(())
}
