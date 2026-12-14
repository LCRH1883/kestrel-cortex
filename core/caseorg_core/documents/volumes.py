"""Evidence drives: the one resolver for a blob's bytes, the id file, and finding drives again.

``Blob.path`` calls ``blob_path`` here, so every read of a blob's bytes goes through this module.
A drive is recognised by ``.cortex-volume-id`` in its folder, never by the folder's path.
"""

import json
import shutil
import string
import uuid
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import APIException

from caseorg_core import audit
from caseorg_core.audit import actions

from .volume_models import StorageVolume

ID_FILE = ".cortex-volume-id"
MAIN_LABEL = "Main vault"


class VolumeError(Exception):
    """A drive folder cannot be used; the message is safe to show."""


class VolumeOffline(APIException):
    """The blob is on a drive that is not connected. In an API view this becomes HTTP 409 with a code."""

    status_code = 409
    default_code = "volume_offline"

    def __init__(self, label: str):
        self.label = label
        self.message = f"Stored on drive “{label}”, which is not connected. Connect the drive and try again."
        super().__init__({"detail": self.message, "code": self.default_code, "drive": label})

    def __str__(self) -> str:
        return self.message


def offline_payload(exc: VolumeOffline) -> dict:
    return {"detail": exc.message, "code": exc.default_code, "drive": exc.label}


# ------------------------------------------------------------------ id file


def read_id(folder: Path) -> str | None:
    """The volume id written in ``folder``, or None when there is none (or the folder is not reachable)."""
    try:
        data = json.loads((folder / ID_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get("volume_id") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value else None


def _write_id(folder: Path, volume_id: str, label: str) -> None:
    body = {"volume_id": volume_id, "label": label, "created_at": timezone.now().isoformat(),
            "note": "Cortex Case evidence drive. Do not delete, rename or edit this file or the blobs folder."}
    (folder / ID_FILE).write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")


def validate_volume_dir(raw_path: str) -> Path:
    """Same checks as ``platform.backups.validate_backup_dir``: an absolute path we can create and write to."""
    p = Path(str(raw_path or "").strip())
    if not p.is_absolute():
        raise VolumeError("Drive folder must be an absolute path (for example /Volumes/Evidence-02/cortex-evidence).")
    try:
        vault = Path(settings.VAULT_DIR).resolve()
        resolved = p.resolve()
    except OSError as exc:
        raise VolumeError(f"Drive folder cannot be read ({p}): {exc.strerror or exc}.") from exc
    if resolved == vault or vault in resolved.parents:
        raise VolumeError("Drive folder must be outside the main vault.")
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".cortex-write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise VolumeError(f"Drive folder is not writable ({p}): {exc.strerror or exc}.") from exc
    return p


def _writable(folder: Path) -> bool:
    probe = folder / ".cortex-write-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def add_volume(label: str, raw_path: str, user=None) -> StorageVolume:
    label = " ".join(str(label or "").split())[:80]
    if not label:
        raise VolumeError("Give the drive a name (for example Evidence-02).")
    if label.lower() == MAIN_LABEL.lower() or StorageVolume.objects.filter(label__iexact=label).exists():
        raise VolumeError(f"A drive named “{label}” already exists. Choose another name.")
    folder = validate_volume_dir(raw_path)
    existing = read_id(folder)
    if existing:
        known = StorageVolume.objects.filter(volume_id=existing).first()
        if known:
            raise VolumeError(f"This folder is already added as drive “{known.label}”.")
        volume_id = existing  # a drive from before a restore: keep its id, its files keep their names
    else:
        volume_id = str(uuid.uuid4())
        _write_id(folder, volume_id, label)
    actor = user if (user is not None and getattr(user, "is_authenticated", False)) else None
    volume = StorageVolume.objects.create(
        label=label, volume_id=volume_id, mount_path=str(folder), status=StorageVolume.Status.ONLINE,
        last_seen_at=timezone.now(), created_by=actor,
    )
    audit.record(user, actions.SETTINGS_STORAGE, target=("drive", volume.id, label), detail={"change": "drive_added"})
    return volume


# ------------------------------------------------------------------ status and finding drives


def is_connected(volume: StorageVolume) -> bool:
    return read_id(Path(volume.mount_path)) == volume.volume_id


SCAN_LIMIT = 2000  # folders looked at in one search; a drive's folder sits near the top of the drive


def mount_roots() -> list[tuple[Path, int]]:
    """Where drives usually appear and how deep to look, plus ``settings.STORAGE_VOLUME_ROOTS`` (a Docker mount)."""
    roots = [(Path(p), 2) for p in getattr(settings, "STORAGE_VOLUME_ROOTS", [])]
    roots += [(Path("/Volumes"), 2), (Path("/mnt"), 2), (Path("/drives"), 2)]
    roots += [(Path("/media"), 3), (Path("/run/media"), 3)]  # /media/<user>/<disk>/<folder>
    roots += [(Path(f"{letter}:\\"), 1) for letter in string.ascii_uppercase[3:]]  # Windows D: to Z:
    return roots


def _candidate_folders(extra: list[Path]) -> list[Path]:
    """Each root and the folders below it, to the root's depth. Only folder names are read."""
    seen: dict[Path, None] = {}
    queue = [(p, 1) for p in extra] + mount_roots()
    while queue and len(seen) < SCAN_LIMIT:
        folder, depth = queue.pop(0)
        if folder in seen:
            continue
        seen[folder] = None
        if depth <= 0:
            continue
        try:
            children = [c for c in folder.iterdir() if not c.name.startswith(".") and not c.is_symlink() and c.is_dir()]
        except OSError:
            continue
        queue += [(c, depth - 1) for c in sorted(children)]
    return list(seen)


def refresh(volume: StorageVolume, found_at: Path | None = None) -> StorageVolume:
    """Look at the drive now and store what was seen: status, and the path when it moved."""
    folder = found_at or Path(volume.mount_path)
    fields = []
    if read_id(folder) == volume.volume_id:
        status = StorageVolume.Status.ONLINE if _writable(folder) else StorageVolume.Status.READ_ONLY
        volume.last_seen_at = timezone.now()
        fields.append("last_seen_at")
        if str(folder) != volume.mount_path:
            volume.mount_path = str(folder)
            fields.append("mount_path")
    else:
        status = StorageVolume.Status.OFFLINE
    if status != volume.status:
        volume.status = status
        fields.append("status")
    if fields:
        volume.save(update_fields=fields)
    return volume


def find_volumes() -> list[StorageVolume]:
    """Check every known drive; one that is not at its recorded path is looked for by its id file elsewhere."""
    volumes = list(StorageVolume.objects.all())
    missing = {v.volume_id: v for v in volumes if not is_connected(v)}
    found: dict[str, Path] = {}
    if missing:
        parents = [Path(v.mount_path).parent for v in missing.values()]
        for folder in _candidate_folders(parents):
            vid = read_id(folder)
            if vid in missing and vid not in found:
                found[vid] = folder
    for v in volumes:
        refresh(v, found.get(v.volume_id))
    return volumes


def space(folder: Path) -> tuple[int | None, int | None]:
    """(free bytes, total bytes) of the disk holding ``folder``; (None, None) when it cannot be read."""
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return None, None
    return usage.free, usage.total


# ------------------------------------------------------------------ the resolver


def root_of(volume: StorageVolume | None) -> Path:
    """The folder that holds ``blobs/`` for a location. Raises VolumeOffline for a drive that is not connected."""
    if volume is None:
        return Path(settings.VAULT_DIR)
    if not is_connected(volume):
        if volume.status != StorageVolume.Status.OFFLINE:
            StorageVolume.objects.filter(pk=volume.pk).update(status=StorageVolume.Status.OFFLINE)
            volume.status = StorageVolume.Status.OFFLINE
        raise VolumeOffline(volume.label)
    return Path(volume.mount_path)


def blob_path(blob) -> Path:
    """Where a blob's bytes are right now: the main vault, or its drive at the drive's current path."""
    return root_of(blob.volume if blob.volume_id else None) / blob.relative_path


def location_label(volume: StorageVolume | None) -> str:
    return volume.label if volume is not None else MAIN_LABEL


def storage_note(blob) -> dict | None:
    """For lists and details: None in the main vault, else the drive and its last known state (no disk access)."""
    if blob.volume_id is None:
        return None
    v = blob.volume
    return {"drive": v.label, "status": v.status, "status_label": v.get_status_display()}
