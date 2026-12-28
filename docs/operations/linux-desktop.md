# Cortex Case on Linux

How to install, build and check the Linux desktop app. The app holds its own database, Python and OCR tools, so none
of those have to be on the computer.

## What the computer needs

- A 64-bit Intel/AMD (`amd64`) or ARM (`arm64`) computer with a desktop.
- For the `.deb` package: Debian 12, Ubuntu 24.04 or later. It asks for WebKitGTK 4.1 (which shows the window) and
  `tzdata` (time zones); the installer adds both.
- For the AppImage: any system with glibc 2.36 or later, such as Fedora. It brings its own WebKitGTK. It opens itself
  through FUSE; most desktops have it (package `fuse3`). Graphics (EGL, OpenGL ES), sound (ALSA), fonts and time zones
  come from the computer. Any normal desktop has them; a bare server does not.
- Recommended: LibreOffice Writer, which turns Word files into PDF pages.
- To save AI keys: a passwords app that keeps a keyring, such as GNOME Keyring or KWallet. Without one, use an
  environment variable.

## Install

- **Debian and Ubuntu:** `sudo apt install "./Cortex Case_<version>_<type>.deb"`, then open **Cortex Case** from the
  applications menu.
- **Other systems:** make the `.AppImage` file executable and open it. Nothing is installed.

Your records are in `~/.local/share/cortex-case`. Removing the app leaves that folder.

## Build

Docker does the work, on a Mac or on Linux. The Mac's own staged files are not touched.

```bash
scripts/build-linux-desktop.sh arm64                 # a .deb
scripts/build-linux-desktop.sh amd64 deb,appimage    # both packages
```

The packages land in `dist/linux/<type>/`. They are not signed. Downloads and compiled parts stay in the Docker volume
`cortex-desktop-linux-<type>`, so a second build is quicker. Set `CARGO_BUILD_JOBS=4` to leave processors free.
Set `TAURI_UPDATER_PUBKEY` to the public publisher key for a release; without it the app cannot check signed update
files.

The build uses every file Git knows or would add in this folder, including changes that are not committed.

An AppImage changes the libraries it packs. `scripts/pack-linux-appimage.sh` therefore adds the database, Python and
OCR tools afterwards, and stops if any packed file differs from the staged one. The app also keeps the AppImage's
settings away from the programs it starts (`src-tauri/src/appimage_env.rs`).

## Check

```bash
scripts/check-linux-desktop.sh "dist/linux/arm64/Cortex Case_<version>_arm64.deb" debian:12-slim
scripts/check-linux-desktop.sh "dist/linux/arm64/Cortex Case_<version>_aarch64.AppImage" fedora:latest
```

Each run starts from a clean system in Docker with an empty data folder and made-up data. It creates the owner account
and a case, reads a scanned page in English and Korean, saves and removes a made-up AI key in the keyring, closes the
app, checks that nothing is left running, and starts it again. It contacts no AI provider. A picture of the first
window is saved in `check/` beside the package, and errors in the app's logs are listed at the end.

On an Apple silicon Mac, Docker emulates `amd64`. There the check leaves out the AI key and says so, and an `amd64`
AppImage does not start at all. Check both on an Intel or AMD computer.

The check uses a virtual X11 screen. It does not cover Wayland, real graphics drivers, printing, or opening documents in
LibreOffice; try those on a real computer before a release.
