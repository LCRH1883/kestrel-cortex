"""The isolated sign-in of a managed CLI: checking it, cancelling it, sending a pasted code, and signing out.

Starting a sign-in is ``agent_installer.start_login``. Import from ``agent_installer.py``.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from caseorg_core.platform import processes

from . import agent_data_dir, agent_runtime
from .agent_state import (
    _AUTH_CACHE, _AUTH_CACHE_TTL_S, _LOCK, _LOGIN_PROCS, AgentInstallError, _login_code_file, _read_state_file,
    _set_login_state, get_login_session, invalidate_auth_cache,
)
from .agent_versions import detect_managed_binary

logger = logging.getLogger(__name__)


def _isolated_auth_env(agent_id: str) -> dict[str, str]:
    home = agent_runtime.agent_home_dir(agent_id)
    locale = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"),
        "HOME": str(home),
        "LANG": locale,
        "LC_ALL": locale,
        "NO_COLOR": "1",
    }
    if agent_id == "claude":
        env["CLAUDE_CONFIG_DIR"] = str(home)
    elif agent_id == "codex":
        env["CODEX_HOME"] = str(home)
    return env


def _auth_fingerprint(agent_id: str) -> tuple[Any, ...]:
    env_key_map = {"claude": "ANTHROPIC_API_KEY", "codex": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
    env_key = env_key_map.get(agent_id, "")
    has_env = bool(env_key and (os.environ.get(env_key) or "").strip())
    binary, ver = detect_managed_binary(agent_id)
    markers: list[Any] = [has_env, str(binary) if binary else None, ver]
    if not agent_data_dir.data_dir_problem():
        home = agent_data_dir.configured_agent_dir() / agent_id / "home"
        rel_files = (
            ("auth.json",)
            if agent_id == "codex"
            else (".credentials.json", ".claude.json")
            if agent_id == "claude"
            else ()
        )
        for rel in rel_files:
            fp = home / rel
            try:
                st = fp.stat()
                markers.append((rel, st.st_mtime_ns, st.st_size))
            except OSError:
                markers.append((rel, None, None))
    return tuple(markers)


def check_auth_status(agent_id: str, *, force: bool = False) -> dict[str, Any]:
    """Check whether the isolated AGENT_DATA_DIR/<agent>/home is signed in (or env API key is set)."""
    now = time.monotonic()
    fingerprint = _auth_fingerprint(agent_id)
    if not force:
        with _LOCK:
            cached = _AUTH_CACHE.get(agent_id)
            if cached and cached[1] == fingerprint and (now - cached[0]) < _AUTH_CACHE_TTL_S:
                return dict(cached[2])

    result = _probe_auth_status(agent_id)
    with _LOCK:
        _AUTH_CACHE[agent_id] = (now, _auth_fingerprint(agent_id), result)
    return dict(result)


def _probe_auth_status(agent_id: str) -> dict[str, Any]:
    env_key_map = {"claude": "ANTHROPIC_API_KEY", "codex": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
    env_key = env_key_map.get(agent_id, "")
    if env_key and (os.environ.get(env_key) or "").strip():
        return {"signed_in": True, "method": "env_api_key", "detail": f"Using {env_key}"}

    binary, _ver = detect_managed_binary(agent_id)
    if binary is None:
        return {"signed_in": False, "method": "none", "detail": "Not installed in Cortex Case"}

    env = _isolated_auth_env(agent_id)
    home = Path(env["HOME"])

    if agent_id == "codex":
        auth_file = home / "auth.json"
        if not auth_file.is_file():
            return {"signed_in": False, "method": "none", "detail": "Not signed in"}
        try:
            proc = subprocess.run(
                [str(binary), "-c", 'cli_auth_credentials_store="file"', "login", "status"],
                env=env,
                capture_output=True,
                text=True,
                timeout=8,
            )
            detail = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"signed_in": True, "method": "codex_home", "detail": detail or "Signed in"}
        except Exception as exc:  # noqa: BLE001
            logger.debug("codex login status failed: %s", exc)
        return {"signed_in": False, "method": "none", "detail": "Not signed in"}

    if agent_id == "claude":
        try:
            proc = subprocess.run(
                [str(binary), "auth", "status", "--json"],
                env=env,
                capture_output=True,
                text=True,
                timeout=8,
            )
            data = json.loads((proc.stdout or "").strip() or "{}")
            if data.get("loggedIn"):
                method = str(data.get("authMethod") or "claudeai")
                email = str(data.get("email") or "").strip()
                detail = f"Signed in ({email})" if email else f"Signed in ({method})"
                return {"signed_in": True, "method": method, "detail": detail}
        except Exception as exc:  # noqa: BLE001
            logger.debug("claude auth status failed: %s", exc)
        return {"signed_in": False, "method": "none", "detail": "Not signed in"}

    return {"signed_in": False, "method": "none", "detail": "Not signed in"}


def cancel_login(agent_id: str) -> dict[str, Any]:
    disk_state = _read_state_file("login", agent_id)
    with _LOCK:
        proc = _LOGIN_PROCS.pop(agent_id, None)
    _set_login_state(
        agent_id,
        {
            "status": "idle",
            "verification_url": None,
            "user_code": None,
            "accepts_code": False,
            "message": "",
        },
    )
    code_file = _login_code_file(agent_id)
    if code_file is not None:
        try:
            code_file.unlink(missing_ok=True)
        except OSError:
            pass
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    elif disk_state and disk_state.get("status") == "pending":
        other_pid = disk_state.get("pid")
        if isinstance(other_pid, int) and other_pid > 0 and other_pid != os.getpid():
            try:
                os.kill(other_pid, signal.SIGTERM)
            except OSError:
                pass
    return get_login_session(agent_id)


def submit_login_code(agent_id: str, code: str) -> dict[str, Any]:
    """Send a pasted OAuth code to an in-flight Claude login subprocess (works across Gunicorn workers)."""
    clean = (code or "").strip()
    if not clean:
        raise AgentInstallError("Enter the code shown in your browser.")
    with _LOCK:
        proc = _LOGIN_PROCS.get(agent_id)
    if proc is not None and proc.poll() is None and proc.stdin is not None:
        try:
            proc.stdin.write(f"{clean}\n")
            proc.stdin.flush()
        except OSError as exc:
            raise AgentInstallError(f"Could not submit code: {exc}") from exc
        return get_login_session(agent_id)

    disk_state = _read_state_file("login", agent_id)
    if (
        disk_state
        and disk_state.get("status") == "pending"
        and disk_state.get("accepts_code")
        and processes.is_running(disk_state.get("pid"))
    ):
        code_file = _login_code_file(agent_id)
        if code_file is not None:
            tmp = code_file.with_suffix(f".{os.getpid()}.tmp")
            try:
                tmp.write_text(clean, encoding="utf-8")
                os.chmod(tmp, 0o600)
                os.replace(tmp, code_file)
                return get_login_session(agent_id)
            except OSError as exc:
                raise AgentInstallError(f"Could not submit code: {exc}") from exc

    raise AgentInstallError("No active sign-in prompt is waiting for a code.")


def logout_managed(agent_id: str) -> dict[str, Any]:
    """Sign out of the isolated AGENT_DATA_DIR/<agent>/home without touching host credentials."""
    cancel_login(agent_id)
    binary, _ver = detect_managed_binary(agent_id)
    env = _isolated_auth_env(agent_id)
    home = Path(env["HOME"])

    if binary is not None:
        cmd = (
            [str(binary), "-c", 'cli_auth_credentials_store="file"', "logout"]
            if agent_id == "codex"
            else [str(binary), "auth", "logout"]
            if agent_id == "claude"
            else None
        )
        if cmd:
            try:
                subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
            except Exception:  # noqa: BLE001
                pass

    for rel in ("auth.json", ".credentials.json"):
        p = home / rel
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass

    invalidate_auth_cache(agent_id)
    return check_auth_status(agent_id, force=True)
