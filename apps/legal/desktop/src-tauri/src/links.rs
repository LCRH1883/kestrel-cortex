//! Where a link goes, in every window that shows the workspace: the main one, pop-outs and another computer's. A page
//! of the workspace opens in a window of its own; an outside address goes to the system's browser and the window stays
//! where it is; anything else goes nowhere. New windows are named in no capability, so they have no desktop commands.

use crate::{browser, downloads};
use std::collections::HashMap;
use std::net::IpAddr;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};
use tauri::webview::{DownloadEvent, NewWindowFeatures, NewWindowResponse, PageLoadEvent};
use tauri::{AppHandle, Manager, Url, Webview, WebviewUrl, WebviewWindowBuilder, Wry};

/// This app's own later windows. Another computer's are `shared-…`, see `network/window.rs`.
const PAGE: &str = "page-";
/// A page may open windows, or the browser, without being asked to, so there is an end to it.
const MOST_WINDOWS: usize = 20;
const MOST_ADDRESSES: usize = 5;
const WHILE: Duration = Duration::from_secs(10);
/// Windows takes about this much.
const LONGEST_ADDRESS: usize = 2000;

/// Navigating away is refused without knowing whether the page or a frame in it asked; frames show other people's
/// files. So a click is followed from here instead: this runs in the page itself only, and never in a sandboxed one.
/// A link that asks for a new window gets there without help, except on a Mac, where the refusal comes first.
const FOLLOW_CLICKS: &str = r#"window.addEventListener("click", (event) => {
  const from = event.composedPath()[0];
  const link = from instanceof Element ? from.closest("a[href]") : null;
  if (!(link instanceof HTMLAnchorElement) || link.isContentEditable) return;
  const { href, protocol, origin, target } = link;
  if (!/^https?:$/.test(protocol) || origin === location.origin || (target === "_blank" && !NEW_WINDOWS_REFUSED)) return;
  setTimeout(() => { if (!event.defaultPrevented) window.open(href, "_blank", "noopener"); });
}, true);"#;

/// Tells the web app that this window has no desktop commands.
const NO_COMMANDS: &str = "window.__CORTEX_NO_COMMANDS__ = true;";

pub type Builder<'a> = WebviewWindowBuilder<'a, Wry, AppHandle>;

#[derive(Clone)]
pub enum Workspace {
    /// This app's own server, wherever it runs now.
    Own,
    /// Another computer's, by the address of the tunnel to it.
    Shared { home: Url, name: String },
}

/// One window, as its rules need it.
#[derive(Clone)]
pub struct Place {
    pub app: AppHandle,
    pub label: String,
    pub workspace: Workspace,
}

impl Place {
    fn home(&self) -> Option<Url> {
        match &self.workspace {
            Workspace::Own => crate::server_url(&self.app),
            Workspace::Shared { home, .. } => Some(home.clone()),
        }
    }

    /// Windows that count together.
    fn family(&self) -> &str {
        match self.workspace {
            Workspace::Own => PAGE,
            Workspace::Shared { .. } => root(&self.label),
        }
    }

    fn next_label(&self) -> String {
        static NEXT: AtomicU64 = AtomicU64::new(1);
        let number = NEXT.fetch_add(1, Ordering::Relaxed);
        match self.workspace {
            Workspace::Own => format!("{PAGE}{number}"),
            Workspace::Shared { .. } => format!("{}-{number}", self.label),
        }
    }

    fn title(&self, page: &str) -> String {
        match &self.workspace {
            Workspace::Own if page.is_empty() => "Cortex Case".into(),
            Workspace::Own => page.into(),
            Workspace::Shared { name, .. } if page.is_empty() => format!("{name} · Cortex Case"),
            Workspace::Shared { name, .. } => format!("{page} · {name}"),
        }
    }
}

/// The rules for one window. Use it on every window that shows the workspace.
pub fn with_rules(builder: Builder<'_>, place: Place) -> Builder<'_> {
    let main = place.label == "main";
    let builder = if main { builder } else { builder.initialization_script(NO_COMMANDS) };
    let (going, opening) = (place.clone(), place.clone());
    let builder = builder
        .initialization_script(FOLLOW_CLICKS.replace("NEW_WINDOWS_REFUSED", if cfg!(target_os = "macos") { "true" } else { "false" }))
        .on_navigation(move |to| to.scheme() == "about" || (main && is_splash(to)) || going.home().is_some_and(|home| is_own(&home, to)))
        .on_new_window(move |url, features| new_window(&opening, &url, features));
    // On Linux the app's own windows share one download handler, the main window's; a second would save each file twice.
    if cfg!(target_os = "linux") && !main && matches!(place.workspace, Workspace::Own) {
        return builder;
    }
    builder.on_download(move |page, event| download(&place.app, &page, event))
}

/// The app's own start and recovery screen, as each system addresses it.
fn is_splash(to: &Url) -> bool {
    to.scheme() == "tauri" || (matches!(to.scheme(), "http" | "https") && to.host_str() == Some("tauri.localhost"))
}

fn is_own(home: &Url, to: &Url) -> bool {
    to.origin() == home.origin()
}

#[derive(Debug, PartialEq)]
enum Goes {
    Window,
    Browser,
    Nowhere,
}

fn goes(home: Option<&Url>, to: &Url) -> Goes {
    if home.is_some_and(|home| is_own(home, to)) {
        Goes::Window
    } else if is_outside(to) {
        Goes::Browser
    } else {
        Goes::Nowhere
    }
}

/// A web address on another computer, with no name or password in it.
fn is_outside(to: &Url) -> bool {
    let Some(host) = to.host_str() else { return false };
    let host = host.trim_end_matches('.').trim_start_matches('[').trim_end_matches(']');
    let here = match host.parse::<IpAddr>().map(|ip| ip.to_canonical()) {
        Ok(ip) => ip.is_loopback() || ip.is_unspecified(),
        Err(_) => host.is_empty() || host == "localhost" || host.ends_with(".localhost"),
    };
    matches!(to.scheme(), "http" | "https")
        && !here
        && to.username().is_empty()
        && to.password().is_none()
        && to.as_str().len() <= LONGEST_ADDRESS
}

fn new_window(from: &Place, url: &Url, features: NewWindowFeatures) -> NewWindowResponse<Wry> {
    match goes(from.home().as_ref(), url) {
        Goes::Window => return open_window(from, url, features),
        Goes::Browser if may_open(from.family(), Instant::now()) => browser::open(&from.app, url),
        _ => {}
    }
    NewWindowResponse::Deny
}

fn may_open(family: &str, now: Instant) -> bool {
    static OPENED: Mutex<Option<HashMap<String, Vec<Instant>>>> = Mutex::new(None);
    let mut all = lock(&OPENED);
    let opened = all.get_or_insert_default().entry(family.to_string()).or_default();
    opened.retain(|then| now.saturating_duration_since(*then) < WHILE);
    if opened.len() >= MOST_ADDRESSES {
        return false;
    }
    opened.push(now);
    true
}

fn open_window(from: &Place, url: &Url, features: NewWindowFeatures) -> NewWindowResponse<Wry> {
    let family = from.family();
    let same = |label: &str| if family == PAGE { label.starts_with(PAGE) } else { root(label) == family };
    if from.app.webview_windows().keys().filter(|label| same(label)).count() >= MOST_WINDOWS {
        return NewWindowResponse::Deny;
    }
    let place = Place { label: from.next_label(), ..from.clone() };
    let size = features.size().map_or((1000.0, 760.0), |s| (s.width.clamp(420.0, 1600.0), s.height.clamp(360.0, 1400.0)));
    let titled = place.clone();
    // On a Mac a window made from another one's `features` speaks to the app under the other one's name, so with the main
    // window's commands. One opened from there is made afresh instead; it has the same session, and no opener.
    let afresh = from.label == "main";
    if afresh && url.scheme() == "blob" {
        return NewWindowResponse::Deny; // Known only to the window that made it.
    }
    let first = if afresh { url.clone() } else { Url::parse("about:blank").expect("a valid address") };
    let mut builder = WebviewWindowBuilder::new(&from.app, &place.label, WebviewUrl::External(first))
        .title(place.title(""))
        .inner_size(size.0, size.1)
        .min_inner_size(420.0, 360.0)
        .on_page_load(|window, page| {
            if page.event() == PageLoadEvent::Started && page.url().as_str() != "about:blank" {
                no_longer_empty(window.label());
            }
        })
        .on_document_title_changed(move |window, title| {
            let _ = window.set_title(&titled.title(&crate::clean_name(&title)));
        });
    if !afresh {
        // The web view itself then loads the address, in the session it takes over from the other window.
        builder = builder.window_features(features);
    }
    if let Workspace::Shared { .. } = place.workspace {
        builder = as_shared(builder);
    }
    lock(&EMPTY).push(Empty { label: place.label.clone(), opener: from.label.clone(), url: url.clone() });
    match with_rules(builder, place.clone()).build() {
        Ok(window) if !afresh => NewWindowResponse::Create { window },
        Ok(_) => NewWindowResponse::Deny,
        Err(_) => {
            no_longer_empty(&place.label);
            NewWindowResponse::Deny
        }
    }
}

/// What every window of another computer has. Incognito is needed on each: Windows and Linux would otherwise give a new
/// window the main window's session or settings; a Mac takes the session from the window it came from.
pub fn as_shared(builder: Builder<'_>) -> Builder<'_> {
    builder.incognito(true).initialization_script("window.__CORTEX_SHARED__ = true;")
}

/// A new window that has shown nothing yet. If it turns out to fetch a file it never will.
#[derive(Clone)]
struct Empty {
    label: String,
    opener: String,
    url: Url,
}

static EMPTY: Mutex<Vec<Empty>> = Mutex::new(Vec::new());

fn no_longer_empty(label: &str) {
    lock(&EMPTY).retain(|window| window.label != label);
}

fn download(app: &AppHandle, page: &Webview, event: DownloadEvent<'_>) -> bool {
    let (url, finished) = match &event {
        DownloadEvent::Requested { url, .. } => (url.clone(), false),
        DownloadEvent::Finished { url, .. } => (url.clone(), true),
        _ => return downloads::handle(page, event),
    };
    // Linux names the window that opened it.
    let is_it = |window: &&Empty| window.label == page.label() || (cfg!(target_os = "linux") && window.url == url);
    let empty = lock(&EMPTY).iter().find(is_it).cloned();
    let Some(empty) = empty else { return downloads::handle(page, event) };
    // The window it came from hears of the file, and the empty one goes.
    let opener = app.get_webview_window(&empty.opener);
    let allowed = downloads::handle(opener.as_ref().map_or(page, |window| window.as_ref()), event);
    if finished || !allowed {
        let app = app.clone();
        // Not from inside the web view's own call.
        tauri::async_runtime::spawn(async move { app.get_webview_window(&empty.label).map(|window| window.close()) });
    }
    allowed
}

/// The label of the first window of another computer: "shared-a1b2" for "shared-a1b2-1-3".
pub fn root(label: &str) -> &str {
    label.match_indices('-').nth(1).map_or(label, |(end, _)| &label[..end])
}

/// A window was closed.
pub fn closed(label: &str) {
    no_longer_empty(label);
}

/// This app's own later windows, with the main window or when the data they show was replaced.
pub fn close_all(app: &AppHandle) {
    for (label, window) in app.webview_windows() {
        if label.starts_with(PAGE) {
            let _ = window.close();
        }
    }
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(text: &str) -> Url {
        text.parse().unwrap()
    }

    #[test]
    fn a_link_opens_a_window_the_browser_or_nothing() {
        let home = url("http://127.0.0.1:4200/");
        let to = |text: &str| goes(Some(&home), &url(text));
        for own in ["http://127.0.0.1:4200/c/C1/evidence/EV-1?from=w", "blob:http://127.0.0.1:4200/0b5e"] {
            assert_eq!(to(own), Goes::Window, "{own}");
        }
        for outside in ["https://www.canlii.org/en/#search/text=a%20b", "http://example.com:8080/", "https://192.168.1.4/", "https://[2001:db8::1]/"] {
            assert_eq!(to(outside), Goes::Browser, "{outside}");
        }
        for neither in [
            "http://127.0.0.1:4201/", "http://localhost:4200/", "https://localhost./", "http://a.localhost/", "http://127.9.9.9/",
            "http://2130706433/", "http://0x7f.1/", "http://0.0.0.0:4200/", "http://[::1]/", "http://[::]/", "http://[::ffff:127.0.0.1]/",
            "http://127.0.0.1:4200@example.com/", "https://user:secret@example.com/", "https://:secret@example.com/",
            "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "about:blank", "mailto:a@example.com", "ssh://example.com/",
            "tauri://localhost/", "http://tauri.localhost/", "blob:https://example.com/0b5e", "x-apple.systempreferences:y",
        ] {
            assert_eq!(to(neither), Goes::Nowhere, "{neither}");
        }
        assert_eq!(to(&format!("https://example.com/{}", "a".repeat(LONGEST_ADDRESS))), Goes::Nowhere);
        assert_eq!(goes(None, &url("http://127.0.0.1:4200/")), Goes::Nowhere, "no server is running");
    }

    #[test]
    fn a_handed_over_address_has_nothing_a_program_could_misread() {
        for text in ["https://example.com/a\"b c`d<e>?q=\"x y\"#\"f g`", "https://example.com/\n--flag\t\"", " https://example.com/\\\"&calc "] {
            let out = url(text);
            assert!(is_outside(&out) && out.as_str().starts_with("https://example.com/"));
            assert!(!out.as_str().contains(|c: char| c == '"' || c == '<' || c == '>' || c == '`' || c == '\\' || c.is_whitespace() || c.is_control()), "{out}");
        }
    }

    #[test]
    fn the_browser_is_not_flooded() {
        let start = Instant::now();
        assert!((0..MOST_ADDRESSES).all(|_| may_open("test-a", start)));
        assert!(!may_open("test-a", start) && may_open("test-b", start));
        assert!(!may_open("test-a", start + WHILE / 2));
        assert!(may_open("test-a", start + WHILE));
    }

    #[test]
    fn the_splash_screen_is_known_on_every_system() {
        for splash in [crate::SPLASH, "tauri://localhost", "http://tauri.localhost/index.html", "https://tauri.localhost/"] {
            assert!(is_splash(&url(splash)), "{splash}");
        }
        for other in ["https://example.com/", "http://tauri.localhost.example.com/", "http://127.0.0.1/", "file:///index.html"] {
            assert!(!is_splash(&url(other)), "{other}");
        }
    }

    #[test]
    fn no_capability_names_a_window_without_commands() {
        for file in std::fs::read_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/capabilities")).unwrap() {
            let text = std::fs::read_to_string(file.unwrap().path()).unwrap();
            let capability: serde_json::Value = serde_json::from_str(&text).unwrap();
            assert!(capability.get("webviews").is_none());
            for window in capability["windows"].as_array().unwrap() {
                let name = window.as_str().unwrap();
                assert!(["main", "desktop-updates", "paired-updates"].contains(&name), "{name}");
            }
        }
    }
}
