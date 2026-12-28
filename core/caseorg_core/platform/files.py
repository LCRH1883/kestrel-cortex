"""Replacing and removing files. On macOS and Linux these are the plain system calls.

Windows differs in two ways that matter here. A read-only file cannot be deleted, and stored evidence is read-only.
And a file that another program has open cannot be replaced or deleted: virus scanners open every new file for a
moment, so a refused call is tried again for a short while before it counts as an error.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path

WAIT_S = 3.0
_PAUSE_S = 0.05


def _patiently(call: Callable[[], None]) -> None:
    deadline = time.monotonic() + WAIT_S
    while True:
        try:
            return call()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_PAUSE_S)


def replace(src: Path, dst: Path) -> None:
    if sys.platform != "win32":
        os.replace(src, dst)
        return
    _patiently(lambda: os.replace(src, dst))


def store(src: Path, final: Path) -> None:
    """Move a finished file to its place in the vault and make it read-only."""
    replace(src, final)
    os.chmod(final, 0o444)


def remove(path: Path) -> None:
    """Delete a file, if it is there."""
    if sys.platform != "win32":
        path.unlink(missing_ok=True)
        return

    def _call() -> None:
        try:
            os.chmod(path, 0o600)
        except FileNotFoundError:
            return
        path.unlink(missing_ok=True)

    _patiently(_call)


def remove_tree(folder: Path) -> None:
    """Delete a folder and everything in it. What cannot be deleted is left, without an error."""
    if sys.platform != "win32":
        shutil.rmtree(folder, ignore_errors=True)
        return

    def _again(_function, name, _error) -> None:
        path = Path(name)
        try:
            if path.is_dir() and not path.is_symlink():
                _patiently(path.rmdir)
            else:
                remove(path)
        except OSError:
            pass

    shutil.rmtree(folder, onexc=_again)
