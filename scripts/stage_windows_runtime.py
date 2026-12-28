"""Put Python, PostgreSQL 16 and the OCR tools for the Windows desktop app together, on Linux.

Run by scripts/build-windows-desktop.sh inside the toolchain of build/legal/Dockerfile.desktop-windows:

    python3 -I scripts/stage_windows_runtime.py stage <resources> <download folder>
    python3 -I scripts/stage_windows_runtime.py check <resources>

Every download is listed with its sha256 in build/legal/windows/. Which libraries go with a program is read from the
program itself, and ``check`` proves that nothing in the app needs a file a normal Windows 10 or 11 does not have.
"""

import hashlib
import io
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCKS = ROOT / "build/legal/windows"
PG_PROGRAMS = ("initdb", "pg_ctl", "postgres", "pg_isready", "psql", "createdb", "pg_dump", "pg_restore")
# Languages and test modules the app does not use; the first three would also need programs that are not there.
PG_UNUSED = re.compile(r"^(plperl|plpython|pltcl|.*_pl(perl|python)\d?|test_|regress|dummy_|worker_spi|plsample|"
                       r"plugin_|delay_execution|spgist_name|ssl_passphrase|ldap_password|libecpg|libpgtypes|"
                       r"system_stats)")
# tools/bin name: the program in the MSYS2 packages. OCRmyPDF looks for Ghostscript by its Windows name.
TOOLS = ("tesseract.exe", "gswin64c.exe", "qpdf.exe", "file.exe")
MSVC_BASE = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")
# MSYS2 packages that come without their licence text; the texts are in downloads.lock.
LICENCES = {
    "giflib": ("giflib-COPYING",), "p11-kit": ("p11-kit-COPYING",), "gnutls": ("LGPL-2.1-or-later.txt",),
    **{name: ("LGPL-3.0-or-later.txt", "GPL-3.0-or-later.txt") for name in ("gmp", "libidn", "libidn2", "nettle")},
}
# Part of every Windows 10 and 11.
SYSTEM = re.compile(r"^(api-ms-win-.*|ext-ms-.*|(" + "|".join("""
    advapi32 avicap32 bcrypt bcryptprimitives cabinet cfgmgr32 combase comctl32 comdlg32 crypt32 cryptbase d2d1
    d3d11 d3d12 d3d9 dbgeng dbghelp dnsapi dwmapi dwrite dxgi dxva2 gdi32 gdiplus imagehlp imm32 iphlpapi
    kernel32 kernelbase ktmw32 mf mfplat mfreadwrite mfuuid mpr msi msimg32 msvcrt mswsock ncrypt netapi32 normaliz
    ntdll ole32 oleacc oleaut32 opengl32 pdh powrprof propsys psapi rpcrt4 rstrtmgr secur32 setupapi shell32
    shlwapi strmiids ucrtbase user32 userenv usp10 uxtheme version winhttp wininet winmm winspool\\.drv wintrust
    wldap32 ws2_32 wsock32 wtsapi32 xmllite""".split())
    + r")(\.dll)?)$")
LONGEST_INSTALL_FOLDER = r"C:\Users\twenty-character-nam\AppData\Local\Cortex Case"
RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)


def imports(path):
    """The libraries a Windows program or library loads, lower case, and its processor type."""
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise SystemExit(f"{path} is not a Windows program")
    machine, count = struct.unpack_from("<HH", data, pe + 4)
    size = struct.unpack_from("<H", data, pe + 20)[0]
    directories = pe + 24 + (112 if struct.unpack_from("<H", data, pe + 24)[0] == 0x20B else 96)
    sections = [struct.unpack_from("<IIII", data, pe + 24 + size + 40 * i + 8) for i in range(count)]

    def offset(rva):
        for virtual, start, raw, pointer in sections:
            if start <= rva < start + max(virtual, raw):
                return rva - start + pointer
        raise SystemExit(f"{path}: damaged import table")

    found = set()
    for index, step, name_at in ((1, 20, 12), (13, 32, 4)):  # normal and delayed imports
        table = struct.unpack_from("<I", data, directories + 8 * index)[0]
        at = offset(table) if table else None
        while at is not None and (rva := struct.unpack_from("<I", data, at + name_at)[0]):
            name = offset(rva)
            found.add(data[name:data.index(b"\0", name)].decode("ascii").lower())
            at += step
    return found, machine


def programs(folder):
    return [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in (".exe", ".dll", ".pyd")]


def add_libraries(targets, folder, available):
    """Copy into ``folder`` what ``targets`` load, and what that loads, from ``available``; returns the originals."""
    present = {p.name.lower() for p in folder.iterdir()}
    queue, used = list(targets), set()
    while queue:
        for name in imports(queue.pop())[0]:
            if name in present or SYSTEM.match(name) or name not in available:
                continue  # ``check`` reports what stays missing
            shutil.copyfile(available[name], folder / name)
            present.add(name)
            used.add(available[name])
            queue.append(folder / name)
    return used


def download(cache):
    """Every file in downloads.lock, by the start of its name."""
    cache.mkdir(parents=True, exist_ok=True)
    files = []
    for line in (LOCKS / "downloads.lock").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        digest, url, *name = line.split()
        path = cache / (name[0] if name else urllib.parse.unquote(url.rsplit("/", 1)[1]))
        if not path.is_file():
            part = path.with_name(path.name + ".part")
            subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", part, url], check=True)
            part.rename(path)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                path.unlink()
                raise SystemExit(f"{url} is not the file named in downloads.lock")
        files.append(path)
    return files


def one(files, start):
    return next(path for path in files if path.name.startswith(start))


def stage_python(python, files, work, msvc):
    subprocess.run(["tar", "-xzf", one(files, "cpython-"), "-C", work], check=True)
    shutil.move(work / "python", python)
    packages = python / "Lib/site-packages"
    subprocess.run([
        "uv", "pip", "install", "--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.13",
        "--target", packages, "--require-hashes", "--no-deps", "--only-binary", ":all:",
        "--no-binary", "red-black-tree-mod", "--no-binary", "win-unicode-console",
        "--build-constraints", LOCKS / "build-requirements.lock", "-r", LOCKS / "requirements.lock"], check=True)
    shutil.rmtree(packages / "bin", ignore_errors=True)  # start scripts written for the building computer
    # NVIDIA's own library, not free software. It is for graphics cards; the app transcribes on the processor.
    (packages / "ctranslate2/cudnn64_9.dll").unlink()
    # The app looks for ocrmypdf.exe beside python.exe. This is the starter pip itself would write there.
    script = io.BytesIO()
    with zipfile.ZipFile(script, "w") as archive:
        archive.writestr(zipfile.ZipInfo("__main__.py"),
                         "import runpy\nrunpy.run_module('ocrmypdf', run_name='__main__')\n")
    starter = (packages / "pip/_vendor/distlib/t64.exe").read_bytes()
    (python / "ocrmypdf.exe").write_bytes(starter + b"#!<launcher_dir>\\python.exe\r\n" + script.getvalue())
    # One matching set of Microsoft's C++ libraries; some wheels expect it to be installed.
    for name in MSVC_BASE:
        shutil.copyfile(msvc[name], python / name)
    add_libraries(programs(python), python, msvc)


def stage_postgres(root, files, work, msvc):
    with zipfile.ZipFile(one(files, "postgresql-")) as archive:
        wanted = ("pgsql/bin/", "pgsql/lib/", "pgsql/share/", "pgsql/server_license.txt",
                  "pgsql/commandlinetools_3rd_party_licenses.txt")
        archive.extractall(work, [name for name in archive.namelist() if name.startswith(wanted)])
    source = work / "pgsql"
    (root / "bin").mkdir(parents=True)
    for name in PG_PROGRAMS:
        shutil.copyfile(source / f"bin/{name}.exe", root / f"bin/{name}.exe")
    shutil.copytree(source / "lib", root / "lib", ignore=lambda folder, names: [
        n for n in names if PG_UNUSED.match(n) or not n.endswith(".dll")])
    (root / "lib/libpq.dll").unlink()  # the one beside the programs is used
    shutil.copytree(source / "share", root / "share", ignore=lambda folder, names: [
        n for n in names if n in ("locale", "doc", "man") or PG_UNUSED.match(n)])
    add_libraries(programs(root), root / "bin", {p.name.lower(): p for p in (source / "bin").glob("*.dll")} | msvc)
    licences = root / "share/licences"
    licences.mkdir()
    for path in source.glob("*license*.txt"):
        shutil.copyfile(path, licences / path.name)


def stage_tools(root, files, work):
    packages = {}
    for path in files:
        if path.name.endswith(".pkg.tar.zst"):
            name = re.match(r"mingw-w64-ucrt-x86_64-(.+)-[^-]+-\d+-any", path.name)[1]
            packages[name] = work / name
            packages[name].mkdir()
            subprocess.run(["tar", "--zstd", "-xf", path, "-C", packages[name]], check=True)
    available = {p.name.lower(): p for folder in packages.values() for p in (folder / "ucrt64/bin").glob("*")
                 if p.suffix in (".dll", ".exe")}
    (root / "bin").mkdir(parents=True)
    for name in TOOLS:
        shutil.copyfile(available[name], root / "bin" / name)
    used = {available[name] for name in TOOLS} | add_libraries(programs(root), root / "bin", available)

    share = root / "share"
    shutil.copytree(packages["tesseract-ocr"] / "ucrt64/share/tessdata", share / "tessdata",
                    ignore=shutil.ignore_patterns("*.traineddata"))
    for language in ("eng", "kor", "osd"):
        shutil.copyfile(one(files, f"{language}.traineddata"), share / f"tessdata/{language}.traineddata")
    # This build carries its start-up files, fonts and colour profiles inside libgs-10.dll; only the extras are files.
    extras = one((packages["ghostscript"] / "ucrt64/share/ghostscript").glob("*/lib"), "lib")
    shutil.copytree(extras, share / "ghostscript/lib")
    (share / "misc").mkdir()
    shutil.copyfile(packages["libmagic"] / "ucrt64/share/misc/magic.mgc", share / "misc/magic.mgc")
    for name, folder in sorted(packages.items()):
        if any(folder in path.parents for path in used):
            texts = folder / "ucrt64/share/licenses"
            for text in LICENCES.get(name, ()):
                (texts / name).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(one(files, text), texts / name / text)
            if not any(p.is_file() for p in texts.rglob("*")):
                raise SystemExit(f"{name} has no licence text")
            shutil.copytree(texts, share / "licences", dirs_exist_ok=True)


def stage(resources, cache):
    files = download(cache)
    for name in ("python", "postgres", "tools"):
        shutil.rmtree(resources / name, ignore_errors=True)
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        with zipfile.ZipFile(one(files, "msvc_runtime-")) as archive:
            archive.extractall(work / "msvc")
        msvc = {p.name.lower(): p for p in (work / "msvc").rglob("*.dll")}
        stage_python(resources / "python", files, work, msvc)
        stage_postgres(resources / "postgres", files, work, msvc)
        stage_tools(resources / "tools", files, work)
    check(resources)


def check(resources):
    """Nothing may need a library that is neither in the app nor in Windows, and every path must fit in Windows."""
    problems, count = [], 0
    python = resources / "python"
    for part in ("python", "postgres", "tools"):
        for path in programs(resources / part):
            needed, machine = imports(path)
            if machine != 0x8664:
                if "distlib" not in path.parts:  # pip carries starters for every processor
                    problems.append(f"{path.relative_to(resources)} is not for 64-bit Intel and AMD processors")
                continue
            count += 1
            # Windows looks beside the library and beside the program that was started. A wheel adds its own folder.
            folders = {path.parent}
            if part == "python":
                folders |= {python, python / "DLLs"}
                inside = path.relative_to(python).parts
                if inside[:2] == ("Lib", "site-packages") and len(inside) > 3:
                    package = python.joinpath(*inside[:3])
                    folders |= {package.with_name(package.name + ".libs"),
                                *(p for p in package.rglob("*") if p.is_dir())}
            else:
                folders.add(resources / part / "bin")
            have = {p.name.lower() for folder in folders if folder.is_dir() for p in folder.iterdir()}
            missing = sorted(n for n in needed if n not in have and not SYSTEM.match(n))
            if missing:
                problems.append(f"{path.relative_to(resources)} needs {', '.join(missing)}")
    longest = max((str(p.relative_to(resources)) for p in resources.rglob("*")), key=len)
    if len(LONGEST_INSTALL_FOLDER) + 1 + len(longest) >= 260:
        problems.append(f"The path is too long for Windows: {longest}")
    problems += [f"Windows does not allow the name {p}" for p in resources.rglob("*")
                 if RESERVED.match(p.name) or p.name.endswith((".", " ")) or re.search(r'[<>:"|?*\\]', p.name)]
    if problems:
        raise SystemExit("\n".join(["The Windows app is not complete:", *problems]))
    print(f"{count} Windows programs and libraries: everything they load is in the app or in Windows. "
          f"Longest path: {len(longest)} characters ({longest}).")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "stage":
        stage(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    elif len(sys.argv) == 3 and sys.argv[1] == "check":
        check(Path(sys.argv[2]).resolve())
    else:
        raise SystemExit(__doc__)
