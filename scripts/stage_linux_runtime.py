"""Copy PostgreSQL 16 and the OCR tools into the Linux desktop app, with every library they need.

Run by scripts/stage-desktop-resources.sh inside the toolchain of build/legal/Dockerfile.desktop-linux:

    python3 scripts/stage_linux_runtime.py postgres <resources>/postgres
    python3 scripts/stage_linux_runtime.py tools <resources>/tools

Everything except the C library itself is copied beside the programs, and each file is told to look there first, so
the app needs no database or OCR package on the computer it is installed on.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PG = "16"
PG_PROGRAMS = ("initdb", "pg_ctl", "postgres", "pg_isready", "psql", "createdb", "pg_dump", "pg_restore")
# Not used by the app; the compiler support alone would add over 100 MB.
PG_UNUSED = re.compile(r"^(llvmjit|bitcode|plperl|plpython|pltcl|pgxs|.*_pl(perl|python)u?)")
TOOLS = ("tesseract", "gs", "qpdf", "file")
LANGUAGES = ("eng", "kor", "osd")
KOREAN_SHA256 = "6b85e11d9bbf07863b97b3523b1b112844c43e713df8b66418a081fd1060b3b2"
# The C library belongs to the computer: a copy cannot be mixed with the loader installed there.
C_LIBRARY = re.compile(
    r"^(ld-linux.*|lib(c|m|dl|rt|pthread|util|resolv|anl|mvec|BrokenLocale|nsl|thread_db|nss_\w+))\.so(\.\d+)*$")


def output(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def is_elf(path):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(4) == b"\x7fELF"


def libraries(path):
    """The shared libraries one program or library loads, by the name it asks for."""
    found = {}
    for line in output("ldd", str(path)).splitlines():
        name, arrow, rest = line.strip().partition(" => ")
        if not arrow:
            continue
        if rest.startswith("not found"):
            raise SystemExit(f"{path} needs {name}, which is not installed here")
        if not C_LIBRARY.match(name):
            found[name] = Path(rest.rsplit(" (", 1)[0])
    return found


def bundle_libraries(root, lib):
    """Copy what every program under ``root`` loads into ``lib`` and make each look there first."""
    lib.mkdir(parents=True, exist_ok=True)
    programs = [path for path in root.rglob("*") if is_elf(path)]
    sources = {}
    for path in programs:
        sources.update(libraries(path))  # ldd already follows the libraries of libraries
    for name, source in sorted(sources.items()):
        shutil.copyfile(source, lib / name)
        (lib / name).chmod(0o755)
    for path in {*programs, *(lib / name for name in sources)}:
        relative = os.path.relpath(lib, path.parent)
        rpath = "$ORIGIN" if relative == "." else f"$ORIGIN/{relative}"
        subprocess.run(["patchelf", "--force-rpath", "--set-rpath", rpath, str(path)], check=True)
    check(root, lib)
    return set(sources.values())


def check(root, lib):
    """No program may still reach outside the app for anything but the C library."""
    outside = {}
    for path in root.rglob("*"):
        if is_elf(path):
            for name, source in libraries(path).items():
                if lib.resolve() not in source.resolve().parents:
                    outside[name] = f"{path.name} -> {source}"
    if outside:
        raise SystemExit(f"Still loaded from outside the app: {outside}")


def copy_licences(files, target):
    """The licence text of every Debian package something was copied from."""
    packages = set()
    for path in files:
        for candidate in (path, path.resolve(), Path("/usr") / str(path).lstrip("/")):
            done = subprocess.run(["dpkg", "-S", str(candidate)], capture_output=True, text=True)
            if done.returncode == 0:
                packages.add(done.stdout.split(": ")[0].split(",")[0].split(":")[0])
                break
        else:
            raise SystemExit(f"No Debian package owns {path}; its licence is unknown")
    for package in sorted(packages):
        source = Path("/usr/share/doc") / package / "copyright"
        target.joinpath(package).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target / package / "copyright")
    return packages


def stage_postgres(root):
    # PostgreSQL finds its own files relative to the program, but only in the layout it was built with.
    home = root / "lib/postgresql" / PG
    source = Path("/usr/lib/postgresql") / PG
    (home / "bin").mkdir(parents=True)
    for name in PG_PROGRAMS:
        shutil.copy2(source / "bin" / name, home / "bin" / name)
    shutil.copytree(source / "lib", home / "lib",
                    ignore=lambda _, names: [name for name in names if PG_UNUSED.match(name)])
    shutil.copytree(Path("/usr/share/postgresql") / PG, root / "share/postgresql" / PG,
                    ignore=lambda _, names: [name for name in names if name == "man" or PG_UNUSED.match(name)])
    copied = bundle_libraries(root, root / "lib/bundled")
    return {source / "bin" / name for name in PG_PROGRAMS} | copied


def stage_tools(root):
    (root / "bin").mkdir(parents=True)
    share = root / "share"
    share.mkdir()
    programs = {Path("/usr/bin") / name for name in TOOLS}
    for program in programs:
        shutil.copyfile(program.resolve(), root / "bin" / program.name)
        (root / "bin" / program.name).chmod(0o755)

    tessdata = Path("/usr/share/tesseract-ocr/5/tessdata")
    shutil.copytree(tessdata, share / "tessdata", ignore=lambda folder, names: [
        name for name in names if name.endswith(".traineddata") and name.split(".")[0] not in LANGUAGES])
    korean = hashlib.sha256((share / "tessdata/kor.traineddata").read_bytes()).hexdigest()
    if korean != KOREAN_SHA256:
        raise SystemExit("The Korean OCR data is not the version the server and the Mac app use")

    versions = [path for path in Path("/usr/share/ghostscript").iterdir() if (path / "Resource/Init").is_dir()]
    if len(versions) != 1:
        raise SystemExit(f"Expected one Ghostscript version, found {versions}")
    shutil.copytree(versions[0], share / "ghostscript", ignore_dangling_symlinks=True)

    (share / "misc").mkdir()
    magic = Path("/usr/lib/file/magic.mgc")
    shutil.copyfile(magic, share / "misc/magic.mgc")
    copied = bundle_libraries(root, root / "lib")
    return programs | copied | {tessdata / f"{name}.traineddata" for name in LANGUAGES} | {
        magic, *(path for path in versions[0].rglob("*") if path.is_file())}


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("postgres", "tools"):
        raise SystemExit(__doc__)
    root = Path(sys.argv[2]).resolve()
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    files = (stage_postgres if sys.argv[1] == "postgres" else stage_tools)(root)
    packages = copy_licences(files, root / "share/licences")
    size = sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
    print(f"Copied {sys.argv[1]} with {len(packages)} packages, {size // 1_000_000} MB.")


if __name__ == "__main__":
    main()
