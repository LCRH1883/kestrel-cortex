"""Health row (desktop only): is this computer's disk encrypted?

macOS: ``fdesetup status``, which only reads and needs no administrator. Windows and Linux are not checked.
A warning never blocks anything: the row is ``optional``.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from django.conf import settings

FDESETUP = "/usr/bin/fdesetup"
TIMEOUT_S = 3
WHERE = "System Settings → Privacy & Security → FileVault"


def _row(status: str, detail: str) -> dict:
    return {"ok": status != "warn", "status": status, "optional": True, "detail": detail}


def _filevault_output() -> str | None:
    try:
        done = subprocess.run([FDESETUP, "status"], capture_output=True, text=True, errors="replace",
                              timeout=TIMEOUT_S, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def _macos() -> dict:
    out = (_filevault_output() or "").lower()
    if "decryption in progress" in out:
        row = _row("warn", f"FileVault is being turned off on this Mac. Turn it on again in {WHERE}.")
    elif "encryption in progress" in out:
        row = _row("ok", "FileVault is encrypting this Mac's disk. It is not finished yet.")
    elif "filevault is on" in out:
        row = _row("ok", "FileVault is on. This Mac's disk is encrypted.")
    elif "filevault is off" in out:
        row = _row("warn", "FileVault is off. Anyone who gets hold of this Mac could read your case files. "
                           f"Turn it on in {WHERE}.")
    else:
        return _row("not_checked", f"Not checked: this Mac did not answer. You can look in {WHERE}.")
    if Path(settings.VAULT_DIR).parts[:2] == ("/", "Volumes"):
        row["detail"] += " Your case files are on another drive, which is not checked."
    return row


def disk_encryption_checks() -> dict[str, dict]:
    """The row, or nothing on the server edition."""
    if getattr(settings, "CASEORG_MODE", "server") != "desktop":
        return {}
    if sys.platform == "darwin":
        return {"disk_encryption": _macos()}
    where = "Settings, under device encryption or BitLocker" if sys.platform == "win32" else "your system's disk settings"
    return {"disk_encryption": _row("not_checked", f"Not checked on this computer. You can look in {where}.")}
