"""Identify content locally. A clean Mac has the file command but may lack a loadable libmagic; the Windows and
Linux apps carry their own file command and its data, because those computers may have neither."""

import re
import subprocess
import sys
from pathlib import Path

from caseorg_core.platform import processes, tools

USE_FILE_COMMAND = sys.platform == "darwin"
MAX_SAMPLE = 1024 * 1024
_MIME = re.compile(rb"[a-z0-9.+_-]+/[a-z0-9.+_-]+")


class DetectionError(Exception):
    """No trusted MIME answer was available."""


def uses_command() -> bool:
    return USE_FILE_COMMAND or tools.lookup("file").source == "bundled"


def _bundled_database() -> list[str]:
    """The data that came with a bundled file command. Built elsewhere, it cannot find the data by itself."""
    folder = tools.tools_dir()
    if folder is None or tools.lookup("file").source != "bundled":
        return []
    return ["--magic-file", processes.plain_path(folder / "share" / "misc" / "magic.mgc")]


def _environment() -> dict[str, str]:
    return {"LC_ALL": "C", "PATH": "/usr/bin:/bin"} | processes.system_env()


def _command(sample: bytes) -> str:
    try:
        # Pass only bounded bytes over stdin. File names, paths and user-specific magic databases
        # must not influence detection. The tool never receives a path to the evidence vault.
        result = processes.run(
            [tools.require("file"), *_bundled_database(), "--brief", "--mime-type", "-"],
            input=sample, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=5, env=_environment(),
        )
    except (tools.ToolMissing, OSError, subprocess.SubprocessError) as exc:
        raise DetectionError("The system file identification tool is unavailable.") from exc
    mime = result.stdout.strip().lower()
    if len(mime) > 200 or not _MIME.fullmatch(mime):
        raise DetectionError("The system could not identify this file type.")
    return mime.decode("ascii")


def _libmagic(source: Path | bytes) -> str:
    try:
        import magic
    except (ImportError, OSError) as exc:
        raise DetectionError("The system file identification library is unavailable.") from exc
    try:
        if isinstance(source, Path):
            return magic.from_file(str(source), mime=True)
        return magic.from_buffer(source, mime=True)
    except (magic.MagicException, OSError) as exc:
        raise DetectionError("The system could not identify this file type.") from exc


def from_path(path: Path) -> str:
    if uses_command():
        with path.open("rb") as stream:
            return _command(stream.read(MAX_SAMPLE))
    return _libmagic(path)


def from_bytes(data: bytes) -> str:
    if uses_command():
        return _command(data[:MAX_SAMPLE])
    return _libmagic(data)
