"""Finds the external programs the app runs (LibreOffice, OCR, Ghostscript, PostgreSQL client tools ...).

Every place that starts one of these programs asks this module for its path instead of using a bare name, so the
same code works in the server image, on a desktop install with bundled tools, and on a computer where the user
installed LibreOffice themselves. For each tool the search order is:

1. an environment override, ``CASEORG_TOOL_<NAME>`` (for example ``CASEORG_TOOL_SOFFICE=/opt/lo/program/soffice``);
   if it is set but does not point at a program, the tool counts as missing (no silent fallback to another copy);
2. the bundled tools folder, the ``TOOLS_DIR`` setting (env ``CASEORG_TOOLS_DIR``): ``<dir>/<name>`` or
   ``<dir>/bin/<name>``;
3. ``PATH``;
4. well-known install places (macOS app bundles, Homebrew, Postgres.app, Windows Program Files).

Results are cached per process; ``refresh()`` forgets them (the Health screen calls it on every check, so a tool
installed while the app runs shows up there and in the next job).
"""

from __future__ import annotations

import glob
import importlib.util
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import processes

ENV_PREFIX = "CASEORG_TOOL_"
TOOLS_DIR_ENV = "CASEORG_TOOLS_DIR"
VERSION_TIMEOUT_S = 20


@dataclass(frozen=True)
class Tool:
    key: str                    # finder key and override suffix: CASEORG_TOOL_<KEY.upper()>
    label: str                  # plain words for messages and the Health screen
    names: tuple[str, ...]      # executable names to look for, in order (".exe" is added on Windows)
    known: tuple[str, ...] = ()  # well-known install paths; may contain globs; "~" and %VARS% expanded
    version_args: tuple[str, ...] = ("--version",)
    purpose: str = ""           # what stops working without it
    python_module: str = ""     # optional `python -m <mod>` fallback when script lives next to sys.executable


_PF = ("%ProgramFiles%", "%ProgramFiles(x86)%")
_BREW = ("/opt/homebrew/bin", "/usr/local/bin")
_PY_BIN = str(Path(sys.executable).parent)


def _in(dirs: tuple[str, ...], *names: str) -> tuple[str, ...]:
    return tuple(f"{d}/{n}" for d in dirs for n in names)


TOOLS: dict[str, Tool] = {t.key: t for t in (
    Tool("file", "File type detection", ("file",), ("/usr/bin/file",),
         purpose="the desktop app cannot identify files during import"),
    Tool("soffice", "LibreOffice", ("soffice", "libreoffice"),
         ("/Applications/LibreOffice.app/Contents/MacOS/soffice", "/usr/lib/libreoffice/program/soffice",
          "/opt/libreoffice*/program/soffice", *_in(_BREW, "soffice"),
          *(f"{pf}/LibreOffice/program/soffice.exe" for pf in _PF)),
         purpose="Word files cannot be turned into PDF (reading copies of .docx and frozen Word drafts)"),
    Tool("tesseract", "Tesseract OCR", ("tesseract",),
         (*_in(_BREW, "tesseract"), *(f"{pf}/Tesseract-OCR/tesseract.exe" for pf in _PF),
          "%LOCALAPPDATA%/Programs/Tesseract-OCR/tesseract.exe"),
         purpose="scanned pages and images cannot be read (OCR)"),
    Tool("ocrmypdf", "OCRmyPDF", ("ocrmypdf",),
         (f"{_PY_BIN}/ocrmypdf", f"{_PY_BIN}/ocrmypdf.exe", *_in(_BREW, "ocrmypdf"), "~/.local/bin/ocrmypdf"),
         purpose="scanned pages and images cannot be read (OCR)",
         python_module="ocrmypdf"),
    Tool("gs", "Ghostscript", ("gs", "gswin64c", "gswin32c"),
         (*_in(_BREW, "gs"), *(f"{pf}/gs/gs*/bin/gswin64c.exe" for pf in _PF)),
         purpose="OCR cannot run (OCRmyPDF needs Ghostscript)"),
    Tool("qpdf", "qpdf", ("qpdf",), (*_in(_BREW, "qpdf"), *(f"{pf}/qpdf*/bin/qpdf.exe" for pf in _PF))),
    Tool("pandoc", "Pandoc", ("pandoc",),
         (*_in(_BREW, "pandoc"), *(f"{pf}/Pandoc/pandoc.exe" for pf in _PF), "%LOCALAPPDATA%/Pandoc/pandoc.exe")),
    Tool("pg_dump", "PostgreSQL pg_dump", ("pg_dump",),
         ("/opt/homebrew/opt/postgresql@17/bin/pg_dump", "/usr/local/opt/postgresql@17/bin/pg_dump",
          "/opt/homebrew/opt/postgresql@16/bin/pg_dump", "/usr/local/opt/postgresql@16/bin/pg_dump",
          "/Applications/Postgres.app/Contents/Versions/latest/bin/pg_dump",
          "/usr/lib/postgresql/17/bin/pg_dump", "/usr/lib/postgresql/16/bin/pg_dump",
          *_in(_BREW, "pg_dump"), *(f"{pf}/PostgreSQL/*/bin/pg_dump.exe" for pf in _PF)),
         purpose="backups and upgrade restore points cannot be made"),
    Tool("pg_restore", "PostgreSQL pg_restore", ("pg_restore",),
         ("/opt/homebrew/opt/postgresql@17/bin/pg_restore", "/usr/local/opt/postgresql@17/bin/pg_restore",
          "/opt/homebrew/opt/postgresql@16/bin/pg_restore", "/usr/local/opt/postgresql@16/bin/pg_restore",
          "/Applications/Postgres.app/Contents/Versions/latest/bin/pg_restore",
          "/usr/lib/postgresql/17/bin/pg_restore", "/usr/lib/postgresql/16/bin/pg_restore",
          *_in(_BREW, "pg_restore"), *(f"{pf}/PostgreSQL/*/bin/pg_restore.exe" for pf in _PF)),
         purpose="an upgrade cannot be rolled back from its restore point"),
)}


class ToolMissing(RuntimeError):
    """The program is not installed (or its override points nowhere). The message is plain words for the user."""

    def __init__(self, key: str, reason: str = ""):
        tool = TOOLS[key]
        message = f"{tool.label} is not installed on this computer"
        if reason:
            message += f" ({reason})"
        super().__init__(message + ".")
        self.key = key


@dataclass
class Found:
    key: str
    path: Path | None
    source: str                     # override | bundled | path | known | missing
    reason: str = ""                # why it is missing, when an override points nowhere
    _version: str | None = field(default=None, repr=False)
    _version_read: bool = field(default=False, repr=False)


_lock = threading.Lock()
_cache: dict[str, Found] = {}


def refresh() -> None:
    """Forget every cached lookup and version; the next ``find`` searches again."""
    with _lock:
        _cache.clear()


def _is_program(p: Path) -> bool:
    return p.is_file() and os.access(p, os.X_OK)


def _exe_names(tool: Tool) -> list[str]:
    if sys.platform == "win32":
        return [n if n.endswith(".exe") else f"{n}.exe" for n in tool.names]
    return list(tool.names)


def tools_dir() -> Path | None:
    raw = os.environ.get(TOOLS_DIR_ENV, "")
    if not raw:
        try:
            from django.conf import settings

            raw = str(getattr(settings, "TOOLS_DIR", "") or "") if settings.configured else ""
        except ImportError:  # pragma: no cover - finder used outside Django
            raw = ""
    return Path(raw).expanduser() if raw else None


def _expand(pattern: str) -> list[Path]:
    text = os.path.expanduser(os.path.expandvars(pattern))
    if "%" in text:  # an unset %VAR% (not Windows): nothing to look at
        return []
    return [Path(p) for p in sorted(glob.glob(text), reverse=True)] if any(c in text for c in "*?[") else [Path(text)]


def _search(tool: Tool) -> Found:
    override = os.environ.get(ENV_PREFIX + tool.key.upper(), "").strip()
    if override:
        p = Path(override).expanduser()
        if _is_program(p):
            return Found(tool.key, p, "override")
        return Found(tool.key, None, "missing", f"{ENV_PREFIX}{tool.key.upper()} points to {override}, "
                                                "which is not a program")
    names = _exe_names(tool)
    bundled = tools_dir()
    if bundled is not None:
        if tool.key == "soffice":
            executable = bundled / "LibreOffice.app/Contents/MacOS/soffice"
            if _is_program(executable):
                return Found(tool.key, executable, "bundled")
        for folder in (bundled, bundled / "bin"):
            for n in names:
                if _is_program(folder / n):
                    return Found(tool.key, folder / n, "bundled")
    if sys.platform == "win32" and tool.python_module and importlib.util.find_spec(tool.python_module):
        # The app's own Python has it. Its .exe launcher would name the folder it was built in, so it is not used.
        return Found(tool.key, Path(sys.executable), "bundled")
    for n in names:
        hit = shutil.which(n)
        if hit:
            return Found(tool.key, Path(hit), "path")
    for pattern in tool.known:
        for p in _expand(pattern):
            if _is_program(p):
                return Found(tool.key, p, "known")
    return Found(tool.key, None, "missing")


def lookup(key: str) -> Found:
    if key not in TOOLS:
        raise KeyError(f"unknown tool {key!r}")
    with _lock:
        found = _cache.get(key)
    if found is None:
        found = _search(TOOLS[key])
        with _lock:
            found = _cache.setdefault(key, found)
    return found


def find(key: str) -> Path | None:
    """The program's path, or None when it is not installed."""
    return lookup(key).path


def require(key: str) -> str:
    """The program's path as a string for ``subprocess``; raises ``ToolMissing`` when it is not installed."""
    found = lookup(key)
    if found.path is None:
        raise ToolMissing(key, found.reason)
    return str(found.path)


def command(key: str) -> list[str]:
    """Argv prefix to run ``key``. For Python CLI tools bundled next to ``sys.executable`` (e.g. ocrmypdf in the
    desktop app), runs ``[sys.executable, '-m', module]`` so relocated bundle shebangs never break."""
    found = lookup(key)
    if found.path is None:
        raise ToolMissing(key, found.reason)
    tool = TOOLS[key]
    if tool.python_module and found.source != "override":
        try:
            if found.path.parent.resolve() == Path(sys.executable).parent.resolve():
                return [sys.executable, "-m", tool.python_module]
        except OSError:
            pass
    return [str(found.path)]


def available(key: str) -> bool:
    return find(key) is not None


def tesseract_languages() -> list[str]:
    """Installed Tesseract language codes (excluding the header line), or [] if unavailable."""
    path = find("tesseract")
    if path is None:
        return []
    try:
        out = processes.run([str(path), "--list-langs"], capture_output=True, text=True,
                             timeout=VERSION_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    lines = (out.stdout or out.stderr or "").splitlines()
    return [ln.strip() for ln in lines[1:] if ln.strip()]


def run_version(key: str, *args: str) -> str | None:
    """First output line of ``<tool> <args>`` (``--version`` by default); None when missing or it fails."""
    if find(key) is None:
        return None
    program = command(key)
    if sys.platform == "win32" and key == "soffice" and Path(program[0]).with_suffix(".com").is_file():
        program = [str(Path(program[0]).with_suffix(".com"))]  # soffice.exe opens a window to show its version
    try:
        out = processes.run([*program, *(args or TOOLS[key].version_args)], capture_output=True, text=True,
                             timeout=VERSION_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [ln.strip() for ln in (out.stdout or out.stderr or "").splitlines() if ln.strip()]
    return lines[0] if lines else None


def version(key: str) -> str | None:
    """Cached ``run_version``; refreshed with ``refresh()``."""
    found = lookup(key)
    if not found._version_read:
        found._version = run_version(key)
        found._version_read = True
    return found._version


def search_path(*keys: str) -> str:
    """A PATH value with the folders of the found tools first, for programs that start other tools themselves
    (OCRmyPDF runs tesseract and Ghostscript; LibreOffice may run helpers)."""
    dirs: list[str] = []
    for key in keys or tuple(TOOLS):
        path = find(key)
        if path is not None and str(path.parent) not in dirs:
            dirs.append(str(path.parent))
    rest = os.environ.get("PATH") or os.pathsep.join(["/usr/local/bin", "/usr/bin", "/bin"])
    return os.pathsep.join([*dirs, rest])


def status(key: str) -> dict:
    """What the Health screen shows for one tool, in plain words."""
    tool, found = TOOLS[key], lookup(key)
    if found.path is None:
        detail = "Not installed"
        if found.reason:
            detail += f": {found.reason}"
        if tool.purpose:
            detail += f". Without it, {tool.purpose}."
        return {"ok": False, "found": False, "status": "missing", "path": None, "version": None,
                "source": found.source, "detail": detail}
    ver = version(key)
    return {"ok": True, "found": True, "status": "ok", "path": str(found.path), "version": ver,
            "source": found.source, "detail": f"{ver or tool.label} ({found.path})"}
