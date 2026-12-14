"""In-app download, installation, and isolated sign-in for managed AI agent CLIs.

All downloaded binaries live under ``AGENT_DATA_DIR/<agent_id>/versions/<version>/`` and all
credentials live under ``AGENT_DATA_DIR/<agent_id>/home/`` — completely separate from any
pre-installed bundles or personal sign-ins on the host machine.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import signal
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

from caseorg_core.ai.models import AgentRuntimeConfig

from . import agent_data_dir, agent_runtime

logger = logging.getLogger(__name__)

CLAUDE_RELEASES_BASE = "https://downloads.claude.ai/claude-code-releases"
CODEX_LATEST_RELEASE_API = "https://api.github.com/repos/openai/codex/releases/latest"
USER_AGENT = "CortexCase-Desktop/0.9"
INSTALLABLE_AGENTS = frozenset({"claude", "codex"})

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_URL_RE = re.compile(r"https://[^\s\"'<>]+")
_DEVICE_CODE_RE = re.compile(r"\b([A-Z0-9]{4,5}-[A-Z0-9]{4,5})\b")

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


def _pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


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


def can_install_in_app(agent_id: str) -> bool:
    return (agent_id or "").strip().lower() in INSTALLABLE_AGENTS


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
        for rel in (agent_id, f"bin/{agent_id}", f"node_modules/.bin/{agent_id}"):
            bin_path = ver_dir / rel
            if bin_path.is_file() and os.access(bin_path, os.X_OK):
                resolved_ver = ver_dir.resolve().name
                return bin_path.resolve(), resolved_ver
    return None, None


def _activate_version(agent_id: str, version: str, staged_binary: Path) -> Path:
    versions_dir = _versions_dir(agent_id)
    safe_ver = re.sub(r"[^A-Za-z0-9._-]", "_", version.strip()) or "latest"
    target_dir = versions_dir / safe_ver
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    final_bin = target_dir / agent_id
    shutil.move(str(staged_binary), str(final_bin))
    os.chmod(final_bin, 0o755)

    current = versions_dir / "current"
    tmp_link = versions_dir / ".current.tmp"
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    os.symlink(safe_ver, tmp_link)
    os.replace(tmp_link, current)

    try:
        agent_runtime.cleanup_agent_storage("old_versions", cfg=AgentRuntimeConfig.load())
    except Exception:  # noqa: BLE001
        pass
    invalidate_auth_cache(agent_id)
    return final_bin.resolve()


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
    if not can_install_in_app(agent_id):
        raise AgentInstallError(f"{agent_id} does not support in-app installation.")
    root = agent_runtime.require_safe_data_dir()
    tmp_root = root / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=f"install-{agent_id}-", dir=tmp_root))

    def _progress(msg: str) -> None:
        _set_install_state(agent_id, {"status": "installing", "message": msg, "version": None})

    try:
        if agent_id == "claude":
            version, staged = _install_claude(stage_dir, _progress)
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
    if not can_install_in_app(agent_id):
        raise AgentInstallError(f"{agent_id} does not support in-app installation.")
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


def get_install_state(agent_id: str) -> dict[str, Any]:
    raw = _read_state_file("install", agent_id)
    if raw is None:
        with _LOCK:
            raw = _INSTALL_STATE.get(agent_id)
    if raw and raw.get("status") == "installing":
        owner_pid = raw.get("owner_pid")
        updated_at = float(raw.get("updated_at") or 0.0)
        stale = (owner_pid is not None and not _pid_alive(owner_pid)) or (
            updated_at > 0 and (time.time() - updated_at) > _STATE_STALE_SECONDS
        )
        if stale:
            return _set_install_state(agent_id, {"status": "idle", "message": "", "version": None})
    return _public_install_state(raw)


def uninstall_managed(agent_id: str) -> None:
    """Remove only the app-managed binary versions in AGENT_DATA_DIR/<agent>/versions."""
    cancel_login(agent_id)
    root = agent_runtime.require_safe_data_dir()
    versions_dir = (root / agent_id / "versions").resolve()
    if versions_dir.parent == (root / agent_id).resolve() and versions_dir.exists():
        shutil.rmtree(versions_dir)
    _set_install_state(agent_id, {"status": "idle", "message": "Removed app-managed install.", "version": None})
    invalidate_auth_cache(agent_id)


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


def invalidate_auth_cache(agent_id: str | None = None) -> None:
    with _LOCK:
        if agent_id is None:
            _AUTH_CACHE.clear()
        else:
            _AUTH_CACHE.pop(agent_id, None)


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
            (pid is not None and not _pid_alive(pid))
            or (owner_pid is not None and not _pid_alive(owner_pid))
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


def start_login(agent_id: str, *, api_key: str | None = None) -> dict[str, Any]:
    """Start an isolated sign-in for the app-managed ``claude`` or ``codex`` binary."""
    if not can_install_in_app(agent_id):
        raise AgentInstallError(f"{agent_id} does not support in-app sign-in.")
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
        and _pid_alive(disk_state.get("pid"))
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
