//! The windows that show another computer's workspace. They have no desktop commands, keep no cookies after they close,
//! and stay on their own address (`links.rs`). What such a page opens in a window of its own closes with the window it
//! came from.

use super::Network;
use crate::links::{self, Place, Workspace};
use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

const PREFIX: &str = "shared-";

/// The computer's id has no dash. Its other windows add "-1", and theirs "-1-2", so a label says where it came from.
pub fn label(id: &str) -> String {
    format!("{PREFIX}{id}")
}

pub fn find(app: &AppHandle, id: &str) -> Option<WebviewWindow> {
    app.get_webview_window(&label(id))
}

pub fn show(app: &AppHandle, id: &str, name: &str, port: u16) -> Result<(), String> {
    let home = Url::parse(&format!("http://127.0.0.1:{port}/")).map_err(|e| e.to_string())?;
    let label = label(id);
    let builder = WebviewWindowBuilder::new(app, &label, WebviewUrl::External(home.clone()))
        .title(format!("{name} · Cortex Case"))
        .inner_size(1280.0, 840.0)
        .min_inner_size(760.0, 540.0);
    let place = Place { app: app.clone(), label, workspace: Workspace::Shared { home, name: name.into() } };
    links::with_rules(links::as_shared(builder), place).build().map_err(|e| e.to_string())?;
    Ok(())
}

fn came_from(label: &str, parent: &str) -> bool {
    label.strip_prefix(parent).is_some_and(|rest| rest.starts_with('-'))
}

/// Any window was closed. If it was one of these, those it opened close too, and with the first one the tunnel ends.
pub fn closed(app: &AppHandle, label: &str) {
    let Some(id) = label.strip_prefix(PREFIX) else { return };
    if let Some(network) = app.try_state::<Network>() {
        network.connect.close(id); // Does nothing for the label of a later window.
    }
    close_where(app, |other| came_from(other, label));
}

/// With the main window, as the other extra windows do.
pub fn close_all(app: &AppHandle) {
    close_where(app, |label| label.starts_with(PREFIX));
}

fn close_where(app: &AppHandle, which: impl Fn(&str) -> bool) {
    for (label, window) in app.webview_windows() {
        if which(&label) {
            let _ = window.close();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_belongs_to_the_one_it_came_from() {
        let first = label("a1b2");
        assert_eq!(links::root(&first), "shared-a1b2");
        assert_eq!(links::root("shared-a1b2-1-22"), "shared-a1b2");
        assert!(came_from("shared-a1b2-1", &first) && came_from("shared-a1b2-1-22", "shared-a1b2-1"));
        assert!(!came_from("shared-a1b2-12", "shared-a1b2-1") && !came_from("shared-a1b2c", &first) && !came_from(&first, &first));
    }
}
