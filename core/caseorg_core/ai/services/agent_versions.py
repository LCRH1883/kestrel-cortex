"""The versions of a managed CLI on this computer: which is in use, which are kept, and switching between them.

Import from ``agent_installer.py``.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from caseorg_core.ai.models import AgentRuntimeConfig

from . import agent_data_dir, agent_runtime
from .agent_state import AgentInstallError, _set_install_state, get_install_state, invalidate_auth_cache


def _versions_dir(agent_id: str) -> Path:
    root = agent_runtime.require_safe_data_dir()
    path = root / agent_id / "versions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def detect_managed_binary(agent_id: str) -> tuple[Path | None, str | None]:
    """Return (binary_path, version) strictly from AGENT_DATA_DIR/<agent>/versions, ignoring host PATH."""
    if agent_data_dir.data_dir_problem():
        return None, None
    versions_dir = agent_data_dir.configured_agent_dir() / agent_id / "versions"
    if not versions_dir.is_dir():
        return None, None

    candidates: list[Path] = []
    current = versions_dir / "current"
    if current.exists():
        candidates.append(current)
    children = sorted(
        (p for p in versions_dir.iterdir() if p.is_dir() and p.name != "current"),
        key=lambda p: p.name,
        reverse=True,
    )
    candidates.extend(children)
    for ver_dir in candidates:
        bin_path = _binary_in(ver_dir, agent_id)
        if bin_path is not None:
            return bin_path.resolve(), ver_dir.resolve().name
    return None, None


def _binary_in(version_dir: Path, agent_id: str) -> Path | None:
    for rel in (agent_id, f"bin/{agent_id}", f"node_modules/.bin/{agent_id}"):
        bin_path = version_dir / rel
        if bin_path.is_file() and os.access(bin_path, os.X_OK):
            return bin_path
    return None


def kept_versions(agent_id: str) -> list[str]:
    """Versions still on this computer that are not in use, the most recently installed first."""
    _binary, active = detect_managed_binary(agent_id)
    if active is None:
        return []
    versions_dir = agent_data_dir.configured_agent_dir() / agent_id / "versions"
    kept = [p for p in versions_dir.iterdir()
            if not p.is_symlink() and p.is_dir() and p.name != active and _binary_in(p, agent_id)]
    return [p.name for p in sorted(kept, key=lambda p: p.stat().st_mtime, reverse=True)]


def use_version(agent_id: str, version: str) -> dict[str, Any]:
    """Switch to a version already on this computer. Nothing is downloaded or removed, and a run under way goes on."""
    if get_install_state(agent_id).get("status") == "installing":
        raise AgentInstallError("Wait for the download to finish first.")
    if version not in kept_versions(agent_id):
        raise AgentInstallError("That version is no longer on this computer.")
    _point_current_at(_versions_dir(agent_id), version)
    invalidate_auth_cache(agent_id)
    return _set_install_state(agent_id, {"status": "installed", "message": f"Using v{version}.", "version": version})


def _point_current_at(versions_dir: Path, version: str) -> None:
    tmp_link = versions_dir / ".current.tmp"
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    os.symlink(version, tmp_link)
    os.replace(tmp_link, versions_dir / "current")


def _activate_version(agent_id: str, version: str, staged_binary: Path) -> Path:
    versions_dir = _versions_dir(agent_id)
    safe_ver = re.sub(r"[^A-Za-z0-9._-]", "_", version.strip()) or "latest"
    target_dir = versions_dir / safe_ver
    if target_dir.exists():
        shutil.rmtree(target_dir)
    final_bin = target_dir / agent_id
    if staged_binary.is_dir():  # a whole version folder (Gemini CLI with its Node.js)
        os.rename(staged_binary, target_dir)
    else:
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged_binary), str(final_bin))
        os.chmod(final_bin, 0o755)

    _point_current_at(versions_dir, safe_ver)

    try:
        agent_runtime.cleanup_agent_storage("old_versions", cfg=AgentRuntimeConfig.load())
    except Exception:  # noqa: BLE001
        pass
    invalidate_auth_cache(agent_id)
    return final_bin.resolve()
