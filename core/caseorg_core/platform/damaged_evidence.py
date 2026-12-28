"""Evidence files on this computer that do not match their fingerprints.

A restore needs a good safety backup, and none can be made while such a file is there. ``check`` reads every file of the
main store and of the connected drives, and keeps the fingerprints of the bad ones in a small private file, so that
Settings → Diagnostics can show which they are. Nothing in the vault is changed.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from caseorg_core.documents import file_problems, volumes
from caseorg_core.documents.models import Blob, DocumentVersion

from . import files, upgrade
from .management.commands import verify_vault as vault

DAMAGE = {vault.MISMATCH, vault.SIZE, vault.UNREADABLE, vault.NOT_A_FILE}  # a missing file spoils no backup


def _saved():
    return upgrade.restore_point_root() / "damaged-evidence.json"


def _save(prints: list[str]) -> None:
    if not prints:
        files.remove(_saved())
        return
    _saved().parent.mkdir(parents=True, exist_ok=True)
    part = _saved().with_suffix(".part")
    part.write_text(json.dumps(prints), encoding="utf-8")
    files.replace(part, _saved())


def _prints() -> list[str]:
    try:
        return [p for p in json.loads(_saved().read_text(encoding="utf-8")) if isinstance(p, str)]
    except (OSError, ValueError, TypeError):
        return []


def check() -> int:
    """How many evidence files are damaged. Reads them all, so it takes as long as making a backup."""
    found = vault.verify(full_drives=True)["problems"]
    bad = sorted({p["sha256"] for p in found if DAMAGE.intersection(p["problems"])})
    _save(bad)
    return len(bad)


def _still_bad(blob: Blob) -> bool:
    try:
        return bool(DAMAGE.intersection(vault.check_blob(blob, check_mode=False)))
    except volumes.VolumeOffline:
        return True


def listing(user) -> dict:
    """The damaged files the last check found that are still so: {"files": [{label, title, version, where}], "total",
    "hidden": how many this person may not see by name}."""
    bad = [b for b in Blob.objects.filter(sha256__in=_prints()).select_related("volume") if _still_bad(b)]
    versions = list(DocumentVersion.objects.filter(blob__in=bad).select_related("evidence_item").order_by("-id"))
    places = file_problems.places(user, [SimpleNamespace(version_id=v.pk, version=v) for v in versions])
    named = [v for v in versions if places[v.pk]]
    return {"files": [{"id": v.pk, "label": v.evidence_item.label, "title": v.evidence_item.title, "version": v.number,
                       "where": places[v.pk]} for v in named],
            "total": len(bad), "hidden": len({b.pk for b in bad} - {v.blob_id for v in named})}
