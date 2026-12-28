//! Rehearse the signed macOS swap against a disposable application bundle.
//! With a disposable PROFILE directory, the swap also runs through the
//! replacement journal: the previous bundle is retained, recovery keeps it
//! pending preflight, and confirmation as the new version removes it.
#[cfg(target_os = "macos")]
#[allow(dead_code)]
#[path = "../src/desktop_updates/journal.rs"]
mod journal;
#[cfg(target_os = "macos")]
#[path = "../src/desktop_updates/offline_package.rs"]
mod offline_package;

#[cfg(target_os = "macos")]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    use std::{env, fs, path::PathBuf, process::Command};
    use tauri_plugin_updater::UpdaterExt;

    let args: Vec<PathBuf> = env::args_os().skip(1).map(PathBuf::from).collect();
    let (target, package, key, profile) = match args.as_slice() {
        [target, package, key] => (target, package, key, None),
        [target, package, key, profile] => (target, package, key, Some(profile)),
        _ => return Err(
            "Usage: signed_desktop_swap TEMP_OLD_APP SIGNED_CORTEXMAC PUBLIC_KEY [TEMP_PROFILE]"
                .into(),
        ),
    };

    // Refuse installed apps and symlink aliases. The bundle must live inside
    // its own rehearsal directory under the system temp directory.
    if !target.symlink_metadata()?.is_dir() {
        return Err("The disposable app must be a directory".into());
    }
    let system_temp = Command::new("/usr/bin/getconf")
        .arg("DARWIN_USER_TEMP_DIR")
        .output()?;
    if !system_temp.status.success() {
        return Err("Cannot locate the macOS user temporary directory".into());
    }
    let temp = PathBuf::from(std::str::from_utf8(&system_temp.stdout)?.trim()).canonicalize()?;
    let target = target.canonicalize()?;
    if target.extension().is_none_or(|ext| ext != "app")
        || target.strip_prefix(&temp).is_err()
        || target.parent().is_none_or(|parent| parent == temp)
    {
        return Err("Use a disposable .app in a child of the system temp directory".into());
    }
    let executable = target.join("Contents/MacOS/cortex-case");
    if executable.canonicalize()? != executable {
        return Err("The disposable app executable must be inside its bundle".into());
    }
    let version = Command::new("/usr/bin/plutil")
        .args(["-extract", "CFBundleShortVersionString", "raw"])
        .arg(target.join("Contents/Info.plist"))
        .output()?;
    if !version.status.success() {
        return Err("Cannot read the previous application's version".into());
    }
    let mut context = tauri::generate_context!();
    context.config_mut().app.windows.clear();
    context.package_info_mut().version = std::str::from_utf8(&version.stdout)?.trim().parse()?;
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .build(context)?;
    let builder = app
        .handle()
        .updater_builder()
        .executable_path(executable)
        .pubkey(fs::read_to_string(key)?.trim());
    let (update, bytes) =
        offline_package::verify(builder, package, false, |error| error.to_string())?;
    let Some(profile) = profile else {
        update.install(bytes)?;
        println!(
            "Installed signed Cortex Case {} into {}",
            update.version,
            target.display()
        );
        return Ok(());
    };
    let profile = profile.canonicalize()?;
    if profile.strip_prefix(&temp).is_err() || profile == temp {
        return Err("Use a disposable profile in a child of the system temp directory".into());
    }
    let from = journal::bundle_version(&target).ok_or("Cannot read the previous version")?;
    let journal = journal::Journal::new(&profile);
    let record = journal.retain(&target, &from, &update.version, journal::ditto)?;
    update.install(bytes)?;
    let recovery = journal.recover(journal::ditto)?;
    if recovery != journal::Recovery::AwaitingPreflight(record.retained.clone())
        || journal::bundle_version(&record.retained).as_deref() != Some(from.as_str())
        || journal.confirm(&from)?
    {
        return Err(format!("The previous bundle was not retained: {recovery:?}").into());
    }
    if !journal.confirm(&update.version)? || record.retained.exists() {
        return Err("Confirmation did not remove the retained bundle".into());
    }
    println!(
        "Installed signed Cortex Case {} into {}",
        update.version,
        target.display()
    );
    Ok(())
}

#[cfg(not(target_os = "macos"))]
fn main() {
    eprintln!("The signed desktop swap rehearsal requires macOS.");
    std::process::exit(1);
}
