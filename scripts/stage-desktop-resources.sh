#!/usr/bin/env bash
# Stage the standalone desktop runtime (web-dist, backend, Python 3.13, PostgreSQL 16)
# into apps/legal/desktop/src-tauri/resources/ so `tauri build` produces a self-contained app/.dmg.
# On macOS the database and OCR tools come from Homebrew. On Linux run this through
# scripts/build-linux-desktop.sh, which supplies the toolchain they are copied from.
#
# Usage:
#   scripts/stage-desktop-resources.sh [--skip-web] [--skip-python] [--skip-postgres] [--skip-tools]
# Set CASEORG_KOR_TRAINEDDATA to use a local copy of the pinned Korean OCR data.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RES="$ROOT/apps/legal/desktop/src-tauri/resources"
SKIP_WEB=0
SKIP_PYTHON=0
SKIP_POSTGRES=0
SKIP_TOOLS=0

for arg in "$@"; do
  case "$arg" in
    --skip-web) SKIP_WEB=1 ;;
    --skip-python) SKIP_PYTHON=1 ;;
    --skip-postgres) SKIP_POSTGRES=1 ;;
    --skip-tools) SKIP_TOOLS=1 ;;
    *) echo "Unknown flag: $arg" >&2; exit 2 ;;
  esac
done

mkdir -p "$RES"
touch "$RES/.gitkeep"

# 1. Web frontend build -> resources/web-dist/
if [ "$SKIP_WEB" -eq 0 ]; then
  echo "==> Building web frontend..."
  (cd "$ROOT" && npm run build)
  rm -rf "$RES/web-dist"
  cp -R "$ROOT/apps/legal/web/dist" "$RES/web-dist"
fi

# 2. Django backend + core + legal module -> resources/backend/
echo "==> Staging Django backend..."
rm -rf "$RES/backend"
mkdir -p "$RES/backend/core" "$RES/backend/modules/legal" "$RES/backend/staticfiles"
rsync -a \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' \
  --exclude='test_*.py' --exclude='tests.py' --exclude='tests/' \
  "$ROOT/apps/legal/backend/" "$RES/backend/"
rsync -a \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' \
  --exclude='test_*.py' --exclude='tests.py' --exclude='tests/' \
  "$ROOT/core/caseorg_core" "$RES/backend/core/"
rsync -a \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' \
  --exclude='test_*.py' --exclude='tests.py' --exclude='tests/' \
  "$ROOT/modules/legal/caseorg_legal" "$RES/backend/modules/legal/"
# Keep bundled fonts inside resources/backend if present in apps/legal or core
if [ -d "$ROOT/apps/legal/product.toml" ] || [ -f "$ROOT/apps/legal/product.toml" ]; then
  cp "$ROOT/apps/legal/product.toml" "$RES/backend/product.toml"
fi
if [ -f "$ROOT/apps/legal/VERSION" ]; then
  mkdir -p "$RES/backend/apps/legal"
  cp "$ROOT/apps/legal/VERSION" "$RES/backend/apps/legal/VERSION"
fi

# 3. Standalone relocatable Python 3.13 + backend dependencies -> resources/python/
if [ "$SKIP_PYTHON" -eq 0 ]; then
  echo "==> Staging standalone Python 3.13 environment via uv..."
  command -v uv >/dev/null 2>&1 || { echo "Error: uv is required (brew install uv)" >&2; exit 1; }
  uv python install 3.13
  PY_BIN="$(uv python find --managed-python 3.13)"
  PY_HOME="$(cd "$(dirname "$PY_BIN")/.." && pwd)"
  # Copy the entire python-build-standalone tree (dereferencing the top-level symlink)
  # so the .app has zero host symlinks.
  rm -rf "$RES/python"
  mkdir -p "$RES/python"
  cp -a "$PY_HOME/." "$RES/python/"
  chmod -R u+w "$RES/python"
  rm -f "$RES/python/lib/python3.13/EXTERNALLY-MANAGED"
  # Install backend requirements directly into the bundled Python's site-packages.
  uv pip install --python "$RES/python/bin/python3" --system --break-system-packages --no-cache -r "$ROOT/apps/legal/backend/requirements.txt"
  if [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
    # The optional MIT-licensed binding runs local GGUF inference in-process on Apple Silicon.
    # Package the official Metal wheel and its runtime dependencies without bundling a model.
    uv pip install --python "$RES/python/bin/python3" --system --break-system-packages \
      --require-hashes --reinstall --no-deps --only-binary :all: -r - <<'REQUIREMENTS'
llama-cpp-python @ https://github.com/abetlen/llama-cpp-python/releases/download/v0.3.22-metal/llama_cpp_python-0.3.22-py3-none-macosx_11_0_arm64.whl \
    --hash=sha256:4a8fd351c920772f7b9aa70b94d1413bb485804f8115ae25b58e6c23fe320817
diskcache==5.6.4 --hash=sha256:b7e1a5b62f7a3846abce2e809251c681af45e53f6b1f2ef30d354026cdafb622
jinja2==3.1.6 --hash=sha256:85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67
markupsafe==3.0.4 --hash=sha256:73e77980c7207854f00fc4e71fb1626868d5740ab4012623d55c7a99ad122a72
typing-extensions==4.16.0 --hash=sha256:481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
numpy==2.5.5 \
    --hash=sha256:7e71ac4284c700afa654e2d15b1b174166710dca932f24045e5dc92001b5bda0 \
    --hash=sha256:e0cf407a83118faf0463ade48a4533982f1737c7c58aac29e08855f7d9ad2977
REQUIREMENTS
    "$RES/python/bin/python3" -I -B -c 'from llama_cpp import Llama'
  fi
  # Rewrite hardcoded build-machine shebangs in bundled console scripts (e.g. ocrmypdf) to be relocatable.
  python3 - "$RES/python/bin" <<'PY'
import sys
from pathlib import Path

bin_dir = Path(sys.argv[1])
reloc = "#!/bin/sh\n'''exec' \"$(dirname \"$0\")/python3\" \"$0\" \"$@\"\n' '''\n"
for entry in bin_dir.iterdir():
    if not entry.is_file():
        continue
    try:
        raw = entry.read_bytes()
    except OSError:
        continue
    if raw.startswith(b"#!/bin/sh\n'''exec' ") and b"python3" in raw[:300]:
        marker = b"' '''\n"
        idx = raw.find(marker)
        if idx != -1:
            entry.write_bytes(reloc.encode("utf-8") + raw[idx + len(marker):])
    elif raw.startswith(b"#!") and b"python3" in raw.splitlines()[0] and b"/usr/bin/env" not in raw.splitlines()[0]:
        rest = raw.split(b"\n", 1)[1] if b"\n" in raw else b""
        entry.write_bytes(reloc.encode("utf-8") + rest)
PY
  # Strip test caches / __pycache__ to keep the bundle lean.
  find "$RES/python" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
fi

# 4. PostgreSQL 16 binaries + relocatable shared libraries -> resources/postgres/
if [ "$SKIP_POSTGRES" -eq 0 ] && [ "$(uname -s)" = Linux ]; then
  echo "==> Staging PostgreSQL 16 runtime..."
  python3 "$ROOT/scripts/stage_linux_runtime.py" postgres "$RES/postgres"
elif [ "$SKIP_POSTGRES" -eq 0 ]; then
  echo "==> Staging PostgreSQL 16 runtime..."
  PG_PREFIX="${CASEORG_PG_PREFIX:-}"
  if [ -z "$PG_PREFIX" ]; then
    for cand in /opt/homebrew/opt/postgresql@16 /usr/local/opt/postgresql@16; do
      if [ -d "$cand/bin" ]; then
        PG_PREFIX="$cand"
        break
      fi
    done
  fi
  if [ -z "$PG_PREFIX" ] || [ ! -d "$PG_PREFIX/bin" ]; then
    echo "Error: postgresql@16 not found. Install with: brew install postgresql@16" >&2
    exit 1
  fi

  rm -rf "$RES/postgres"
  mkdir -p "$RES/postgres/bin" "$RES/postgres/lib" "$RES/postgres/share"
  for tool in initdb pg_ctl postgres pg_isready psql createdb pg_dump pg_restore; do
    cp -L "$PG_PREFIX/bin/$tool" "$RES/postgres/bin/$tool"
  done
  if [ -d "$PG_PREFIX/lib/postgresql" ]; then
    cp -RL "$PG_PREFIX/lib/postgresql" "$RES/postgres/lib/postgresql"
  elif [ -d "$PG_PREFIX/lib/postgresql@16" ]; then
    cp -RL "$PG_PREFIX/lib/postgresql@16" "$RES/postgres/lib/postgresql@16"
  fi
  if [ -d "$PG_PREFIX/share/postgresql@16" ]; then
    cp -RL "$PG_PREFIX/share/postgresql@16" "$RES/postgres/share/postgresql@16"
  elif [ -d "$PG_PREFIX/share/postgresql" ]; then
    cp -RL "$PG_PREFIX/share/postgresql" "$RES/postgres/share/postgresql"
  fi
  # Copy libpq and any direct Homebrew dylib dependencies into resources/postgres/lib/
  for dylib in "$PG_PREFIX"/lib/libpq*.dylib; do
    [ -e "$dylib" ] && cp -L "$dylib" "$RES/postgres/lib/"
  done
  chmod -R u+w "$RES/postgres"

  if [ "$(uname -s)" = "Darwin" ]; then
    echo "==> Making PostgreSQL macOS dylib paths relocatable..."
    python3 - "$RES/postgres" <<'PY'
import os
import shutil
import subprocess
import sys
from pathlib import Path

pg_root = Path(sys.argv[1]).resolve()
lib_dir = pg_root / "lib"

def otool_deps(path: Path) -> list[str]:
    out = subprocess.check_output(["otool", "-L", str(path)], text=True)
    deps = []
    for line in out.splitlines()[1:]:
        dep = line.strip().split(" ", 1)[0]
        if dep and (dep.startswith("/opt/homebrew/") or dep.startswith("/usr/local/") or dep.startswith("@loader_path/") or dep.startswith("@rpath/")):
            deps.append(dep)
    return deps

orig_dirs: dict[Path, Path] = {}

def ensure_copied(dep: str, cur: Path) -> str | None:
    if dep.startswith("@loader_path/"):
        rel = dep[len("@loader_path/"):]
        name = Path(rel).name
        dst = lib_dir / name
        if dst.exists():
            return name
        src_dir = orig_dirs.get(cur)
        if src_dir:
            cand = (src_dir / rel).resolve()
            if cand.exists():
                shutil.copy2(cand, dst)
                os.chmod(dst, 0o755)
                orig_dirs[dst] = cand.parent
                queue.append(dst)
                return name
        return None
    if dep.startswith("@rpath/"):
        name = Path(dep[len("@rpath/"):]).name
        dst = lib_dir / name
        if dst.exists():
            return name
        for cand in [orig_dirs.get(cur, Path(".")) / name, Path("/opt/homebrew/lib") / name]:
            if cand.exists():
                shutil.copy2(cand.resolve(), dst)
                os.chmod(dst, 0o755)
                orig_dirs[dst] = cand.resolve().parent
                queue.append(dst)
                return name
        return None
    src = Path(dep)
    name = src.name
    dst = lib_dir / name
    if not dst.exists() and src.exists():
        resolved = src.resolve()
        shutil.copy2(resolved, dst)
        os.chmod(dst, 0o755)
        orig_dirs[dst] = resolved.parent
        queue.append(dst)
    return name

targets: list[Path] = []
for p in (pg_root / "bin").iterdir():
    if p.is_file():
        targets.append(p)
for p in lib_dir.rglob("*.dylib"):
    if p.is_file():
        targets.append(p)
for p in lib_dir.rglob("*.so"):
    if p.is_file():
        targets.append(p)

seen: set[Path] = set()
queue: list[Path] = list(targets)
while queue:
    cur = queue.pop(0)
    if cur in seen:
        continue
    seen.add(cur)
    deps = otool_deps(cur)
    rel_to_lib = os.path.relpath(lib_dir, cur.parent)
    rpath_prefix = "@loader_path" if rel_to_lib == "." else f"@loader_path/{rel_to_lib}"
    if cur.suffix == ".dylib":
        subprocess.run(["install_name_tool", "-id", f"@loader_path/{cur.name}", str(cur)], check=False, stderr=subprocess.DEVNULL)
    for dep in deps:
        name = ensure_copied(dep, cur)
        if not name:
            continue
        new_ref = f"{rpath_prefix}/{name}"
        if dep != new_ref:
            subprocess.run(["install_name_tool", "-change", dep, new_ref, str(cur)], check=False, stderr=subprocess.DEVNULL)

# Re-sign modified Mach-O binaries ad-hoc so macOS Apple Silicon allows execution.
for cur in seen:
    subprocess.run(["codesign", "--force", "--sign", "-", str(cur)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(f"Relocated and signed {len(seen)} PostgreSQL Mach-O binaries/libraries.")
PY
  fi
fi

# 5. Optional self-contained OCR tools (tesseract, gs, qpdf + tessdata/ghostscript) -> resources/tools/
if [ "$SKIP_TOOLS" -eq 0 ] && [ "$(uname -s)" = Linux ]; then
  echo "==> Staging bundled OCR and file tools..."
  python3 "$ROOT/scripts/stage_linux_runtime.py" tools "$RES/tools"
fi
if [ "$SKIP_TOOLS" -eq 0 ] && [ "$(uname -s)" = "Darwin" ]; then
  BREW_PREFIX=""
  for cand in /opt/homebrew /usr/local; do
    if [ -x "$cand/bin/tesseract" ] && [ -x "$cand/bin/gs" ]; then
      BREW_PREFIX="$cand"
      break
    fi
  done
  if [ -n "$BREW_PREFIX" ]; then
    echo "==> Staging bundled OCR tools (tesseract, gs, qpdf) from $BREW_PREFIX..."
    rm -rf "$RES/tools"
    mkdir -p "$RES/tools/bin" "$RES/tools/lib" "$RES/tools/share"
    for tool in tesseract gs qpdf; do
      [ -x "$BREW_PREFIX/bin/$tool" ] && cp -L "$BREW_PREFIX/bin/$tool" "$RES/tools/bin/$tool"
    done
    [ -d "$BREW_PREFIX/share/tessdata" ] && cp -RL "$BREW_PREFIX/share/tessdata" "$RES/tools/share/tessdata"
    [ -d "$BREW_PREFIX/share/ghostscript" ] && cp -RL "$BREW_PREFIX/share/ghostscript" "$RES/tools/share/ghostscript"
    chmod -R u+w "$RES/tools"
    (
      # Match the tessdata_fast 4.1.0 Korean model used in the server image.
      ocr_temp="$(mktemp -d)"
      trap 'rm -rf "$ocr_temp"' EXIT
      if [ -n "${CASEORG_KOR_TRAINEDDATA:-}" ]; then
        cp "$CASEORG_KOR_TRAINEDDATA" "$ocr_temp/kor.traineddata"
      else
        curl --fail --silent --show-error --location --retry 3 \
          https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/kor.traineddata \
          --output "$ocr_temp/kor.traineddata"
      fi
      (cd "$ocr_temp" && echo "6b85e11d9bbf07863b97b3523b1b112844c43e713df8b66418a081fd1060b3b2  kor.traineddata" | shasum -a 256 -c -)
      mkdir -p "$RES/tools/share/tessdata"
      install -m 0644 "$ocr_temp/kor.traineddata" "$RES/tools/share/tessdata/kor.traineddata"
    )

    python3 - "$RES/tools" "$BREW_PREFIX/lib" <<'PY'
import os
import shutil
import subprocess
import sys
from pathlib import Path

tools_root = Path(sys.argv[1]).resolve()
brew_lib = Path(sys.argv[2]).resolve()
lib_dir = tools_root / "lib"

def otool_deps(path: Path) -> list[str]:
    out = subprocess.check_output(["otool", "-L", str(path)], text=True)
    deps = []
    for line in out.splitlines()[1:]:
        dep = line.strip().split(" ", 1)[0]
        if dep and (dep.startswith("/opt/homebrew/") or dep.startswith("/usr/local/") or dep.startswith("@loader_path/") or dep.startswith("@rpath/")):
            deps.append(dep)
    return deps

orig_dirs: dict[Path, Path] = {}
queue: list[Path] = [p for p in (tools_root / "bin").iterdir() if p.is_file()]

def ensure_copied(dep: str, cur: Path) -> str | None:
    if dep.startswith("@loader_path/"):
        rel = dep[len("@loader_path/"):]
        name = Path(rel).name
        dst = lib_dir / name
        if dst.exists():
            return name
        src_dir = orig_dirs.get(cur)
        if src_dir and (src_dir / rel).exists():
            cand = (src_dir / rel).resolve()
            shutil.copy2(cand, dst)
            os.chmod(dst, 0o755)
            orig_dirs[dst] = cand.parent
            queue.append(dst)
            return name
        return None
    if dep.startswith("@rpath/"):
        name = Path(dep[len("@rpath/"):]).name
        dst = lib_dir / name
        if dst.exists():
            return name
        for cand in [orig_dirs.get(cur, Path(".")) / name, brew_lib / name]:
            if cand.exists():
                resolved = cand.resolve()
                shutil.copy2(resolved, dst)
                os.chmod(dst, 0o755)
                orig_dirs[dst] = resolved.parent
                queue.append(dst)
                return name
        return None
    src = Path(dep)
    name = src.name
    dst = lib_dir / name
    if not dst.exists() and src.exists():
        resolved = src.resolve()
        shutil.copy2(resolved, dst)
        os.chmod(dst, 0o755)
        orig_dirs[dst] = resolved.parent
        queue.append(dst)
    return name

seen: set[Path] = set()
while queue:
    cur = queue.pop(0)
    if cur in seen:
        continue
    seen.add(cur)
    deps = otool_deps(cur)
    rel_to_lib = os.path.relpath(lib_dir, cur.parent)
    rpath_prefix = "@loader_path" if rel_to_lib == "." else f"@loader_path/{rel_to_lib}"
    if cur.suffix == ".dylib":
        subprocess.run(["install_name_tool", "-id", f"@loader_path/{cur.name}", str(cur)], check=False, stderr=subprocess.DEVNULL)
    for dep in deps:
        name = ensure_copied(dep, cur)
        if not name:
            continue
        new_ref = f"{rpath_prefix}/{name}"
        if dep != new_ref:
            subprocess.run(["install_name_tool", "-change", dep, new_ref, str(cur)], check=False, stderr=subprocess.DEVNULL)

for cur in seen:
    subprocess.run(["codesign", "--force", "--sign", "-", str(cur)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(f"Relocated and signed {len(seen)} OCR tool Mach-O binaries/libraries.")
PY
  else
    echo "==> Skipping bundled OCR tools (tesseract/gs not found in Homebrew)."
  fi
fi

if [ "$SKIP_TOOLS" -eq 0 ] && [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ]; then
  mkdir -p "$RES/tools"
  python3.13 "$ROOT/scripts/pdf-review/stage_vision.py" "$RES/tools/BilingualVision.app"
  shasum -a 256 "$RES/tools/BilingualVision.app/Contents/MacOS/VisionOCR" | cut -d' ' -f1 > "$RES/tools/vision.sha256"
  if [ -n "${CASEORG_PAGE_OCR:-}" ]; then
    [ -x "$CASEORG_PAGE_OCR" ] && [ -x "$RES/tools/bin/tesseract" ] || exit 1
    [ "$(shasum -a 256 "$CASEORG_PAGE_OCR" | cut -d' ' -f1)" = "${CASEORG_PAGE_OCR_SHA256:?Missing page OCR pin}" ] || exit 1
    codesign --verify --strict "$CASEORG_PAGE_OCR"
    notices=${CASEORG_PAGE_OCR_NOTICES:-$(dirname "$CASEORG_PAGE_OCR")}
    mkdir -p "$RES/tools/share/doc/page-ocr"
    for name in LICENSE-MIT NOTICE THIRD-PARTY-LICENSES.txt; do
      install -m 644 "$notices/$name" "$RES/tools/share/doc/page-ocr/$name"
    done
    install -m 755 "$CASEORG_PAGE_OCR" "$RES/tools/bin/page-ocr"
    printf '%s\n' "$CASEORG_PAGE_OCR_SHA256" > "$RES/tools/page-ocr.sha256"
  fi
  office="${CASEORG_LIBREOFFICE_APP:-/Applications/LibreOffice.app}"
  if [ -d "$office" ]; then
    codesign --verify --deep --strict "$office"
    ditto "$office" "$RES/tools/LibreOffice.app"
  fi
fi

# Check both a freshly installed interpreter and one reused with --skip-python.
echo "==> Checking offline document parsers..."
"$RES/python/bin/python3" -I -B "$ROOT/scripts/ci/check_parser_runtime.py" --backend "$RES/backend"

echo "==> Staged desktop resources:"
du -sh "$RES"/*
