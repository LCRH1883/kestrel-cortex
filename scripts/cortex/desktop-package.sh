#!/usr/bin/env bash
# Create both a first-install DMG and a detached, version-bound local update.
set -euo pipefail
umask 077
app=$1
out=$2
keys=$3
here=$(cd "$(dirname "$0")" && pwd)
tauri="$here/../../apps/legal/desktop/node_modules/.bin/tauri"
version=$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")
[[ "$version" == "$(cat "$here/../../apps/legal/VERSION")" && -s "$keys/desktop.key" ]]
mkdir -p "$out"
out=$(cd "$out" && pwd)
archive="$out/CORTEX-CASE-$version.app.tar.gz"
single="$out/CORTEX-CASE-$version.cortexmac"
dmg="$out/Cortex-Case-$version-$(uname -m).dmg"
[[ ! -e "$single" && ! -e "$archive" && ! -e "$archive.sig" && ! -e "$dmg" ]] || { echo 'Release files already exist. Use an empty output directory.'; exit 1; }
stage=$(mktemp -d)
stage=$(cd "$stage" && pwd -P)
discard_stage() {
  # The update self-check launches the temporary app. Drop only its registration.
  local lsregister=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
  if [[ -x "$lsregister" && -d "$stage/dmg/Cortex Case.app" ]]; then
    "$lsregister" -u "$stage/dmg/Cortex Case.app" >/dev/null 2>&1 || true
  fi
  rm -rf "$stage"
}
trap discard_stage EXIT
mkdir "$stage/dmg"
ditto "$app" "$stage/dmg/Cortex Case.app"
app="$stage/dmg/Cortex Case.app"
if [[ -n "${CORTEX_SIGN_ID:-}" ]]; then
  codesign --force --timestamp --options runtime --sign "$CORTEX_SIGN_ID" "$app"
fi
codesign --verify --deep --strict "$app"
if [[ -n "${CORTEX_NOTARY_PROFILE:-}" ]]; then
  ditto -c -k --keepParent "$app" "$stage/submission.zip"
  xcrun notarytool submit "$stage/submission.zip" --keychain-profile "$CORTEX_NOTARY_PROFILE" --wait
  xcrun stapler staple "$app"
  xcrun stapler validate "$app"
fi
echo "Creating signed update for $version"
COPYFILE_DISABLE=1 tar -C "$stage/dmg" -cf - 'Cortex Case.app' |gzip -1 >"$stage/$(basename "$archive")"
file="$stage/$(basename "$archive")"
"$tauri" signer sign -f "$keys/desktop.key" --app-version "$version" --password "" "$file" >/dev/null
"$app/Contents/MacOS/cortex-case" --check-update-package "$file"
packed="$stage/$(basename "$single")"
python3 - "$file" "$packed" <<'PYTHON'
from pathlib import Path
import shutil, sys
sig = Path(sys.argv[1] + ".sig").read_bytes()
with open(sys.argv[1], "rb") as src, open(sys.argv[2], "xb") as dst:
    shutil.copyfileobj(src, dst, 1024**2)
    dst.write(sig)
    dst.write(len(sig).to_bytes(4, "big"))
PYTHON
"$app/Contents/MacOS/cortex-case" --check-update-package "$packed"
ln -s /Applications "$stage/dmg/Applications"
hdiutil create -volname 'Cortex Case' -srcfolder "$stage/dmg" -format UDZO -imagekey zlib-level=1 "$stage/install.dmg"
if [[ -n "${CORTEX_SIGN_ID:-}" ]]; then
  codesign --timestamp --sign "$CORTEX_SIGN_ID" "$stage/install.dmg"
fi
if [[ -n "${CORTEX_NOTARY_PROFILE:-}" ]]; then
  xcrun notarytool submit "$stage/install.dmg" --keychain-profile "$CORTEX_NOTARY_PROFILE" --wait
  xcrun stapler staple "$stage/install.dmg"
  xcrun stapler validate "$stage/install.dmg"
fi
hdiutil verify "$stage/install.dmg"
mv "$packed" "$single"
mv "$file" "$archive"
mv "$file.sig" "$archive.sig"
mv "$stage/install.dmg" "$dmg"
echo "Installer and verified update saved in $out"
