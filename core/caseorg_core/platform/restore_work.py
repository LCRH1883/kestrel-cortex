"""The plan of a safe restore, kept in a file between "compare" and "restore" (and across a crash).

It is one small private file beside the restore points. The unpacked backup is a database (``restore_databases``); the
evidence files stay in the backup until they are needed.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from django.utils import timezone

from . import files, upgrade

READY = "ready"  # compared; waits for the word
SWAPPING = "swapping"  # the safety backup is good; from here a crash is put right by ``restore_plan.recover``
FINISHED = "finished"  # the restored copy started cleanly; only tidying is left


@dataclass
class Plan:
    id: str
    state: str
    source: str  # the backup file
    stamp: str  # its name in Settings → Backups; "" for a file from elsewhere
    sha256: str
    made_at: str
    version: str
    app_version: str
    present_oid: int
    copy_oid: int
    marker: str  # what the present database looked like when it was compared
    comparison: dict = field(default_factory=dict)
    safety_stamp: str = ""
    go: dict = field(default_factory=dict)  # {"key", "until", "user"}: the owner typed the word (``restore_plan.confirm``)


def folder() -> Path:
    return upgrade.restore_point_root() / "backup-restore"


def _file() -> Path:
    return folder() / "plan.json"


def _write(target: Path, data) -> None:
    part = target.with_suffix(".part")
    with part.open("w", encoding="utf-8") as out:
        json.dump(data, out)
        out.flush()
        os.fsync(out.fileno())
    files.replace(part, target)


def save(plan: Plan) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    os.chmod(folder(), 0o700)
    _write(_file(), asdict(plan))


def exists() -> bool:
    return _file().exists()


def load() -> Plan | None:
    try:
        return Plan(**json.loads(_file().read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None


def clear() -> None:
    files.remove_tree(folder())


def backup_in_use() -> str:
    """The backup a restore is planned from or running with: pruning must leave it alone."""
    try:
        plan = load()
    except (OSError, ValueError, TypeError):
        return ""
    return plan.stamp if plan else ""


# --------------------------------------------------------------------------- what the owner is told in Settings → Backups


def _note() -> Path:
    return upgrade.restore_point_root() / "backup-restore-note.json"


def note() -> dict:
    """{"undone_at", "safety_stamp"}: a restore did not finish and was undone. {"seen"}: the result was read."""
    try:
        found = json.loads(_note().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def undone(plan: Plan) -> None:
    _note().parent.mkdir(parents=True, exist_ok=True)
    _write(_note(), {**note(), "undone_at": timezone.now().isoformat(), "safety_stamp": plan.safety_stamp})


def seen(safety_stamp: str) -> None:
    """The result of this restore was read ("" when there is a new one). Known by its safety backup: record numbers start
    again in a restored database."""
    _note().parent.mkdir(parents=True, exist_ok=True)
    _write(_note(), {"seen": safety_stamp})
