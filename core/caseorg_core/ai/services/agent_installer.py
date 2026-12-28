"""In-app download, installation, and isolated sign-in for managed AI agent CLIs.

All downloaded binaries live under ``AGENT_DATA_DIR/<agent_id>/versions/<version>/`` and all
credentials live under ``AGENT_DATA_DIR/<agent_id>/home/`` — completely separate from any
pre-installed bundles or personal sign-ins on the host machine.

What is known about each CLI is in ``agent_state.py``, its versions in ``agent_versions.py`` and the rest of the
sign-in in ``agent_sign_in.py``. Import from here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from django.conf import settings

from . import agent_data_dir, agent_launch, agent_runtime, gemini_cli  # noqa: F401 - reached through this module
from .agent_sign_in import (  # noqa: F401
    _auth_fingerprint, _isolated_auth_env, _probe_auth_status, cancel_login, check_auth_status, logout_managed,
    submit_login_code,
)
from .agent_state import (  # noqa: F401
    _AUTH_CACHE, _AUTH_CACHE_TTL_S, _INSTALL_STATE, _LOCK, _LOGIN_PROCS, _LOGIN_STATE, _STATE_STALE_SECONDS,
    AgentInstallError, _login_code_file, _public_install_state, _public_login_state, _read_state_file,
    _set_install_state, _set_login_state, _state_dir, _state_file, _write_state_file, get_install_state,
    get_login_session, invalidate_auth_cache,
)
from .agent_versions import (  # noqa: F401
    _activate_version, _binary_in, _point_current_at, _versions_dir, detect_managed_binary, kept_versions, use_version,
)

logger = logging.getLogger(__name__)

CLAUDE_RELEASES_BASE = "https://downloads.claude.ai/claude-code-releases"
CODEX_LATEST_RELEASE_API = "https://api.github.com/repos/openai/codex/releases/latest"
USER_AGENT = "CortexCase-Desktop/0.9"
INSTALLABLE_AGENTS = frozenset({"claude", "codex", "gemini"})

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_URL_RE = re.compile(r"https://[^\s\"'<>]+")
_DEVICE_CODE_RE = re.compile(r"\b([A-Z0-9]{4,5}-[A-Z0-9]{4,5})\b")


def can_install_in_app(agent_id: str) -> bool:
    return sys.platform != "win32" and (agent_id or "").strip().lower() in INSTALLABLE_AGENTS


def _require_in_app(agent_id: str, what: str) -> None:
    if sys.platform == "win32":
        raise AgentInstallError(agent_launch.WINDOWS_REFUSED)
    if not can_install_in_app(agent_id):
        raise AgentInstallError(f"{agent_id} does not support in-app {what}.")


def _platform_info() -> tuple[str, str]:
    sys_name = sys.platform
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        arch = "arm64"
    elif machine in ("x86_64", "amd64"):
        arch = "x64"
    else:
        raise AgentInstallError(f"Unsupported CPU architecture: {machine}")
    if sys_name == "darwin":
        return "darwin", arch
    if sys_name.startswith("linux"):
        return "linux", arch
    raise AgentInstallError(f"In-app CLI installation is not yet supported on {sys_name}.")


def _http_get_bytes(url: str, *, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise AgentInstallError(f"Download failed (HTTP {exc.code}) from {url}.") from exc
    except urllib.error.URLError as exc:
        raise AgentInstallError(f"Network error contacting {url}: {exc.reason}") from exc


def _http_download_file(url: str, dest: Path, *, expected_sha256: str | None = None, timeout: int = 300) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    hasher = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as fh:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
                fh.write(chunk)
    except urllib.error.HTTPError as exc:
        raise AgentInstallError(f"Download failed (HTTP {exc.code}).") from exc
    except urllib.error.URLError as exc:
        raise AgentInstallError(f"Download failed: {exc.reason}") from exc

    digest = hasher.hexdigest()
    if expected_sha256:
        want = expected_sha256.removeprefix("sha256:").strip().lower()
        if digest != want:
            raise AgentInstallError("Downloaded file failed SHA-256 checksum verification.")
    return digest


def _install_claude(stage_dir: Path, progress_cb) -> tuple[str, Path]:
    os_name, arch = _platform_info()
    platform_key = f"{os_name}-{arch}"
    progress_cb("Fetching latest Claude Code release info…")
    version = _http_get_bytes(f"{CLAUDE_RELEASES_BASE}/latest").decode("utf-8").strip()
    if not version or "/" in version or ".." in version:
        raise AgentInstallError("Invalid Claude Code version returned by release server.")

    manifest = json.loads(_http_get_bytes(f"{CLAUDE_RELEASES_BASE}/{version}/manifest.json").decode("utf-8"))
    plat = (manifest.get("platforms") or {}).get(platform_key)
    if not plat or not plat.get("binary"):
        raise AgentInstallError(f"No Claude Code binary published for {platform_key}.")

    binary_name = str(plat["binary"])
    checksum = str(plat.get("checksum") or "")
    url = f"{CLAUDE_RELEASES_BASE}/{version}/{platform_key}/{binary_name}"
    progress_cb(f"Downloading Claude Code v{version}…")
    staged = stage_dir / "claude"
    _http_download_file(url, staged, expected_sha256=checksum or None)
    return version, staged


def _install_codex(stage_dir: Path, progress_cb) -> tuple[str, Path]:
    os_name, arch = _platform_info()
    target_map = {
        ("darwin", "arm64"): "aarch64-apple-darwin",
        ("darwin", "x64"): "x86_64-apple-darwin",
        ("linux", "arm64"): "aarch64-unknown-linux-musl",
        ("linux", "x64"): "x86_64-unknown-linux-musl",
    }
    target = target_map.get((os_name, arch))
    if not target:
        raise AgentInstallError(f"No Codex CLI standalone binary for {os_name}-{arch}.")

    progress_cb("Fetching latest Codex CLI release info…")
    release = json.loads(_http_get_bytes(CODEX_LATEST_RELEASE_API).decode("utf-8"))
    tag = str(release.get("tag_name") or "").strip()
    version = tag.removeprefix("rust-v").removeprefix("v") or "latest"
    asset_name = f"codex-{target}.tar.gz"
    asset = next((a for a in (release.get("assets") or []) if a.get("name") == asset_name), None)
    if not asset or not asset.get("browser_download_url"):
        raise AgentInstallError(f"Could not find {asset_name} in the latest Codex release.")

    progress_cb(f"Downloading Codex CLI v{version}…")
    tar_path = stage_dir / asset_name
    _http_download_file(
        str(asset["browser_download_url"]),
        tar_path,
        expected_sha256=str(asset.get("digest") or "") or None,
    )

    progress_cb(f"Extracting Codex CLI v{version}…")
    staged = stage_dir / "codex"
    with tarfile.open(tar_path, "r:gz") as tf:
        bin_member = None
        for member in tf.getmembers():
            if not member.isfile():
                continue
            name = Path(member.name).name
            if name == "codex" or name == f"codex-{target}":
                bin_member = member
                break
        if bin_member is None:
            raise AgentInstallError("Codex archive did not contain the expected codex binary.")
        src = tf.extractfile(bin_member)
        if src is None:
            raise AgentInstallError("Could not read codex binary from archive.")
        with src, staged.open("wb") as out:
            shutil.copyfileobj(src, out)
    return version, staged


def install_managed_sync(agent_id: str) -> dict[str, Any]:
    """Download and install an isolated copy of ``agent_id`` into ``AGENT_DATA_DIR/<agent>/versions``."""
    _require_in_app(agent_id, "installation")
    if agent_id == gemini_cli.AGENT_ID and (reused := gemini_cli.reuse_installed()) is not None:
        return reused
    root = agent_runtime.require_safe_data_dir()
    tmp_root = root / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=f"install-{agent_id}-", dir=tmp_root))

    def _progress(msg: str) -> None:
        _set_install_state(agent_id, {"status": "installing", "message": msg, "version": None})

    try:
        if agent_id == "claude":
            version, staged = _install_claude(stage_dir, _progress)
        elif agent_id == gemini_cli.AGENT_ID:
            version, staged = gemini_cli.stage(stage_dir, _progress)
        else:
            version, staged = _install_codex(stage_dir, _progress)
        _progress(f"Activating {agent_id} v{version}…")
        binary = _activate_version(agent_id, version, staged)
        state = {
            "status": "installed",
            "message": f"Installed v{version}.",
            "version": version,
            "binary_path": str(binary),
        }
        return _set_install_state(agent_id, state)
    except Exception as exc:
        err = {"status": "error", "message": str(exc), "version": None}
        _set_install_state(agent_id, err)
        raise
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def start_install(agent_id: str) -> dict[str, Any]:
    """Start an asynchronous download + install into AGENT_DATA_DIR/<agent>/versions."""
    _require_in_app(agent_id, "installation")
    agent_runtime.require_safe_data_dir()
    cur = get_install_state(agent_id)
    if cur.get("status") == "installing":
        return cur
    _set_install_state(agent_id, {"status": "installing", "message": "Starting download…", "version": None})

    def _worker() -> None:
        try:
            install_managed_sync(agent_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Managed install failed for %s: %s", agent_id, exc)

    threading.Thread(target=_worker, name=f"install-{agent_id}", daemon=True).start()
    return get_install_state(agent_id)


def uninstall_managed(agent_id: str) -> None:
    """Remove only the app-managed binary versions in AGENT_DATA_DIR/<agent>/versions."""
    cancel_login(agent_id)
    root = agent_runtime.require_safe_data_dir()
    versions_dir = (root / agent_id / "versions").resolve()
    if versions_dir.parent == (root / agent_id).resolve() and versions_dir.exists():
        shutil.rmtree(versions_dir)
    _set_install_state(agent_id, {"status": "idle", "message": "Removed app-managed install.", "version": None})
    invalidate_auth_cache(agent_id)


def start_login(agent_id: str, *, api_key: str | None = None) -> dict[str, Any]:
    """Start an isolated sign-in for the app-managed ``claude`` or ``codex`` binary."""
    _require_in_app(agent_id, "sign-in")
    if agent_id == gemini_cli.AGENT_ID:
        raise AgentInstallError(gemini_cli.NO_SIGN_IN)
    binary, _ver = detect_managed_binary(agent_id)
    if binary is None:
        raise AgentInstallError(f"Download and install {agent_id} in Cortex Case before signing in.")

    cancel_login(agent_id)
    env = _isolated_auth_env(agent_id)

    clean_key = (api_key or "").strip()
    if clean_key:
        if agent_id != "codex":
            raise AgentInstallError("Direct API-key login is supported for Codex CLI; use browser sign-in for Claude.")
        proc = subprocess.run(
            [str(binary), "-c", 'cli_auth_credentials_store="file"', "login", "--with-api-key"],
            input=f"{clean_key}\n",
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        invalidate_auth_cache(agent_id)
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout or "Codex API key login failed.").strip()
            raise AgentInstallError(msg[:300])
        return _set_login_state(
            agent_id,
            {
                "status": "completed",
                "verification_url": None,
                "user_code": None,
                "accepts_code": False,
                "message": "Signed in with API key.",
            },
        )

    if agent_id == "codex":
        cmd = [str(binary), "-c", 'cli_auth_credentials_store="file"', "login", "--device-auth"]
        accepts_code = False
    else:
        cmd = [str(binary), "auth", "login"]
        accepts_code = True

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    initial = {
        "status": "pending",
        "verification_url": None,
        "user_code": None,
        "accepts_code": accepts_code,
        "message": "Starting sign-in…",
        "pid": proc.pid,
        "owner_pid": os.getpid(),
    }
    with _LOCK:
        _LOGIN_PROCS[agent_id] = proc
    _set_login_state(agent_id, initial)

    def _code_watcher() -> None:
        code_file = _login_code_file(agent_id)
        if code_file is None or not accepts_code:
            return
        while proc.poll() is None:
            if code_file.is_file():
                try:
                    pasted = code_file.read_text(encoding="utf-8").strip()
                    code_file.unlink(missing_ok=True)
                    if pasted and proc.stdin is not None:
                        proc.stdin.write(f"{pasted}\n")
                        proc.stdin.flush()
                except OSError:
                    pass
            time.sleep(0.2)

    def _reader() -> None:
        captured_lines: list[str] = []
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                clean = _ANSI_RE.sub("", raw).strip()
                if not clean:
                    continue
                captured_lines.append(clean)
                url_match = _URL_RE.search(clean)
                code_match = _DEVICE_CODE_RE.search(clean) if agent_id == "codex" else None
                updated: dict[str, Any] | None = None
                with _LOCK:
                    cur = _LOGIN_STATE.get(agent_id)
                    if not cur or cur.get("status") != "pending" or cur.get("pid") != proc.pid:
                        continue
                    changed = False
                    if url_match and not cur.get("verification_url"):
                        url = url_match.group(0).rstrip(".,)")
                        cur["verification_url"] = url
                        changed = True
                        if (
                            agent_id == "codex"
                            and sys.platform == "darwin"
                            and getattr(settings, "CASEORG_MODE", "") == "desktop"
                            and url.startswith("https://auth.openai.com/")
                        ):
                            try:
                                subprocess.Popen(["/usr/bin/open", url])
                            except OSError:
                                pass
                    if code_match and not cur.get("user_code"):
                        cur["user_code"] = code_match.group(1)
                        changed = True
                    if cur.get("verification_url") and (cur.get("user_code") or agent_id == "claude"):
                        if cur.get("message") != "Finish signing in via your browser.":
                            cur["message"] = "Finish signing in via your browser."
                            changed = True
                    if changed:
                        updated = dict(cur)
                if updated is not None:
                    _write_state_file("login", agent_id, updated)
            rc = proc.wait(timeout=15)
        except Exception as exc:  # noqa: BLE001
            rc = 1
            captured_lines.append(str(exc))

        invalidate_auth_cache(agent_id)
        final_state: dict[str, Any] | None = None
        with _LOCK:
            if _LOGIN_PROCS.get(agent_id) is proc:
                _LOGIN_PROCS.pop(agent_id, None)
            cur = _LOGIN_STATE.get(agent_id)
            if cur and cur.get("status") == "pending" and cur.get("pid") == proc.pid:
                if rc == 0:
                    final_state = {
                        "status": "completed",
                        "verification_url": None,
                        "user_code": None,
                        "accepts_code": False,
                        "message": "Signed in.",
                    }
                else:
                    tail = captured_lines[-1] if captured_lines else "Sign-in did not complete."
                    final_state = {
                        "status": "error",
                        "verification_url": None,
                        "user_code": None,
                        "accepts_code": False,
                        "message": tail[:300],
                    }
                _LOGIN_STATE[agent_id] = final_state
        if final_state is not None:
            _write_state_file("login", agent_id, final_state)

    if accepts_code:
        threading.Thread(target=_code_watcher, name=f"login-code-{agent_id}", daemon=True).start()
    threading.Thread(target=_reader, name=f"login-{agent_id}", daemon=True).start()
    # Wait briefly (~2s) so the verification URL & code are usually already populated on first response.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        st = get_login_session(agent_id)
        if st["status"] != "pending" or (st["verification_url"] and (st["user_code"] or agent_id == "claude")):
            return st
        time.sleep(0.1)
    return get_login_session(agent_id)
