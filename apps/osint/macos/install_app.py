"""Build the native app and atomically publish it in the user's Applications folder."""

import ctypes
import os
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import tempfile

NAME = "Kestrel Cortex OSINT"
IDENTIFIER = "com.kestrelcortex.osint"
HERE = Path(__file__).resolve().parent


def make_icon(stage, destination):
    svg = HERE.parent / "web" / "public" / "favicon.svg"
    original = stage / "original.png"
    iconset = stage / "workspace.iconset"
    iconset.mkdir()
    subprocess.run(["/usr/bin/sips", "-s", "format", "png", "-Z", "1024", svg, "--out", original],
                   check=True, stdout=subprocess.DEVNULL)
    for points in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ""), (2, "@2x")):
            pixels = str(points * scale)
            target = iconset / f"icon_{points}x{points}{suffix}.png"
            subprocess.run(["/usr/bin/sips", "-z", pixels, pixels, original, "--out", target],
                           check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["/usr/bin/iconutil", "-c", "icns", iconset, "-o", destination], check=True)


def publish(staged, destination):
    # Stage on the installation volume. A running window can finish with the old executable.
    if destination.is_symlink():
        raise SystemExit(f"Refusing to replace a linked app at {destination}.")
    flag = 0x04  # renamex_np RENAME_EXCL: a concurrent install cannot overwrite an unexpected destination
    if destination.exists():
        try:
            info = plistlib.loads((destination / "Contents" / "Info.plist").read_bytes())
        except (OSError, plistlib.InvalidFileException):
            raise SystemExit(f"Another application already occupies {destination}.")
        if info.get("CFBundleIdentifier") != IDENTIFIER:
            raise SystemExit(f"Another application already occupies {destination}.")
        flag = 0x02  # RENAME_SWAP: the previous verified OSINT bundle moves into our staging directory
    system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    if system.renamex_np(os.fsencode(staged), os.fsencode(destination), flag) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(destination))


def install(runtime):
    if not os.access(runtime / "osint", os.X_OK):
        raise SystemExit(f"Missing OSINT runtime executable in {runtime}.")
    version = (runtime / "VERSION").read_text().strip()
    apps = Path.home() / "Applications"
    apps.mkdir(exist_ok=True)
    destination = apps / (NAME + ".app")
    with tempfile.TemporaryDirectory(prefix=".osint-app-", dir=apps) as tmp:
        stage = Path(tmp)
        bundle = stage / destination.name
        contents = bundle / "Contents"
        executable = contents / "MacOS" / "kestrel-cortex-osint"
        executable.parent.mkdir(parents=True)
        resources = contents / "Resources"
        resources.mkdir()
        make_icon(stage, resources / "Workspace.icns")
        plist = {
            "CFBundleIdentifier": IDENTIFIER, "CFBundleName": NAME, "CFBundleDisplayName": NAME,
            "CFBundleExecutable": executable.name, "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": version, "CFBundleVersion": version,
            "CFBundleIconFile": "Workspace.icns", "LSMinimumSystemVersion": "13.0",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True, "NSPrincipalClass": "NSApplication",
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "KSRuntimeDirectory": str(runtime),
        }
        (contents / "Info.plist").write_bytes(plistlib.dumps(plist))
        subprocess.run(["/usr/bin/xcrun", "--sdk", "macosx", "swiftc", "-parse-as-library", "-swift-version", "5",
                        "-O", "-target", f"{platform.machine()}-apple-macosx13.0",
                        "-framework", "WebKit", "-framework", "AppKit", HERE / "main.swift",
                        HERE / "LocalRuntime.swift", HERE / "WorkspaceDownloads.swift",
                        HERE / "WorkspaceMaintenance.swift", "-framework", "LocalAuthentication", "-o", executable], check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", bundle], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", bundle], check=True)
        publish(bundle, destination)
    print(destination)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: install.sh <installed OSINT runtime directory>")
    install(Path(sys.argv[1]).resolve(strict=True))
