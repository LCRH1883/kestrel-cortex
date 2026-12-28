#!/usr/bin/env bash
# Start a built Linux package on a clean system in Docker, on a virtual screen with an empty data folder, and use it
# with made-up data: database, file detection, OCR, window, an AI key in the keyring, and a clean stop.
#
# Usage:
#   scripts/check-linux-desktop.sh <package.deb|package.AppImage> [image] [screenshot folder]
# The image is any Debian or Ubuntu system, by default debian:12-slim, and for an AppImage also Fedora.
# Nothing from this computer is used. APPIMAGE_EXTRACT_AND_RUN=1 starts an AppImage without FUSE.
set -euo pipefail

PACKAGE="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
IMAGE="${2:-debian:12-slim}"
SHOTS="${3:-$(dirname "$PACKAGE")/check}"
mkdir -p "$SHOTS"
SHOTS="$(cd "$SHOTS" && pwd)"
case "$PACKAGE" in
  *_amd64.deb|*_amd64.AppImage) ARCH=amd64 ;;
  *_arm64.deb|*_aarch64.AppImage) ARCH=arm64 ;;
  *) echo "Not a Linux package: $PACKAGE" >&2; exit 2 ;;
esac
[ -f "$PACKAGE" ] || { echo "No such file: $PACKAGE" >&2; exit 2; }
KIND="${PACKAGE##*.}"
# The keyring program may lock memory; an AppImage opens itself as a disk (FUSE), as on any desktop.
OPTIONS=(--cap-add IPC_LOCK)
[ "$KIND" = deb ] || OPTIONS+=(--device /dev/fuse --cap-add SYS_ADMIN --security-opt apparmor=unconfined)

docker run --rm -i --init --platform "linux/$ARCH" --shm-size=1g "${OPTIONS[@]}" \
  -e "KIND=$KIND" -e "APPIMAGE_EXTRACT_AND_RUN=${APPIMAGE_EXTRACT_AND_RUN:-}" \
  -v "$PACKAGE:/tmp/cortex-case.$KIND:ro" -v "$(cd "$(dirname "$0")" && pwd)/check_desktop_use.py:/tmp/use.py:ro" \
  -v "$SHOTS:/shots" "$IMAGE" bash -euo pipefail -s <<'INSIDE'
export DEBIAN_FRONTEND=noninteractive
. /etc/os-release && echo "==> $PRETTY_NAME, $(uname -m), $KIND"
install() {
  if command -v apt-get >/dev/null; then
    apt-get install -y -qq --no-install-recommends "$@"
  else
    dnf install -y -q --setopt=install_weak_deps=False "$@"
  fi >>/tmp/install.log 2>&1 || { tail -30 /tmp/install.log; exit 1; }
}
if command -v apt-get >/dev/null; then
  apt-get update -qq
  # Without recommended packages, this proves the package names everything it cannot run without.
  [ "$KIND" = AppImage ] || install /tmp/cortex-case.deb
  for tool in psql postgres tesseract gs qpdf file python3; do
    if command -v "$tool" >/dev/null; then echo "    ($tool is also installed on this system)"; fi
  done
  install xvfb xauth dbus curl procps imagemagick x11-apps gnome-keyring
  # What every desktop has and an AppImage therefore leaves out: graphics drivers, sound, fonts and time zones.
  [ "$KIND" = deb ] || install fuse3 tzdata libegl1 libgl1 libgles2 libgbm1 libfontconfig1 libfreetype6 libharfbuzz0b \
    libfribidi0 libx11-6 libx11-xcb1 libxcb1 libwayland-client0 fonts-dejavu-core \
    "$(apt-cache show libasound2t64 >/dev/null 2>&1 && echo libasound2t64 || echo libasound2)"
else
  install xorg-x11-server-Xvfb xorg-x11-xauth dbus-daemon curl procps-ng ImageMagick gnome-keyring fuse3 tzdata \
    findutils mesa-libEGL mesa-libGL libglvnd-gles mesa-libgbm fontconfig freetype harfbuzz fribidi libX11 libX11-xcb libxcb \
    libwayland-client alsa-lib dejavu-sans-fonts
fi
if [ -n "$(find /usr/lib /usr/lib64 -name 'libwebkit2gtk*' -print -quit 2>/dev/null || true)" ]; then
  echo "    WebKitGTK is installed on this system"
else
  echo "    WebKitGTK is not installed on this system"
fi
useradd --create-home tester
chmod 777 /shots
APP=cortex-case
if [ "$KIND" = AppImage ]; then
  APP=/home/tester/cortex-case.AppImage
  cp /tmp/cortex-case.AppImage "$APP"
  chown tester "$APP"
  chmod 755 "$APP"
fi
export APP
[ -n "$APPIMAGE_EXTRACT_AND_RUN" ] || unset APPIMAGE_EXTRACT_AND_RUN

cat > /tmp/run.sh <<'RUN'
set -euo pipefail
DATA="$HOME/.local/share/cortex-case"
OURS="Cortex Case/(python|postgres)"
count() { local n; n="$(grep -c "$1" "$DATA/logs/desktop.log" 2>/dev/null)" || true; echo "${n:-0}"; }
start() {
  xvfb-run --auto-servernum --server-args="-screen 0 1360x900x24" bash -c '
    echo "$DISPLAY" > /tmp/display; cp "$XAUTHORITY" /tmp/xauth; exec "$APP"' >>/tmp/app.log 2>&1 &
  screen=$!
  for _ in $(seq "${START_LIMIT:-400}"); do
    if [ "$(count "Starting background worker")" = "$1" ]; then
      url="$(grep -o "Django ready on .*" "$DATA/logs/desktop.log" | tail -1 | cut -d" " -f4)"
      return 0
    fi
    if [ "$(count "Stopping bundled PostgreSQL")" -ge "$1" ]; then break; fi
    kill -0 "$screen" 2>/dev/null || break
    sleep 1
  done
  echo "The app did not start"; tail -n 40 "$DATA/logs/"*.log /tmp/app.log; exit 1
}
stop() {
  pkill -TERM -x cortex-case
  for _ in $(seq 60); do pgrep -f "$OURS" >/dev/null || { wait || true; return 0; }; sleep 1; done
  echo "Still running after the app was closed:"; pgrep -af "Cortex Case/"; exit 1
}
# An AppImage points Linux at its own window libraries. The database, Python and OCR tools must not see any of that.
check_separate() {
  local pid leaked mixed
  for pid in $(pgrep -f "$OURS"); do
    leaked="$(tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null |
      grep -E "^(LD_|PYTHONHOME|PERLLIB|GTK_|GDK_|GIO_|GI_|GST_|GSETTINGS_|QT_|XDG_DATA_DIRS|APPDIR|APPIMAGE|ARGV0|OWD)" || true)"
    mixed="$(grep -F "$ROOT/" "/proc/$pid/maps" 2>/dev/null | grep -vF "Cortex Case/" || true)"
    [ -z "$leaked$mixed" ] || { echo "Mixed with the AppImage: $(tr '\0' ' ' <"/proc/$pid/cmdline")"; echo "$leaked$mixed"; exit 1; }
  done
  echo "    database and Python use only their own libraries and settings"
  # The app itself still needs to know its own file: updates replace it.
  tr '\0' '\n' <"/proc/$(pgrep -x cortex-case)/environ" | grep -qx "APPIMAGE=$APP" ||
    { echo "The app does not know which AppImage it is"; exit 1; }
}
# An open keyring, as after signing in to a desktop.
echo -n synthetic | gnome-keyring-daemon --unlock --components=secrets >/dev/null
start 1
echo "==> Started with an empty data folder: $url"
curl -fsS "$url/api/health/live"; echo
sleep 12
DISPLAY="$(cat /tmp/display)" XAUTHORITY=/tmp/xauth import -window root "/shots/$SHOT.png"
PROGRAM="$(readlink "/proc/$(pgrep -x cortex-case | head -1)/exe")"
ROOT=""
[ "$KIND" = deb ] || ROOT="${PROGRAM%/usr/bin/cortex-case}"
RES="$ROOT/usr/lib/Cortex Case"
[ "$KIND" = deb ] || check_separate
# The app gives keys only to programs it started itself. Emulation (Rosetta, QEMU) hides which program is running, so
# there it rightly refuses. Run the check on a computer of that type to cover the keyring.
case "$PROGRAM" in
  */cortex-case) ;;
  *) export CHECK_WITHOUT_AI_KEY=1; echo "    emulated processor ($PROGRAM): the keyring cannot be checked here" ;;
esac
"$RES/python/bin/python3" -I -B -u /tmp/use.py "$url" "$RES/backend"
if grep -rqa "synthetic-check-key" "$DATA" /tmp/app.log; then echo "The AI key was written to a file"; exit 1; fi
stop
echo "==> Closed; nothing left running"
start 2
echo "==> Started again on the same data"
stop
echo "==> Errors in the logs:"
grep -iE "error|traceback|fatal|critical" "$DATA/logs/"*.log /tmp/app.log | head -20 || true
RUN
export SHOT="${ID}-${VERSION_ID:-0}-$KIND"
su tester -c 'dbus-run-session -- bash /tmp/run.sh'
echo "==> Passed"
INSIDE
