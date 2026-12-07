"""Isolated storage, sandbox launch specs, and selective cleanup for managed AI CLIs."""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils import timezone

from caseorg_core.ai.models import AgentRuntimeConfig

CLEANUP_SCHEDULE_NAME = "ai-agent-storage-cleanup"
CLEANUP_SCHEDULE_FUNC = "caseorg_core.ai.services.agent_runtime.run_scheduled_cleanup"
ACTIVE_MARKER = ".active"
STALE_ACTIVE_SECONDS = 24 * 3600
_SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


@dataclass(frozen=True)
class CliStorageSpec:
    agent_id: str
    display_name: str
    home_env_var: str
    protected_paths: tuple[str, ...]
    prunable_paths: tuple[str, ...]
    ephemeral_note: str


CLI_SPECS: dict[str, CliStorageSpec] = {
    "claude": CliStorageSpec(
        agent_id="claude",
        display_name="Claude Code",
        home_env_var="CLAUDE_CONFIG_DIR",
        protected_paths=(
            ".credentials.json",
            "settings.json",
            ".claude.json",
            "plugins",
        ),
        prunable_paths=(
            "projects",
            "debug",
            "file-history",
            "shell-snapshots",
            "tasks",
            "todos",
            "history.jsonl",
        ),
        ephemeral_note="--no-session-persistence + CLAUDE_CODE_SKIP_PROMPT_HISTORY=1",
    ),
    "codex": CliStorageSpec(
        agent_id="codex",
        display_name="Codex CLI",
        home_env_var="CODEX_HOME",
        protected_paths=(
            "auth.json",
            "config.toml",
        ),
        prunable_paths=(
            "sessions",
            "history.jsonl",
            "log",
            "tmp",
            "archive",
        ),
        ephemeral_note="--ephemeral + [history] persistence = 'none'",
    ),
    "gemini": CliStorageSpec(
        agent_id="gemini",
        display_name="Gemini CLI",
        home_env_var="HOME",
        protected_paths=(
            ".gemini/oauth_creds.json",
            ".gemini/google_accounts.json",
            ".gemini/settings.json",
        ),
        prunable_paths=(
            ".gemini/tmp",
        ),
        ephemeral_note="Isolated HOME + NPM_CONFIG_CACHE; .gemini/tmp cleared after runs",
    ),
}

CLEANUP_SCOPES = frozenset({"scratch_and_caches", "transcripts", "old_versions", "auto_policy"})


class AgentRuntimeError(Exception):
    """Raised when an agent runtime or cleanup operation is invalid."""


def agent_data_root() -> Path:
    configured = getattr(settings, "AGENT_DATA_DIR", None)
    root = Path(configured) if configured else (Path(settings.VAULT_DIR) / "_agents")
    root.mkdir(parents=True, exist_ok=True)
    return root


def agent_home_dir(agent_id: str) -> Path:
    if agent_id not in CLI_SPECS:
        raise AgentRuntimeError(f"Unknown agent CLI: {agent_id}")
    path = agent_data_root() / agent_id / "home"
    path.mkdir(parents=True, exist_ok=True)
    return path


def create_run_scratch(run_id: str) -> Path:
    if not _SAFE_RUN_ID.match(run_id):
        raise AgentRuntimeError("Invalid run identifier.")
    scratch_root = (agent_data_root() / "scratch").resolve()
    scratch_root.mkdir(parents=True, exist_ok=True)
    run_dir = (scratch_root / run_id).resolve()
    if run_dir.parent != scratch_root:
        raise AgentRuntimeError("Invalid scratch path.")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / ACTIVE_MARKER).write_text(str(os.getpid()), encoding="utf-8")
    return run_dir


def cleanup_run_scratch(run_id: str) -> int:
    if not _SAFE_RUN_ID.match(run_id):
        return 0
    scratch_root = (agent_data_root() / "scratch").resolve()
    run_dir = (scratch_root / run_id).resolve()
    if run_dir.parent != scratch_root or not run_dir.exists():
        return 0
    freed = _path_size_bytes(run_dir)
    shutil.rmtree(run_dir, ignore_errors=True)
    return freed


def build_cli_launch_spec(
    agent_id: str,
    run_id: str,
    *,
    scratch_dir: Path,
    allow_file_tools: bool = False,
    allow_web_search: bool = False,
    persist_session: bool | None = None,
    cfg: AgentRuntimeConfig | None = None,
) -> dict[str, Any]:
    """Build a scrubbed env and confined CLI flags for a single agent run.

    Requested capabilities are clamped against ``AgentRuntimeConfig`` so a caller
    cannot bypass the operator's Settings policy.
    """
    if agent_id not in CLI_SPECS:
        raise AgentRuntimeError(f"Unknown agent CLI: {agent_id}")
    policy = cfg or AgentRuntimeConfig.load()
    eff_file_tools = bool(allow_file_tools and policy.allow_scratch_file_tools)
    eff_web_search = bool(allow_web_search and policy.allow_web_search)
    eff_persist = policy.persist_cli_sessions if persist_session is None else bool(persist_session and policy.persist_cli_sessions)

    root = agent_data_root()
    home = agent_home_dir(agent_id)
    tmp_dir = root / "tmp"
    cache_root = root / "cache"
    npm_cache = cache_root / "npm"
    xdg_cache = cache_root / "xdg"
    for d in (tmp_dir, npm_cache, xdg_cache):
        d.mkdir(parents=True, exist_ok=True)

    # Scrubbed environment: never inherit Django/DB secrets, VAULT_DIR or BACKUP_DIR.
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "HOME": str(home),
        "TMPDIR": str(tmp_dir),
        "XDG_CACHE_HOME": str(xdg_cache),
        "NPM_CONFIG_CACHE": str(npm_cache),
        "CORTEX_AGENT_RUN_ID": run_id,
    }

    flags: list[str] = []
    if agent_id == "claude":
        env["CLAUDE_CONFIG_DIR"] = str(home)
        if not eff_persist:
            env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
            flags.append("--no-session-persistence")
        allowed: list[str] = []
        if eff_file_tools:
            allowed.extend(["Read", "Edit", "Write"])
        if eff_web_search:
            allowed.append("WebSearch")
        flags.extend(["--tools", ",".join(allowed)])
        flags.extend(["--disallowedTools", "Bash,WebFetch"])
    elif agent_id == "codex":
        env["CODEX_HOME"] = str(home)
        if not eff_persist:
            flags.append("--ephemeral")
        sandbox_mode = "workspace-write" if eff_file_tools else "read-only"
        flags.extend(["--sandbox", sandbox_mode, "--cd", str(scratch_dir), "--ask-for-approval", "never"])
        if eff_web_search:
            flags.append("--search")
    elif agent_id == "gemini":
        env["GEMINI_SANDBOX"] = "true"
        flags.append("--sandbox")

    return {
        "agent_id": agent_id,
        "cwd": str(scratch_dir),
        "env": env,
        "flags": flags,
        "effective_capabilities": {
            "mcp_only": not (eff_file_tools or eff_web_search),
            "scratch_file_tools": eff_file_tools,
            "web_search": eff_web_search,
            "persist_session": eff_persist,
        },
    }


def _path_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_symlink() or path.is_file():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
        for fname in filenames:
            fp = Path(dirpath) / fname
            try:
                total += fp.lstat().st_size
            except OSError:
                continue
    return total


def _count_files(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file() or path.is_symlink():
        return 1
    count = 0
    for _dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
        count += len(filenames)
    return count


def _path_mtime(path: Path) -> float:
    try:
        latest = path.lstat().st_mtime
    except OSError:
        return 0.0
    if path.is_dir() and not path.is_symlink():
        for dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
            for fname in filenames:
                try:
                    m = (Path(dirpath) / fname).lstat().st_mtime
                    if m > latest:
                        latest = m
                except OSError:
                    continue
    return latest


def _is_active_scratch(run_dir: Path) -> bool:
    marker = run_dir / ACTIVE_MARKER
    if not marker.exists():
        return False
    try:
        age_s = time.time() - marker.lstat().st_mtime
    except OSError:
        return False
    # Treat markers older than 24 h as orphaned from a crashed worker so they can be pruned.
    return age_s < STALE_ACTIVE_SECONDS


def _old_version_dirs(agent_id: str, keep_previous: int) -> list[Path]:
    versions_dir = agent_data_root() / agent_id / "versions"
    if not versions_dir.is_dir():
        return []
    entries = [p for p in versions_dir.iterdir() if p.is_dir()]
    entries.sort(key=_path_mtime, reverse=True)
    keep_total = max(1, 1 + max(0, keep_previous))
    return entries[keep_total:]


def _remove_path(path: Path) -> tuple[int, int]:
    """Delete a file or directory, returning (freed_bytes, removed_file_count)."""
    if not path.exists() and not path.is_symlink():
        return 0, 0
    size = _path_size_bytes(path)
    files = _count_files(path)
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except OSError:
            return 0, 0
    return size, max(1, files)


def inspect_agent_storage(cfg: AgentRuntimeConfig | None = None) -> dict[str, Any]:
    """Measure isolated agent storage split into safe-to-clean vs protected categories."""
    policy = cfg or AgentRuntimeConfig.load()
    root = agent_data_root()

    scratch_dir = root / "scratch"
    tmp_dir = root / "tmp"
    cache_dir = root / "cache"

    active_runs = 0
    if scratch_dir.is_dir():
        active_runs = sum(1 for p in scratch_dir.iterdir() if p.is_dir() and _is_active_scratch(p))

    scratch_bytes = _path_size_bytes(scratch_dir) + _path_size_bytes(tmp_dir)
    scratch_files = _count_files(scratch_dir) + _count_files(tmp_dir)
    cache_bytes = _path_size_bytes(cache_dir)
    cache_files = _count_files(cache_dir)

    transcripts_bytes = 0
    transcripts_files = 0
    protected_bytes = 0
    protected_files = 0
    binaries_bytes = 0
    binaries_files = 0
    old_versions_count = 0
    old_versions_bytes = 0
    per_agent: list[dict[str, Any]] = []

    for agent_id, spec in CLI_SPECS.items():
        home = root / agent_id / "home"
        versions = root / agent_id / "versions"

        a_trans_b = 0
        a_trans_f = 0
        for rel in spec.prunable_paths:
            p = home / rel
            a_trans_b += _path_size_bytes(p)
            a_trans_f += _count_files(p)

        a_prot_b = 0
        a_prot_f = 0
        for rel in spec.protected_paths:
            p = home / rel
            a_prot_b += _path_size_bytes(p)
            a_prot_f += _count_files(p)

        a_bin_b = _path_size_bytes(versions)
        a_bin_f = _count_files(versions)
        old_dirs = _old_version_dirs(agent_id, policy.keep_previous_versions)
        a_old_b = sum(_path_size_bytes(d) for d in old_dirs)

        transcripts_bytes += a_trans_b
        transcripts_files += a_trans_f
        protected_bytes += a_prot_b
        protected_files += a_prot_f
        binaries_bytes += a_bin_b
        binaries_files += a_bin_f
        old_versions_count += len(old_dirs)
        old_versions_bytes += a_old_b

        per_agent.append(
            {
                "agent_id": agent_id,
                "display_name": spec.display_name,
                "transcripts_bytes": a_trans_b,
                "protected_bytes": a_prot_b,
                "binaries_bytes": a_bin_b,
                "old_versions_count": len(old_dirs),
                "old_versions_bytes": a_old_b,
            }
        )

    prunable_bytes = scratch_bytes + transcripts_bytes + cache_bytes + old_versions_bytes
    total_bytes = scratch_bytes + transcripts_bytes + cache_bytes + binaries_bytes + protected_bytes
    cap_bytes = policy.max_storage_mb * 1024 * 1024

    try:
        usage = shutil.disk_usage(root)
        free_gb = round(usage.free / (1024**3), 1)
    except OSError:
        free_gb = None

    return {
        "root_dir": str(root),
        "free_gb": free_gb,
        "total_bytes": total_bytes,
        "prunable_bytes": prunable_bytes,
        "cap_bytes": cap_bytes,
        "over_cap": prunable_bytes > cap_bytes,
        "active_runs": active_runs,
        "categories": {
            "scratch": {"bytes": scratch_bytes, "files": scratch_files},
            "transcripts": {"bytes": transcripts_bytes, "files": transcripts_files},
            "caches": {"bytes": cache_bytes, "files": cache_files},
            "binaries": {
                "bytes": binaries_bytes,
                "files": binaries_files,
                "old_versions_count": old_versions_count,
                "old_versions_bytes": old_versions_bytes,
            },
            "protected": {"bytes": protected_bytes, "files": protected_files},
        },
        "agents": per_agent,
    }


def _collect_prunable_entries(root: Path) -> list[tuple[float, Path, str]]:
    """Return (mtime, path, kind) for every safe-to-clean entry, never protected auth/config."""
    entries: list[tuple[float, Path, str]] = []

    scratch_dir = root / "scratch"
    if scratch_dir.is_dir():
        for child in scratch_dir.iterdir():
            if child.is_dir() and _is_active_scratch(child):
                continue
            entries.append((_path_mtime(child), child, "scratch"))

    tmp_dir = root / "tmp"
    if tmp_dir.is_dir():
        for child in tmp_dir.iterdir():
            entries.append((_path_mtime(child), child, "tmp"))

    cache_dir = root / "cache"
    if cache_dir.is_dir():
        for child in cache_dir.iterdir():
            entries.append((_path_mtime(child), child, "cache"))

    for agent_id, spec in CLI_SPECS.items():
        home = root / agent_id / "home"
        for rel in spec.prunable_paths:
            target = home / rel
            if not target.exists():
                continue
            if target.is_dir():
                for child in target.iterdir():
                    entries.append((_path_mtime(child), child, f"{agent_id}:transcript"))
            else:
                entries.append((_path_mtime(target), target, f"{agent_id}:transcript"))

    entries.sort(key=lambda item: item[0])
    return entries


def cleanup_agent_storage(scope: str, *, cfg: AgentRuntimeConfig | None = None) -> dict[str, Any]:
    """Run selective or policy-driven cleanup without touching protected auth/config files."""
    if scope not in CLEANUP_SCOPES:
        raise AgentRuntimeError(f"Unsupported cleanup scope: {scope}")
    policy = cfg or AgentRuntimeConfig.load()
    root = agent_data_root()
    freed = 0
    removed = 0

    if scope == "scratch_and_caches":
        for folder in (root / "scratch", root / "tmp", root / "cache"):
            if not folder.is_dir():
                continue
            for child in list(folder.iterdir()):
                if folder.name == "scratch" and child.is_dir() and _is_active_scratch(child):
                    continue
                b, c = _remove_path(child)
                freed += b
                removed += c
        summary = f"Cleaned scratch and package caches ({removed} items)."

    elif scope == "transcripts":
        for agent_id, spec in CLI_SPECS.items():
            home = root / agent_id / "home"
            for rel in spec.prunable_paths:
                b, c = _remove_path(home / rel)
                freed += b
                removed += c
        summary = f"Purged CLI transcripts and debug logs ({removed} items); logins kept."

    elif scope == "old_versions":
        for agent_id in CLI_SPECS:
            for old_dir in _old_version_dirs(agent_id, policy.keep_previous_versions):
                b, c = _remove_path(old_dir)
                freed += b
                removed += c
        summary = f"Removed old CLI binary versions ({removed} items)."

    else:  # auto_policy
        cutoff = time.time() - (max(1, policy.retention_days) * 86400)
        entries = _collect_prunable_entries(root)
        remaining: list[tuple[float, Path, str]] = []
        for mtime, path, kind in entries:
            if mtime <= cutoff:
                b, c = _remove_path(path)
                freed += b
                removed += c
            else:
                remaining.append((mtime, path, kind))

        for agent_id in CLI_SPECS:
            for old_dir in _old_version_dirs(agent_id, policy.keep_previous_versions):
                b, c = _remove_path(old_dir)
                freed += b
                removed += c

        cap_bytes = policy.max_storage_mb * 1024 * 1024
        current_prunable = inspect_agent_storage(policy)["prunable_bytes"]
        for _mtime, path, _kind in remaining:
            if current_prunable <= cap_bytes:
                break
            b, c = _remove_path(path)
            freed += b
            removed += c
            current_prunable = max(0, current_prunable - b)
        summary = f"Retention cap run ({policy.retention_days}d / {policy.max_storage_mb} MB): removed {removed} items."

    policy.last_cleanup_at = timezone.now()
    policy.last_cleanup_freed_bytes = freed
    policy.last_cleanup_summary = summary
    policy.save(update_fields=["last_cleanup_at", "last_cleanup_freed_bytes", "last_cleanup_summary", "updated_at"])

    return {
        "scope": scope,
        "freed_bytes": freed,
        "removed_count": removed,
        "summary": summary,
    }


def sync_cleanup_schedule(cfg: AgentRuntimeConfig) -> None:
    """Keep the Django Q2 nightly cleanup Schedule aligned with AgentRuntimeConfig."""
    from django_q.models import Schedule

    Schedule.objects.filter(name=CLEANUP_SCHEDULE_NAME).delete()
    if not cfg.auto_cleanup_enabled:
        return
    Schedule.objects.create(
        name=CLEANUP_SCHEDULE_NAME,
        func=CLEANUP_SCHEDULE_FUNC,
        schedule_type=Schedule.DAILY,
        next_run=timezone.now() + timedelta(days=1),
    )


def next_cleanup_run() -> str | None:
    from django_q.models import Schedule

    row = Schedule.objects.filter(name=CLEANUP_SCHEDULE_NAME).first()
    if not row or not row.next_run:
        return None
    return row.next_run.isoformat()


def run_scheduled_cleanup() -> dict[str, Any]:
    """Django Q2 task entry point for nightly agent storage pruning."""
    cfg = AgentRuntimeConfig.load()
    if not cfg.auto_cleanup_enabled:
        return {"skipped": True}
    return cleanup_agent_storage("auto_policy", cfg=cfg)


def serialize_cli_specs() -> list[dict[str, Any]]:
    return [
        {
            "agent_id": spec.agent_id,
            "display_name": spec.display_name,
            "home_env_var": spec.home_env_var,
            "protected_paths": list(spec.protected_paths),
            "prunable_paths": list(spec.prunable_paths),
            "ephemeral_note": spec.ephemeral_note,
        }
        for spec in CLI_SPECS.values()
    ]
