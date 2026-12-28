#!/usr/bin/env bash
# Put the staged database, Python and tools into the AppImage folder that Tauri made, and pack it as one file.
# Run by scripts/build-linux-desktop.sh inside the toolchain of build/legal/Dockerfile.desktop-linux:
#
#   scripts/pack-linux-appimage.sh <folder with *.AppDir and *.AppImage> <staged resources>
#
# Tauri's own packing tool rewrites and strips every library it finds, and mixes the libraries of the bundled programs
# with those of the window. So Tauri packs the window alone, and the rest is added here unchanged and then compared.
set -euo pipefail

FOLDER="$1"
RESOURCES="$2"
RUNTIME="${LDAI_RUNTIME_FILE:?}" # the small program that opens the AppImage; the toolchain has a fixed version
APPDIR="$(echo "$FOLDER"/*.AppDir)"
PACKAGE="$(echo "$FOLDER"/*.AppImage)"
[ -d "$APPDIR" ] && [ -f "$PACKAGE" ] || { echo "Expected one AppImage and its folder in $FOLDER" >&2; exit 1; }
NAME="$(basename "$APPDIR" .AppDir)"

rm -rf "$APPDIR/usr/lib/$NAME" "$PACKAGE" "$FOLDER/files" "$FOLDER/check"
cp -a "$RESOURCES" "$APPDIR/usr/lib/$NAME"
mksquashfs "$APPDIR" "$FOLDER/files" -root-owned -noappend -comp zstd -quiet -no-progress
cat "$RUNTIME" "$FOLDER/files" > "$PACKAGE"
chmod 755 "$PACKAGE"

echo "==> Comparing the packed files with the staged ones..."
unsquashfs -quiet -no-progress -offset "$(stat -c %s "$RUNTIME")" -d "$FOLDER/check" "$PACKAGE" "usr/lib/$NAME"
diff -r --no-dereference "$RESOURCES" "$FOLDER/check/usr/lib/$NAME"
listing() { (cd "$1" && find . -printf '%P %m %l\n' | sort); }
diff <(listing "$RESOURCES") <(listing "$FOLDER/check/usr/lib/$NAME")
echo "    $(find "$FOLDER/check" -type f | wc -l) files are unchanged"
rm -rf "$FOLDER/files" "$FOLDER/check"
