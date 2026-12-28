//! The system's own file picker on Linux and Windows. The Mac's is in `local.rs`.
use std::path::PathBuf;
use tauri::WebviewWindow;

const FAILED: &str = "Could not open the file picker.";
const TITLE: &str = "Choose the signed Cortex Case update";

#[cfg(target_os = "linux")]
pub(super) fn choose(window: &WebviewWindow, extension: &str) -> Result<Option<PathBuf>, String> {
    use gtk::prelude::*;
    let (send, receive) = std::sync::mpsc::channel();
    let pattern = format!("*.{extension}");
    let owner = window.clone();
    // GTK may only be used from the app's main thread. The dialog keeps the rest of the app responsive.
    window
        .run_on_main_thread(move || {
            let dialog = gtk::FileChooserNative::new(
                Some(TITLE),
                owner.gtk_window().ok().as_ref(),
                gtk::FileChooserAction::Open,
                Some("Choose"),
                Some("Cancel"),
            );
            let filter = gtk::FileFilter::new();
            filter.set_name(Some("Cortex Case updates"));
            filter.add_pattern(&pattern);
            dialog.add_filter(filter);
            let chosen = (dialog.run() == gtk::ResponseType::Accept).then(|| dialog.filename());
            dialog.destroy();
            let _ = send.send(chosen);
        })
        .map_err(|_| FAILED)?;
    match receive.recv().map_err(|_| FAILED)? {
        None => Ok(None),
        Some(path) => path.map(Some).ok_or_else(|| FAILED.into()),
    }
}

#[cfg(windows)]
pub(super) fn choose(window: &WebviewWindow, extension: &str) -> Result<Option<PathBuf>, String> {
    use std::os::windows::ffi::OsStringExt;
    use windows_sys::Win32::UI::Controls::Dialogs::{
        CommDlgExtendedError, GetOpenFileNameW, OFN_EXPLORER, OFN_FILEMUSTEXIST, OFN_HIDEREADONLY, OFN_NOCHANGEDIR,
        OPENFILENAMEW,
    };
    let wide = |text: &str| text.encode_utf16().chain([0]).collect::<Vec<u16>>();
    let title = wide(TITLE);
    // Pairs of name and pattern; the list ends with an empty name.
    let filter = wide(&format!("Cortex Case updates\0*.{extension}\0"));
    let mut path = vec![0u16; 32_768];
    // SAFETY: an all-zero OPENFILENAMEW is valid, and every pointer set here outlives the call.
    let chosen = unsafe {
        let mut dialog: OPENFILENAMEW = std::mem::zeroed();
        dialog.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
        dialog.hwndOwner = window.hwnd().map(|handle| handle.0 as _).unwrap_or(std::ptr::null_mut());
        dialog.lpstrFilter = filter.as_ptr();
        dialog.lpstrFile = path.as_mut_ptr();
        dialog.nMaxFile = path.len() as u32;
        dialog.lpstrTitle = title.as_ptr();
        dialog.Flags = OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_HIDEREADONLY | OFN_NOCHANGEDIR;
        GetOpenFileNameW(&mut dialog) != 0
    };
    if !chosen {
        // SAFETY: takes no arguments; zero means the person cancelled.
        return if unsafe { CommDlgExtendedError() } == 0 { Ok(None) } else { Err(FAILED.into()) };
    }
    let end = path.iter().position(|unit| *unit == 0).unwrap_or(path.len());
    Ok(Some(PathBuf::from(std::ffi::OsString::from_wide(&path[..end]))))
}
