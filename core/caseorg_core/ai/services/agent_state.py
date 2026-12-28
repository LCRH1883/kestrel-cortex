"""What is known about each managed CLI's download and sign-in, in memory and in files other workers read.

The lock, the state tables and the sign-in cache exist once, here. Import from ``agent_installer.py``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from caseorg_core.platform import processes

from . import agent_data_dir

_LOCK = threading.Lock()
_INSTALL_STATE: dict[str, dict[str, Any]] = {}
_LOGIN_STATE: dict[str, dict[str, Any]] = {}
_LOGIN_PROCS: dict[str, subprocess.Popen[str]] = {}
_AUTH_CACHE: dict[str, tuple[float, tuple[Any, ...], dict[str, Any]]] = {}
_AUTH_CACHE_TTL_S = 15.0
_STATE_STALE_SECONDS = 1800.0


def _state_dir() -> Path | None:
    if agent_data_dir.data_dir_problem():
        return None
    path = agent_data_dir.configured_agent_dir() / "state"
    try:
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o700)
    except OSError:
        return None
    return path


def _state_file(kind: str, agent_id: str) -> Path | None:
    directory = _state_dir()
    if directory is None:
        return None
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", agent_id)
    return directory / f"{kind}-{safe_id}.json"


def _login_code_file(agent_id: str) -> Path | None:
    directory = _state_dir()
    if directory is None:
        return None
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", agent_id)
    return directory / f"login-code-{safe_id}.txt"


def _write_state_file(kind: str, agent_id: str, payload: dict[str, Any]) -> None:
    path = _state_file(kind, agent_id)
    if path is None:
        return
    enriched = dict(payload)
    enriched["updated_at"] = time.time()
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(enriched), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _read_state_file(kind: str, agent_id: str) -> dict[str, Any] | None:
    path = _state_file(kind, agent_id)
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _public_install_state(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not raw:
        return {"status": "idle", "message": "", "version": None}
    out = {
        "status": str(raw.get("status") or "idle"),
        "message": str(raw.get("message") or ""),
        "version": raw.get("version"),
    }
    if raw.get("binary_path"):
        out["binary_path"] = str(raw["binary_path"])
    return out


def _public_login_state(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not raw:
        return {
            "status": "idle",
            "verification_url": None,
            "user_code": None,
            "accepts_code": False,
            "message": "",
        }
    return {
        "status": str(raw.get("status") or "idle"),
        "verification_url": raw.get("verification_url"),
        "user_code": raw.get("user_code"),
        "accepts_code": bool(raw.get("accepts_code")),
        "message": str(raw.get("message") or ""),
    }


def _set_install_state(agent_id: str, state: dict[str, Any]) -> dict[str, Any]:
    stored = dict(state)
    if stored.get("status") == "installing":
        stored.setdefault("owner_pid", os.getpid())
    with _LOCK:
        _INSTALL_STATE[agent_id] = stored
    _write_state_file("install", agent_id, stored)
    return _public_install_state(stored)


def _set_login_state(agent_id: str, state: dict[str, Any]) -> dict[str, Any]:
    stored = dict(state)
    with _LOCK:
        _LOGIN_STATE[agent_id] = stored
    _write_state_file("login", agent_id, stored)
    return _public_login_state(stored)


class AgentInstallError(Exception):
    """Raised when downloading, installing, or authenticating a managed CLI fails."""


def get_install_state(agent_id: str) -> dict[str, Any]:
    raw = _read_state_file("install", agent_id)
    if raw is None:
        with _LOCK:
            raw = _INSTALL_STATE.get(agent_id)
    if raw and raw.get("status") == "installing":
        owner_pid = raw.get("owner_pid")
        updated_at = float(raw.get("updated_at") or 0.0)
        stale = (owner_pid is not None and not processes.is_running(owner_pid)) or (
            updated_at > 0 and (time.time() - updated_at) > _STATE_STALE_SECONDS
        )
        if stale:
            return _set_install_state(agent_id, {"status": "idle", "message": "", "version": None})
    return _public_install_state(raw)


def invalidate_auth_cache(agent_id: str | None = None) -> None:
    with _LOCK:
        if agent_id is None:
            _AUTH_CACHE.clear()
        else:
            _AUTH_CACHE.pop(agent_id, None)


def get_login_session(agent_id: str) -> dict[str, Any]:
    raw = _read_state_file("login", agent_id)
    if raw is None:
        with _LOCK:
            raw = _LOGIN_STATE.get(agent_id)
    if raw and raw.get("status") == "pending":
        pid = raw.get("pid")
        owner_pid = raw.get("owner_pid")
        updated_at = float(raw.get("updated_at") or 0.0)
        stale = (
            (pid is not None and not processes.is_running(pid))
            or (owner_pid is not None and not processes.is_running(owner_pid))
            or (updated_at > 0 and (time.time() - updated_at) > _STATE_STALE_SECONDS)
        )
        if stale:
            return _set_login_state(
                agent_id,
                {
                    "status": "idle",
                    "verification_url": None,
                    "user_code": None,
                    "accepts_code": False,
                    "message": "",
                },
            )
    return _public_login_state(raw)
