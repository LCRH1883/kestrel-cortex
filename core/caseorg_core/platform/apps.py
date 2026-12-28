"""Core platform AppConfig. Keeps label='core' so existing DB tables and migrations stay unchanged."""

import importlib
import multiprocessing
import os
import signal
import sys
import threading
import time
import types
from pathlib import Path

from django.apps import AppConfig
from django.conf import settings

# Legacy dotted paths for Django Q schedules/tasks created before the monorepo move.
_LEGACY_TASK_ALIASES = {
    "extraction.jobs": "caseorg_core.extraction.jobs",
    "analysis.services.export_jobs": "caseorg_legal.analysis.services.export_jobs",
    "analysis.services.suggestion_runs": "caseorg_legal.analysis.services.suggestion_runs",
    "legislation.importer": "caseorg_legal.legislation.importer",
    "lawcite.memo": "caseorg_legal.lawcite.memo",
}


def _install_legacy_task_aliases() -> None:
    for old_path, new_path in _LEGACY_TASK_ALIASES.items():
        if old_path in sys.modules:
            continue
        try:
            target = importlib.import_module(new_path)
        except Exception:
            continue
        parts = old_path.split(".")
        for i in range(1, len(parts)):
            parent = ".".join(parts[:i])
            if parent not in sys.modules:
                pkg = types.ModuleType(parent)
                pkg.__path__ = []
                sys.modules[parent] = pkg
        sys.modules[old_path] = target
        parent_mod = sys.modules[".".join(parts[:-1])]
        setattr(parent_mod, parts[-1], target)


def _ensure_upload_tmp_dir() -> None:
    tmp_dir = getattr(settings, "FILE_UPLOAD_TEMP_DIR", None)
    if not tmp_dir:
        return
    try:
        Path(tmp_dir).mkdir(parents=True, exist_ok=True)
    except OSError:
        pass


_WORKER_WATCHDOG_STARTED = False
_WORKER_RLS_HOOKS_INSTALLED = False
_WORKER_RLS_STACK = threading.local()


def _install_worker_rls_hooks() -> None:
    """Bind trusted service RLS bypass for Django Q worker tasks and restore it after each task."""
    global _WORKER_RLS_HOOKS_INSTALLED
    if _WORKER_RLS_HOOKS_INSTALLED:
        return
    try:
        from django_q import signals as q_signals
    except Exception:
        return
    from caseorg_core.platform.rls import rls_context

    def _on_pre_execute(sender, **kwargs):
        stack = getattr(_WORKER_RLS_STACK, "contexts", None)
        if stack is None:
            stack = []
            _WORKER_RLS_STACK.contexts = stack
        ctx = rls_context(bypass=True)
        ctx.__enter__()
        stack.append(ctx)

    def _on_post_execute(sender, **kwargs):
        stack = getattr(_WORKER_RLS_STACK, "contexts", None)
        if not stack:
            return
        ctx = stack.pop()
        ctx.__exit__(None, None, None)

    q_signals.pre_execute.connect(_on_pre_execute, dispatch_uid="caseorg_worker_rls_pre", weak=False)
    q_signals.post_execute_in_worker.connect(
        _on_post_execute, dispatch_uid="caseorg_worker_rls_post", weak=False
    )
    _WORKER_RLS_HOOKS_INSTALLED = True


def _avoid_macos_proxy_lookup_in_forked_workers(argv=None, environ=None, platform=None) -> bool:
    """Keep forked Django Q workers on macOS from asking the system for proxy settings.

    Without proxy environment variables, ``urllib`` asks macOS (``_scproxy`` → SystemConfiguration →
    CoreFoundation) on every request, and CoreFoundation crashes a process that was forked without exec:
    the worker died with SIGSEGV on its first network call (sync with the server, Outlook, research fetches).
    Setting ``no_proxy`` makes ``urllib`` read proxies from the environment only. A proxy set in the
    environment (``https_proxy`` …) is still honoured. True when the environment was changed.
    """
    argv = sys.argv if argv is None else argv
    environ = os.environ if environ is None else environ
    if (platform or sys.platform) != "darwin" or "qcluster" not in argv:
        return False
    if any(value and name.lower().endswith("_proxy") for name, value in environ.items()):
        return False
    environ["no_proxy"] = "localhost,127.0.0.1,::1"
    return True


def _start_worker_parent_watchdog() -> None:
    """Exit qcluster and its process group if the desktop parent process dies unexpectedly."""
    global _WORKER_WATCHDOG_STARTED
    if _WORKER_WATCHDOG_STARTED or "qcluster" not in sys.argv:
        return
    raw = (os.environ.get("CASEORG_PARENT_PID") or "").strip()
    if not raw.isdigit():
        return
    ppid = int(raw)
    if ppid <= 1:
        return
    _WORKER_WATCHDOG_STARTED = True
    from . import processes

    if multiprocessing.parent_process() is None:  # the worker's own processes inherit it
        processes.end_helpers_with_this_process()

    def _watch() -> None:
        while True:
            time.sleep(2.0)
            if processes.is_running(ppid):
                continue
            try:
                if hasattr(os, "killpg"):
                    os.killpg(0, signal.SIGTERM)
            except OSError:
                pass
            os._exit(0)

    threading.Thread(target=_watch, name="worker-parent-watchdog", daemon=True).start()


class PlatformConfig(AppConfig):
    name = "caseorg_core.platform"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        _install_legacy_task_aliases()
        _ensure_upload_tmp_dir()
        _install_worker_rls_hooks()
        _avoid_macos_proxy_lookup_in_forked_workers()
        _start_worker_parent_watchdog()
        importlib.import_module("caseorg_core.platform.session_limits").connect()
