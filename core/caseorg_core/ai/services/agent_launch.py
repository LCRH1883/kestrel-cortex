"""Launch specs for managed AI CLIs that enforce what they promise, or refuse.

"Case tools only" (``mcp_only``) means no shell and no file tools. The CLI flags switch the built-in tools off,
but only Claude Code can turn every built-in tool off by flag (``--tools ""``); Codex and Gemini keep tools that
read files (Codex's ``--sandbox read-only`` stops writes, not reads). So on Linux every agent runs inside a
Landlock sandbox (``landlock_exec.py``) that can open only system program folders, the agent's own home, the
shared temp and cache folders, the run's scratch folder and its installed CLI versions. ``/vault``, ``/backups``,
``/imports``, the app's code and other processes' ``/proc`` entries cannot be read by the agent or by any command
it runs. Without Landlock, Claude Code in case-tools-only mode still runs (``cli-flags``); everything else is
refused, never reported as enforced.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from caseorg_core.ai.models import AgentRuntimeConfig
from caseorg_core.ai.services import model_catalog

from . import landlock_exec
from .agent_data_dir import data_dir_problem, protected_locations

LAUNCHER = Path(landlock_exec.__file__).resolve()
MACOS_SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
SYSTEM_RX = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/etc")
PROC_RO = ("/proc/self", "/proc/cpuinfo", "/proc/meminfo", "/proc/stat", "/proc/loadavg", "/proc/uptime",
           "/proc/version", "/sys/fs/cgroup")
DEV_RW = ("/dev/null", "/dev/zero", "/dev/full", "/dev/tty", "/dev/ptmx", "/dev/pts", "/dev/urandom", "/dev/random")

# Gemini CLI built-in tools. Excluded through a per-run system settings file (defence in depth; the
# Landlock sandbox is what is relied on).
GEMINI_SHELL_AND_WEB = ("run_shell_command", "web_fetch", "save_memory")
GEMINI_FILE_TOOLS = ("read_file", "read_many_files", "write_file", "replace", "glob", "search_file_content",
                     "list_directory")


class AgentLaunchRefused(Exception):
    """The agent cannot be started with the promised confinement; the message says why."""


@dataclass(frozen=True)
class Enforcement:
    enforced_by: str  # "os-sandbox", "cli-flags" or "refused"
    detail: str

    @property
    def enforced(self) -> bool:
        return self.enforced_by != "refused"


@lru_cache(maxsize=1)
def landlock_abi() -> int:
    return landlock_exec.abi_version()


def macos_seatbelt_available() -> bool:
    return sys.platform == "darwin" and MACOS_SANDBOX_EXEC.is_file()


def enforcement(
    agent_id: str,
    *,
    file_tools: bool,
    abi: int | None = None,
    seatbelt: bool | None = None,
) -> Enforcement:
    """How (and whether) the confinement for this agent and mode is enforced on this machine."""
    abi = landlock_abi() if abi is None else abi
    use_seatbelt = macos_seatbelt_available() if seatbelt is None else seatbelt
    problem = data_dir_problem()
    if problem:
        return Enforcement("refused", problem)
    if abi >= 1:
        scope = "the run's scratch folder" if file_tools else "no files at all"
        return Enforcement(
            "os-sandbox",
            f"Built-in tools are switched off by the CLI's own settings, and a Linux Landlock sandbox lets the "
            f"agent and any command it runs open only its own program and settings folders and {scope}. "
            "The vault, backups and evidence drives cannot be read.",
        )
    if use_seatbelt:
        scope = "the run's scratch folder" if file_tools else "its own settings and temp folders"
        return Enforcement(
            "os-sandbox",
            f"Built-in tools are switched off by the CLI's own settings, and a macOS sandbox (sandbox-exec) blocks "
            f"all reads of the vault, backups, evidence drives, and personal host agent profiles, and limits writes "
            f"to {scope}.",
        )
    if agent_id == "claude" and not file_tools:
        return Enforcement(
            "cli-flags",
            "Claude Code starts with every built-in tool switched off (--tools \"\"), so it has no shell and no "
            "file tools; it can only use the case tools.",
        )
    what = "scratch file tools" if file_tools else "case tools only"
    return Enforcement(
        "refused",
        f"{what.capitalize()} cannot be enforced for this agent here: its CLI flags do not stop it reading files, "
        "and this machine has no OS sandbox (Linux Landlock or macOS sandbox-exec). The agent will not be started.",
    )


def _seatbelt_escape(path: Path) -> str:
    return str(path.resolve()).replace("\\", "\\\\").replace('"', '\\"')


def _write_macos_seatbelt_profile(
    tmp_dir: Path,
    run_id: str,
    agent_dirs: dict[str, Path],
    scratch_dir: Path,
) -> Path:
    """Write a per-run macOS Seatbelt profile that denies vault/backup/drive/host-profile reads and confines writes."""
    deny_paths: list[Path] = []
    for _name, place in protected_locations():
        deny_paths.append(place)
    # Also block the host user's personal agent folders so the managed agent stays separate.
    real_home = Path.home()
    for personal in (".codex", ".claude", ".gemini"):
        deny_paths.append(real_home / personal)

    seen_deny: set[str] = set()
    deny_lines: list[str] = []
    for p in deny_paths:
        escaped = _seatbelt_escape(p)
        if escaped and escaped not in seen_deny:
            seen_deny.add(escaped)
            deny_lines.append(f'  (subpath "{escaped}")')

    allow_write_paths = [
        agent_dirs["home"],
        agent_dirs["tmp"],
        agent_dirs["npm_cache"],
        agent_dirs["xdg_cache"],
        scratch_dir,
    ]
    seen_allow: set[str] = set()
    allow_lines: list[str] = []
    for p in allow_write_paths:
        escaped = _seatbelt_escape(p)
        if escaped and escaped not in seen_allow:
            seen_allow.add(escaped)
            allow_lines.append(f'  (subpath "{escaped}")')

    # Allow read-only execution of standalone vendor CLI packages installed under
    # ~/.codex/packages or ~/.claude/local while keeping personal credentials,
    # config, and session history strictly denied.
    readonly_bin_lines = [
        f'  (subpath "{_seatbelt_escape(real_home / ".codex" / "packages")}")',
        f'  (subpath "{_seatbelt_escape(real_home / ".claude" / "local")}")',
    ]

    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-read* file-write*",
        *deny_lines,
        ")",
        "(allow file-read*",
        *readonly_bin_lines,
        ")",
        '(deny file-write* (subpath "/"))',
        "(allow file-write*",
        *allow_lines,
        '  (literal "/dev/null")',
        '  (literal "/dev/zero")',
        '  (literal "/dev/tty")',
        '  (literal "/dev/ptmx")',
        '  (subpath "/dev/pts")',
        '  (literal "/dev/dtracehelper")',
        ")",
        "",
    ]
    path = tmp_dir / f"seatbelt-{run_id}.sb"
    path.write_text("\n".join(lines), encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def sandbox_rules(agent_dirs: dict[str, Path], scratch_dir: Path) -> list[tuple[str, str]]:
    rules: list[tuple[str, str]] = [("rx", p) for p in SYSTEM_RX]
    rules += [("ro", p) for p in PROC_RO]
    rules += [("dev", p) for p in DEV_RW]
    rules.append(("rx", str(agent_dirs["versions"])))
    for key in ("home", "tmp", "npm_cache", "xdg_cache"):
        rules.append(("rw", str(agent_dirs[key])))
    rules.append(("rw", str(scratch_dir)))
    return rules


def wrapper_argv(rules: list[tuple[str, str]]) -> list[str]:
    argv = [sys.executable, "-I", str(LAUNCHER)]
    for mode, path in rules:
        argv += ["--allow", f"{mode}:{path}"]
    return argv + ["--"]


def build_spec(
    agent_id: str,
    run_id: str,
    *,
    scratch_dir: Path,
    agent_dirs: dict[str, Path],
    policy: AgentRuntimeConfig,
    allow_file_tools: bool,
    allow_web_search: bool,
    persist_session: bool | None,
    mcp_url: str | None = None,
    mcp_token_env_var: str = "CASEORG_MCP_TOKEN",
    model_id: str | None = None,
    reasoning_effort: str | None = None,
    fast_mode: bool = False,
    max_turns: int | None = None,
    prompt: str | None = None,
) -> dict[str, Any]:
    eff_file_tools = bool(allow_file_tools and policy.allow_scratch_file_tools)
    eff_web_search = bool(allow_web_search and policy.allow_web_search)
    eff_persist = policy.persist_cli_sessions if persist_session is None else bool(
        persist_session and policy.persist_cli_sessions
    )
    how = enforcement(agent_id, file_tools=eff_file_tools)
    if not how.enforced:
        raise AgentLaunchRefused(how.detail)

    home = agent_dirs["home"]
    run_tmp = agent_dirs["tmp"]
    run_cache = agent_dirs["xdg_cache"]
    # Scrubbed environment: never inherit Django/DB secrets, VAULT_DIR or BACKUP_DIR.
    # Every temp and cache variable points inside AGENT_DATA_DIR (per-run for temp & runtime caches)
    # so nothing writes to host /tmp or ~/.cache and runs cannot read each other's cached data.
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": os.environ.get("LANG", "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"),
        "HOME": str(home),
        "TMPDIR": str(run_tmp),
        "TEMP": str(run_tmp),
        "TMP": str(run_tmp),
        "XDG_CACHE_HOME": str(run_cache),
        "XDG_STATE_HOME": str(run_cache / "state"),
        "XDG_DATA_HOME": str(run_cache / "data"),
        "PIP_CACHE_DIR": str(run_cache / "pip"),
        "UV_CACHE_DIR": str(run_cache / "uv"),
        "PYTHONPYCACHEPREFIX": str(run_cache / "pycache"),
        "NODE_COMPILE_CACHE": str(run_cache / "node"),
        "NPM_CONFIG_CACHE": str(agent_dirs["npm_cache"]),
        "CORTEX_AGENT_RUN_ID": run_id,
    }

    flags: list[str] = []
    mcp_config_path: Path | None = None
    clean_mcp_url = (mcp_url or "").strip() or None
    clean_model = (model_id or "").strip() or None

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
        if clean_mcp_url:
            mcp_config_path = _write_claude_mcp_config(run_tmp, run_id, clean_mcp_url, mcp_token_env_var)
            flags.extend(["--mcp-config", str(mcp_config_path), "--strict-mcp-config"])
            flags.extend(["--output-format", "stream-json", "--verbose"])
        if clean_model:
            flags.extend(["--model", clean_model])
        claude_effort = model_catalog.claude_reasoning_effort(reasoning_effort)
        if claude_effort:
            flags.extend(["--effort", claude_effort])
        if fast_mode and model_catalog.supports_fast_mode("claude", clean_model):
            flags.extend(["--settings", '{"fastMode":true}'])
        if max_turns is not None and int(max_turns) > 0:
            flags.extend(["--max-turns", str(int(max_turns))])
        if prompt is not None:
            flags.extend(["-p", prompt])
    elif agent_id == "codex":
        env["CODEX_HOME"] = str(home)
        sandbox_mode = "workspace-write" if eff_file_tools else "read-only"
        # `codex exec` owns `--ephemeral`, `--skip-git-repo-check`, and `--json`; top-level
        # `--ephemeral` or `-c tools.view_image=false` fail with exit code 1/2 in Codex CLI 0.175+.
        flags.append("exec")
        if not eff_persist:
            flags.append("--ephemeral")
        flags.extend(["--skip-git-repo-check", "--sandbox", sandbox_mode, "--cd", str(scratch_dir)])
        flags.extend([
            "-c", 'approval_policy="never"',
            "-c", 'cli_auth_credentials_store="file"',
            "-c", "features.shell_tool=false",
        ])
        if eff_web_search:
            flags.extend(["-c", 'web_search="live"'])
        if clean_mcp_url:
            flags.extend([
                "-c", f'mcp_servers.cortex.url="{clean_mcp_url}"',
                "-c", f'mcp_servers.cortex.bearer_token_env_var="{mcp_token_env_var}"',
            ])
        if clean_model:
            flags.extend(["--model", clean_model])
        codex_effort = model_catalog.codex_reasoning_effort(reasoning_effort)
        if codex_effort:
            flags.extend(["-c", f'model_reasoning_effort="{codex_effort}"'])
        if fast_mode and model_catalog.supports_fast_mode("codex", clean_model):
            flags.extend(["-c", 'service_tier="fast"'])
        if clean_mcp_url:
            flags.append("--json")
        if prompt is not None:
            flags.append(prompt)
    elif agent_id == "gemini":
        # Gemini's own --sandbox needs docker or podman, which the container does not have; Landlock replaces it.
        env["GEMINI_SANDBOX"] = "false"
        gemini_settings = _write_gemini_settings(
            run_tmp,
            run_id,
            eff_file_tools,
            eff_web_search,
            mcp_url=clean_mcp_url,
            mcp_token_env_var=mcp_token_env_var,
        )
        env["GEMINI_CLI_SYSTEM_SETTINGS_PATH"] = str(gemini_settings)
        if clean_mcp_url:
            mcp_config_path = gemini_settings
            flags.extend(["--output-format", "stream-json"])
        if clean_model:
            flags.extend(["-m", clean_model])
        if prompt is not None:
            flags.extend(["-p", prompt])

    if how.enforced_by == "os-sandbox":
        if landlock_abi() >= 1:
            wrapper = wrapper_argv(sandbox_rules(agent_dirs, scratch_dir))
        elif macos_seatbelt_available():
            profile_path = _write_macos_seatbelt_profile(run_tmp, run_id, agent_dirs, scratch_dir)
            wrapper = [str(MACOS_SANDBOX_EXEC), "-f", str(profile_path), "--"]
        else:
            wrapper = []
    else:
        wrapper = []
    spec: dict[str, Any] = {
        "agent_id": agent_id,
        "cwd": str(scratch_dir),
        "env": env,
        "wrapper": wrapper,
        "flags": flags,
        "effective_capabilities": {
            "mcp_only": not (eff_file_tools or eff_web_search),
            "scratch_file_tools": eff_file_tools,
            "web_search": eff_web_search,
            "persist_session": eff_persist,
            "enforced_by": how.enforced_by,
        },
    }
    if mcp_config_path is not None:
        spec["mcp_config_path"] = str(mcp_config_path)
    return spec


def _write_private_json(path: Path, body: dict[str, Any]) -> Path:
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def _write_claude_mcp_config(tmp_dir: Path, run_id: str, mcp_url: str, token_env_var: str) -> Path:
    path = tmp_dir / f"mcp-config-{run_id}.json"
    body = {
        "mcpServers": {
            "cortex": {
                "type": "http",
                "url": mcp_url,
                "headers": {
                    "Authorization": f"Bearer ${{{token_env_var}}}",
                },
            }
        }
    }
    return _write_private_json(path, body)


def _write_gemini_settings(
    tmp_dir: Path,
    run_id: str,
    file_tools: bool,
    web_search: bool,
    *,
    mcp_url: str | None = None,
    mcp_token_env_var: str = "CASEORG_MCP_TOKEN",
) -> Path:
    exclude = list(GEMINI_SHELL_AND_WEB)
    if not file_tools:
        exclude += GEMINI_FILE_TOOLS
    if not web_search:
        exclude.append("google_web_search")
    path = tmp_dir / f"gemini-system-settings-{run_id}.json"
    body: dict[str, Any] = {
        "tools": {"exclude": exclude, "sandbox": False},
        "security": {"folderTrust": {"enabled": False}},
    }
    if mcp_url:
        body["mcpServers"] = {
            "cortex": {
                "httpUrl": mcp_url,
                "headers": {
                    "Authorization": f"Bearer ${{{mcp_token_env_var}}}",
                },
            }
        }
    return _write_private_json(path, body)


def enforcement_summary(policy: AgentRuntimeConfig, agent_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Per agent: how case-tools-only and (if allowed in Settings) scratch file tools are enforced, in words."""
    out: dict[str, dict[str, Any]] = {}
    for agent_id in agent_ids:
        case_only = enforcement(agent_id, file_tools=False)
        files = enforcement(agent_id, file_tools=True) if policy.allow_scratch_file_tools else None
        out[agent_id] = {
            "case_tools_only": {"enforced": case_only.enforced, "enforced_by": case_only.enforced_by,
                                "detail": case_only.detail},
            "scratch_file_tools": None if files is None else {
                "enforced": files.enforced, "enforced_by": files.enforced_by, "detail": files.detail},
        }
    return out
