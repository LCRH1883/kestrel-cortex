# Cortex Case on Windows

How to build and check the Windows desktop app. **It has not been tried on a real Windows computer yet.** Do that
before anyone keeps real cases in it.

## What the computer needs

- 64-bit Windows 10 or 11 on an Intel or AMD processor.
- WebView2, which shows the window. Windows 11 has it; the installer downloads it when it is missing.
- Recommended: LibreOffice, which turns Word files into PDF pages.

The installer is for the signed-in person and needs no administrator. It is not signed, so Windows warns about an
unknown publisher.

| What | Where |
|---|---|
| The app | `%LOCALAPPDATA%\Cortex Case` |
| Cases, evidence and the database | `%LOCALAPPDATA%\Cortex Case Data` |
| Saved AI keys | Windows Credential Manager. Other programs of the signed-in person can read them. |

Data stays out of `%APPDATA%` because company networks may copy that folder between computers. Uninstalling the app
leaves the data folder.

## Build

Docker does the work, on a Mac or on Linux. No Windows computer or Microsoft SDK is needed.

```bash
scripts/build-windows-desktop.sh                  # dist/windows/Cortex Case_<version>_x64-setup.exe
scripts/build-windows-desktop.sh --runtime-only   # only gather the app's files in dist/windows/runtime/
```

Set `TAURI_UPDATER_PUBKEY` to the public publisher key for a release; without it the app cannot check signed update
files. `CORTEX_BUILD_CPUS` sets how many processors the build uses (4).

Everything taken from outside is listed with its sha256 in `build/legal/windows/`, and a download that does not match
is refused. PostgreSQL's Windows files have no published checksum; the listed one is from the first download. After a
Python dependency changes, refresh `requirements.lock` with the command at its top.

The build stops if a program in the app needs a library that is neither in the app nor in Windows, or if a path is too
long for Windows. To repeat that check: `python3 -I scripts/stage_windows_runtime.py check dist/windows/runtime`.

## Check without a Windows computer

```bash
scripts/check-windows-desktop.sh                  # after a build; uses dist/windows/runtime
```

This runs the app's own Python, PostgreSQL and OCR tools under Wine in Docker, with made-up data, for a person called
*Zoë 서울*. It makes the database, starts the local server and the background worker, reads a scanned page, stores,
moves and erases evidence files, makes a backup and restores it, and checks that nothing keeps running. It does not
open the app's window and does not replace a real Windows computer.

PostgreSQL and the OCR tools cannot open folders with letters outside the computer's own language. The app gives them
the short name Windows keeps for such a folder (`src-tauri/src/plain_path.rs`). A drive can be set to keep no short
names; the app then says why it cannot make the database.

## Before giving the app to other people

- Try the installer, an update and an uninstall on a real computer, for an ordinary person and for an administrator,
  and with a Windows user name that has non-English letters.
- The app includes Microsoft's C++ libraries and Intel's `libiomp5md.dll` (needed to transcribe recordings). They may be
  passed on, but they are not free software. Decide whether that is acceptable beside the AGPL, or leave them out.
- Offer the source of the GPL and LGPL tools from MSYS2 (Ghostscript, Tesseract's libraries and others). Their licence
  texts are already in the app.
- Consider a code-signing certificate, which removes the warning about the publisher.
