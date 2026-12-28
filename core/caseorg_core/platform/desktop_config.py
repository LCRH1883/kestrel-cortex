"""Pure helpers for desktop/server mode configuration derivation.

Used by ``config/settings.py`` and unit-tested directly without mutating process state.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1", "app")
DEFAULT_CSRF_TRUSTED_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def resolve_mode(environ: Mapping[str, str]) -> str:
    """Return ``desktop`` or ``server`` from ``CASEORG_MODE``, falling back to ``CASEORG_EDITION``."""
    raw = (environ.get("CASEORG_MODE") or environ.get("CASEORG_EDITION") or "server").strip().lower()
    return raw if raw in ("desktop", "server") else "server"


def resolve_network_share(environ: Mapping[str, str]) -> bool:
    """True in the desktop app's share process (``CASEORG_NETWORK_SHARE=1``); the server edition ignores it."""
    asked = (environ.get("CASEORG_NETWORK_SHARE") or "").strip().lower() in ("1", "true", "yes")
    return asked and resolve_mode(environ) == "desktop"


def normalize_base_path(raw: str | None) -> str:
    """Normalize ``BASE_PATH`` to ``/`` or ``/<segment>`` with no trailing slash."""
    cleaned = (raw or "").strip()
    if not cleaned or cleaned == "/":
        return "/"
    trimmed = cleaned.strip("/")
    return f"/{trimmed}" if trimmed else "/"


def derive_data_paths(environ: Mapping[str, str], repo_root: Path) -> dict[str, Path | str | None]:
    """Derive ``VAULT_DIR``, ``BACKUP_DIR``, ``AGENT_DATA_DIR``, and ``RESTORE_POINT_DIR``.

    When ``DATA_DIR`` is set, each directory defaults beneath it unless explicitly overridden
    by its own environment variable. When ``DATA_DIR`` is unset, existing server defaults are
    preserved untouched.
    """
    raw_data_dir = (environ.get("DATA_DIR") or "").strip()
    data_dir = Path(raw_data_dir) if raw_data_dir else None

    vault_env = (environ.get("VAULT_DIR") or "").strip()
    backup_env = (environ.get("BACKUP_DIR") or "").strip()
    agent_env = (environ.get("AGENT_DATA_DIR") or "").strip()
    restore_env = (environ.get("RESTORE_POINT_DIR") or "").strip()

    if data_dir is not None:
        vault_dir = Path(vault_env) if vault_env else data_dir / "vault"
        backup_dir = Path(backup_env) if backup_env else data_dir / "backups"
        agent_data_dir = Path(agent_env) if agent_env else data_dir / "agent-data"
        restore_point_dir: str | None = restore_env or str(data_dir / "restore-points")
    else:
        vault_dir = Path(vault_env) if vault_env else repo_root / "vault"
        backup_dir = Path(backup_env) if backup_env else vault_dir / "_backups"
        agent_data_dir = Path(agent_env) if agent_env else vault_dir.parent / "agent-data"
        restore_point_dir = restore_env or None

    return {
        "DATA_DIR": data_dir,
        "VAULT_DIR": vault_dir,
        "BACKUP_DIR": backup_dir,
        "AGENT_DATA_DIR": agent_data_dir,
        "RESTORE_POINT_DIR": restore_point_dir,
    }


def derive_hosts_and_origins(environ: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """Derive ``ALLOWED_HOSTS`` and ``CSRF_TRUSTED_ORIGINS``, incorporating ``PUBLIC_URL`` when set."""
    public_url = (environ.get("PUBLIC_URL") or "").strip()
    parsed = urlparse(public_url) if public_url else None
    pub_host = parsed.hostname if (parsed and parsed.hostname) else None
    pub_origin = f"{parsed.scheme}://{parsed.netloc}" if (parsed and parsed.scheme and parsed.netloc) else None

    raw_hosts = (environ.get("DJANGO_ALLOWED_HOSTS") or "").strip()
    if raw_hosts:
        allowed_hosts = [h.strip() for h in raw_hosts.split(",") if h.strip()]
    else:
        allowed_hosts = list(DEFAULT_ALLOWED_HOSTS)
        if pub_host and pub_host not in allowed_hosts:
            allowed_hosts.append(pub_host)

    raw_origins = (environ.get("DJANGO_CSRF_TRUSTED_ORIGINS") or "").strip()
    if raw_origins:
        csrf_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    else:
        csrf_origins = list(DEFAULT_CSRF_TRUSTED_ORIGINS)
        if pub_origin and pub_origin not in csrf_origins:
            csrf_origins.append(pub_origin)

    return allowed_hosts, csrf_origins


def resolve_web_dist_dir(environ: Mapping[str, str]) -> Path | None:
    """Return ``Path(CASEORG_WEB_DIST_DIR)`` when configured, else ``None``."""
    raw = (environ.get("CASEORG_WEB_DIST_DIR") or "").strip()
    return Path(raw) if raw else None


def has_web_dist(web_dist_dir: Path | None) -> bool:
    """Return True when ``web_dist_dir`` exists and contains ``index.html``."""
    return bool(web_dist_dir and web_dist_dir.is_dir() and (web_dist_dir / "index.html").is_file())
