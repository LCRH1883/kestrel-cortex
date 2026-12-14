"""Where managed AI CLIs keep their homes, caches and scratch: never inside the evidence vault.

``AGENT_DATA_DIR`` is its own folder beside the vault (``/agent-data`` in the container). Agents refuse to start
when it resolves inside (or around) the vault, the backup folder or a connected evidence drive. Older installs
kept it at ``VAULT_DIR/_agents``; ``move_legacy_agent_data`` moves that once, keeping sign-ins, never overwriting.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

LEGACY_DIRNAME = "_agents"


def configured_agent_dir() -> Path:
    configured = getattr(settings, "AGENT_DATA_DIR", None)
    if configured:
        return Path(configured)
    return Path(settings.VAULT_DIR).parent / "agent-data"


def legacy_agent_dir() -> Path:
    return Path(settings.VAULT_DIR) / LEGACY_DIRNAME


def _resolve(path: Path) -> Path:
    try:
        return path.expanduser().resolve()
    except OSError:
        return path.expanduser().absolute()


def _overlaps(a: Path, b: Path) -> bool:
    return a == b or b in a.parents or a in b.parents


def protected_locations() -> list[tuple[str, Path]]:
    """(name, folder) for every place agent data must never live: vault, backups, evidence drives."""
    places: list[tuple[str, Path]] = [("the evidence vault", Path(settings.VAULT_DIR))]
    backup = getattr(settings, "BACKUP_DIR", None)
    if backup:
        places.append(("the backup folder", Path(backup)))
    try:
        from caseorg_core.documents.volume_models import StorageVolume

        for label, mount in StorageVolume.objects.values_list("label", "mount_path"):
            if mount:
                places.append((f"evidence drive “{label}”", Path(mount)))
    except Exception:  # noqa: BLE001 - no database yet (first migrate): check the folders we know
        pass
    return places


def data_dir_problem(path: Path | None = None) -> str | None:
    """Why agents must not use this folder, or None when it is safe."""
    target = _resolve(path or configured_agent_dir())
    if target == Path(target.anchor):
        return f"AI agent data folder {target} is the root of a disk. Set AGENT_DATA_DIR to a folder of its own."
    for name, place in protected_locations():
        if _overlaps(target, _resolve(place)):
            return (
                f"AI agent data folder {target} overlaps {name} ({place}). Agents will not start until "
                "AGENT_DATA_DIR points to a folder of its own (for example /agent-data beside the vault)."
            )
    return None


def move_legacy_agent_data(target: Path | None = None) -> dict:
    """Move ``VAULT_DIR/_agents`` into the agent data folder once. Never overwrites; logs what moved.

    Entries that already exist at the destination are left where they are and reported as ``kept``.
    """
    legacy = legacy_agent_dir()
    dest = target or configured_agent_dir()
    report: dict = {"from": str(legacy), "to": str(dest), "moved": [], "kept": [], "skipped_reason": None}
    if not legacy.is_dir() or legacy.is_symlink():
        report["skipped_reason"] = "no legacy folder"
        return report
    if _overlaps(_resolve(dest), _resolve(legacy)):
        report["skipped_reason"] = "the agent data folder is the legacy folder"
        return report
    problem = data_dir_problem(dest)
    if problem:
        report["skipped_reason"] = problem
        return report
    dest.mkdir(parents=True, exist_ok=True)
    _merge(legacy, dest, Path("."), report)
    try:
        legacy.rmdir()
    except OSError:
        pass  # something was kept because the destination already had it
    if report["moved"] or report["kept"]:
        logger.warning(
            "Moved AI agent data out of the vault: %s -> %s; moved %s; kept in place (already at destination) %s",
            legacy, dest, report["moved"] or "nothing", report["kept"] or "nothing",
        )
    return report


def _merge(src_root: Path, dest_root: Path, rel: Path, report: dict) -> None:
    for child in sorted((src_root / rel).iterdir()):
        rel_child = rel / child.name
        dest_child = dest_root / rel_child
        if not dest_child.exists() and not dest_child.is_symlink():
            shutil.move(str(child), str(dest_child))
            report["moved"].append(str(rel_child))
        elif child.is_dir() and not child.is_symlink() and dest_child.is_dir() and not dest_child.is_symlink():
            _merge(src_root, dest_root, rel_child, report)
            try:
                child.rmdir()
            except OSError:
                pass
        else:
            report["kept"].append(str(rel_child))
