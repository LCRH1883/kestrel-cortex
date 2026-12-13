#!/bin/bash
# Install local operator controls. Never update a production installation from this script.
set -euo pipefail
umask 077
cd "$(git rev-parse --show-toplevel)"
# Validate local settings before replacing an installed operator.
/opt/homebrew/bin/python3 scripts/cortex/update.py --check-config
root="$HOME/Library/Application Support/Cortex Case Updater"
bundle="/Applications/Cortex Case Updater.app"
mkdir -p "$root/bin" "$HOME/Library/LaunchAgents"
cp scripts/cortex/{update.py,nas_connection.py,nas.sh,build.sh} "$root/bin/"
printf '#!/bin/bash\nset -eu\ncd %q\n' "$PWD" >"$root/operate"
cat >>"$root/operate" <<'SH'
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/Applications/Docker.app/Contents/Resources/bin"
export GIT_TERMINAL_PROMPT=0
exec /opt/homebrew/bin/python3 "$HOME/Library/Application Support/Cortex Case Updater/bin/update.py" "$@"
SH
chmod 700 "$root/operate"
tmp=$(mktemp -d "$root/install-ui-XXXXXXXX")
new="$tmp/Cortex Case Updater.app"
mkdir -p "$new/Contents/"{MacOS,Resources}
swiftc -parse-as-library scripts/cortex/Updater.swift -o "$new/Contents/MacOS/Updater"
cp apps/legal/desktop/src-tauri/icons/icon.icns "$new/Contents/Resources/"
label=$(python3 - "$root" "$new" <<'PY'
import plistlib,sys,pathlib
root,new=map(pathlib.Path,sys.argv[1:])
(new/'Contents/Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier='com.kestrelcortex.case.updater',
 CFBundleExecutable='Updater',CFBundleName='Cortex Case Updater',CFBundlePackageType='APPL',CFBundleIconFile='icon.icns',
 CFBundleVersion='1',CFBundleShortVersionString='1.0',NSHighResolutionCapable=True)))
agents = pathlib.Path.home() / 'Library/LaunchAgents'
args = [str(root/'operate'), 'auto']
name = 'com.kestrelcortex.cortex-case-build'
# Reuse the installed job for this exact operator so upgrades do not schedule it twice.
for path in agents.glob('*.cortex-case-build.plist'):
    if path.is_symlink():
        continue
    job = plistlib.loads(path.read_bytes())
    if job.get('ProgramArguments') == args and job.get('Label') == path.stem:
        name = path.stem
        break
(agents/(name+'.plist')).write_bytes(plistlib.dumps(dict(
 Label=name,ProgramArguments=args,StartInterval=300,ProcessType='Background')))
print(name)
PY
)
id=$(security find-identity -v -p codesigning | awk '/Developer ID Application:/ && !found {print $2; found=1}')
test -n "$id"
codesign --force --sign "$id" --timestamp "$new"
codesign --verify --strict --deep "$new"
if [[ -d "$bundle" ]]; then mv "$bundle" "$tmp/previous.app"; fi
mv "$new" "$bundle"
domain=gui/$(id -u)
if launchctl print "$domain/$label" >/dev/null 2>&1; then launchctl bootout "$domain/$label"; fi
launchctl bootstrap "$domain" "$HOME/Library/LaunchAgents/$label.plist"
echo "Installed $bundle"
