#!/usr/bin/env bash
# Run the staged Windows app without a Windows computer: its own Python, PostgreSQL and OCR tools under Wine in Docker,
# in the order and with the settings of the desktop shell, on made-up data. Checks a new database, the local server, a
# scanned page read by the background worker, evidence files, backup and restore, and that nothing stays behind.
#
# Not covered: the desktop window itself, saved AI keys, and everything where Wine is not Windows (virus scanners,
# SmartScreen, console windows, access rights). A pass here does not replace a try on a real Windows computer.
#
# Usage:
#   scripts/check-windows-desktop.sh [runtime folder]     default: dist/windows/runtime
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="$(cd "${1:-$ROOT/dist/windows/runtime}" && pwd)"
IMAGE=cortex-wine-check
docker build --platform linux/amd64 -t "$IMAGE" - < "$ROOT/build/legal/Dockerfile.wine-check"
docker run --rm -i --init --platform linux/amd64 --cpus "${CORTEX_BUILD_CPUS:-4}" --shm-size=1g \
  -v "$RUNTIME:/runtime:ro" -v "$ROOT/scripts:/scripts:ro" "$IMAGE" bash -euo pipefail -s <<'INSIDE'
# Where the installer and the app put things, for a user whose name has a space and letters that an English Windows
# cannot pass to many programs.
LOCAL='C:\users\Zoë 서울\AppData\Local'
FOLDER="drive_c${LOCAL:2}"
FOLDER="${FOLDER//\\//}"
APP="$LOCAL\\Cortex Case"
DATA="$LOCAL\\Cortex Case Data"
DISK="/wine/$FOLDER/Cortex Case Data"
export PGPASSWORD=synthetic PGPORT=55432 SHELL_PID=0

echo "==> $(wine --version), $(uname -m)"
wineboot -i >/dev/null 2>&1
mkdir -p "$DISK/logs" "/wine/$FOLDER/Cortex Case" "/wine/$FOLDER/Temp" /wine/drive_c/check
rsync -a /runtime/ "/wine/$FOLDER/Cortex Case/"
cp /scripts/check_desktop_use.py /wine/drive_c/check/use.py
trap 'code=$?; [ $code = 0 ] || tail -n 40 "$DISK"/logs/*.log; wineserver -k || true; exit $code' EXIT

short() { # the second name Windows keeps for a folder, as apps/legal/desktop/src-tauri/src/plain_path.rs asks for it
  local name
  name="$(wine winepath -s "$1" 2>/dev/null | tr -d '\r\n')"
  case "$name" in *[!\ -~]*|"") echo "No plain name for a folder" >&2; return 1 ;; esac
  printf %s "$name"
}
TOOLS="$(short "$APP\\tools")" PG="$(short "$APP\\postgres")" TEMPORARY="$(short "$LOCAL\\Temp")"

windows() { # the environment apps/legal/desktop/src-tauri/src/supervisor/django_command.rs gives the backend
  env -u LANG WINEPATH="$TOOLS\\bin;$APP\\python;$PG\\bin" LC_ALL=C.UTF-8 LANG=C.UTF-8 \
    PYTHONPATH="$APP\\backend;$APP\\backend\\core;$APP\\backend\\modules\\legal" DJANGO_SETTINGS_MODULE=config.settings \
    CASEORG_VERSION=0.0.0 CASEORG_MODE=desktop CASEORG_EDITION=desktop CASEORG_PARENT_PID="$SHELL_PID" DATA_DIR="$DATA" \
    DJANGO_SECRET_KEY=synthetic POSTGRES_DB=caseorg POSTGRES_USER=caseorg POSTGRES_PASSWORD=synthetic \
    POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=$PGPORT PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 \
    CASEORG_WEB_DIST_DIR="$APP\\web-dist" CASEORG_TOOLS_DIR="$TOOLS" TEMP="$TEMPORARY" TMP="$TEMPORARY" \
    TESSDATA_PREFIX="$TOOLS\\share\\tessdata" GS_LIB="$TOOLS\\share\\ghostscript\\lib" "$@"
}
python() {
  local code
  for _ in 1 2 3 4; do
    code=0; windows wine "$APP\\python\\python.exe" "$@" || code=$?
    # 133: on a Mac the translator for Intel programs (Rosetta) itself crashed. Any other failure counts.
    [ $code = 133 ] || return $code
    echo "    (the translator crashed; trying again)" >&2
  done
  return $code
}
manage() { (cd "/wine/$FOLDER/Cortex Case/backend" && python manage.py "$@"); }
backend_programs() { pgrep -fc 'python\.exe.*(manage\.py|multiprocessing)' || true; }
wait_for() { # seconds, what, command
  for _ in $(seq "$1"); do if eval "$3"; then return 0; fi; sleep 1; done
  echo "Gave up waiting: $2"; exit 1
}

echo "==> Database"
# The database server runs in the other Wine, with a disk of its own but the same folders; the app reaches it over the
# network as always. It gets the short names, as the app gives it: with the real ones PostgreSQL cannot start.
SERVER=/database
mkdir -p "$SERVER"
other() { WINEPREFIX=$SERVER PATH=/usr/bin:/bin "$@"; }
other wineboot -i >/dev/null 2>&1
mkdir -p "$SERVER/$FOLDER/Cortex Case" "$SERVER/$FOLDER/Cortex Case Data/db"
rsync -a /runtime/postgres "$SERVER/$FOLDER/Cortex Case/"
printf synthetic > "$SERVER/$FOLDER/Cortex Case Data/.pg-init-pw"
SPG="$(other short "$APP\\postgres")" SDATA="$(other short "$DATA")"
database() { other wine "$SPG\\bin\\$1.exe" -D "$SDATA\\db" "${@:2}"; }
database initdb -U caseorg --auth=scram-sha-256 --encoding=UTF8 --locale=en-US --pwfile "$SDATA\\.pg-init-pw" \
  -L "$SPG\\share" >"$DISK/logs/initdb.log" 2>&1
# Everyone is an administrator in Wine, and PostgreSQL refuses that. pg_ctl gives the rights up first.
database pg_ctl -o "-h 127.0.0.1 -p $PGPORT" -w start >"$DISK/logs/postgres.log" 2>&1
[ -f "$SERVER/$FOLDER/Cortex Case Data/db/postmaster.pid" ]
echo "    PostgreSQL runs from a folder with such letters"
wine "$PG\\bin\\createdb.exe" -h 127.0.0.1 -p $PGPORT -U caseorg caseorg
manage check
manage upgrade >"$DISK/logs/upgrade.log" 2>&1
echo "    new database made and brought up to date"

echo "==> Server and background worker"
# Stands in for the desktop window: the server and the worker must end when it does.
wine "$APP\\python\\python.exe" -c 'import os,time;print(os.getpid(),flush=True);time.sleep(3600)' >/tmp/shell.pid &
wait_for 30 "stand-in" "[ -s /tmp/shell.pid ]"
SHELL_PID="$(tr -d '\r\n' </tmp/shell.pid)"
manage serve_desktop --port 0 >"$DISK/logs/server.log" 2>&1 &
wait_for 300 "local server" "grep -q '\"status\": \"ready\"' '$DISK/logs/server.log'"
URL="$(grep -o 'http://127.0.0.1:[0-9]*' "$DISK/logs/server.log" | head -1)"
curl -fsS "$URL/api/health/live"; echo
manage qcluster >"$DISK/logs/worker.log" 2>&1 &
wait_for 300 "background worker" "grep -q 'running\.' '$DISK/logs/worker.log'"
cat >/wine/drive_c/check/start.py <<'PY'
import importlib.util, time, types
spec = importlib.util.spec_from_file_location("use", r"C:\check\use.py")
use = importlib.util.module_from_spec(spec)
spec.loader.exec_module(use)
use.save_ai_key = lambda: print("    (saving an AI key needs the desktop program; not checked)")
# Translating Intel programs on this computer makes them slow, so the page gets ten times as long to be read.
use.time = types.SimpleNamespace(monotonic=lambda: time.monotonic() / 10, sleep=time.sleep)
use.main()
PY
python 'C:\check\start.py' "$URL" "$APP\\backend"

echo "==> Evidence files, backup and restore"
cat >/wine/drive_c/check/files.py <<'PY'
import io
from pathlib import Path

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import moves, vault, volumes
from caseorg_core.documents.models import Blob
from caseorg_core.platform import files
from django.conf import settings

for blob in Blob.objects.all():
    assert "\\" not in blob.relative_path and vault.verify(blob), blob.relative_path
case = Proceeding.objects.first()
blob, _ = vault.commit(vault.receive(io.BytesIO(b"synthetic"), proceeding=case), "text/plain", proceeding=case)
try:
    blob.path.unlink()
except PermissionError:
    print("    a stored file cannot simply be deleted")
else:
    raise SystemExit("a stored evidence file was deleted while read-only")
drive = volumes.add_volume("Synthetic drive", r"C:\check\drive")
assert moves.move_blob(blob, drive).result == "moved" and vault.verify(Blob.objects.get(pk=blob.pk))
assert moves.move_blob(blob, None).result == "moved" and vault.verify(Blob.objects.get(pk=blob.pk))
spare, _ = vault.commit(vault.receive(io.BytesIO(b"to erase"), proceeding=case), "text/plain", proceeding=case)
path = spare.path
spare.delete()
files.remove(path)
assert not path.exists()
folder = Path(settings.VAULT_DIR) / "tmp" / "read-only"
folder.mkdir()
(folder / "x").write_bytes(b"x")
(folder / "x").chmod(0o444)
files.remove_tree(folder)
assert not folder.exists()
print("    files stored, moved to a drive and back, and erased")
PY
manage shell -c 'exec(open(r"C:\check\files.py", encoding="utf-8").read())'
manage verify_vault --quiet
manage backup
ARCHIVE="$DATA\\backups\\$(basename "$(ls "$DISK"/backups/*.tar.gz)")"

echo "==> Closing"
[ "$(backend_programs)" -ge 6 ] || { echo "Expected the server and five worker programs"; exit 1; }
kill "$(pgrep -f 'python\.exe -c import os,time')"
wait_for 30 "server and worker to end with the desktop window" "[ \$(backend_programs) = 0 ]"
echo "    server, worker and everything they started ended by themselves"
manage restore "$ARCHIVE" --yes --force
manage verify_vault --quiet
manage upgrade | tail -n 1
echo "==> Passed"
INSIDE
