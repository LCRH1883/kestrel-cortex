//! How this copy of the app was installed, which decides the update file it takes and how that file is applied.
use tauri::utils::{config::BundleType, platform::bundle_type};
use tauri::AppHandle;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Kind {
    Mac,
    /// The per-user Windows installer.
    Windows,
    /// One file the person keeps where they like.
    AppImage,
    /// A Debian or Ubuntu package. Its files belong to the administrator.
    Deb,
}

impl Kind {
    /// The name the bundled window and Settings use to pick their wording.
    pub fn name(self) -> &'static str {
        match self {
            Self::Mac => "mac",
            Self::Windows => "windows",
            Self::AppImage => "appimage",
            Self::Deb => "deb",
        }
    }

    pub fn os(self) -> &'static str {
        match self {
            Self::Mac => "darwin",
            Self::Windows => "windows",
            Self::AppImage | Self::Deb => "linux",
        }
    }

    /// The ending of the program or package inside the update.
    pub fn artifact(self) -> &'static str {
        match self {
            Self::Mac => "app.tar.gz",
            Self::Windows => "exe",
            Self::AppImage => "AppImage",
            Self::Deb => "deb",
        }
    }

    /// The ending of the update file the person chooses.
    pub fn extension(self) -> &'static str {
        match self {
            Self::Mac => "cortexmac",
            Self::Windows => "cortexwin",
            Self::AppImage | Self::Deb => "cortexlinux",
        }
    }
}

/// None for a copy that no package installed, such as a development build: there is nothing to replace.
pub fn kind(app: &AppHandle) -> Option<Kind> {
    if cfg!(target_os = "macos") {
        return Some(Kind::Mac);
    }
    #[cfg(target_os = "linux")]
    if tauri::Manager::env(app).appimage.is_some() {
        return Some(Kind::AppImage);
    }
    let _ = app;
    match bundle_type()? {
        BundleType::Deb => Some(Kind::Deb),
        BundleType::Nsis => Some(Kind::Windows),
        _ => None,
    }
}
