"""Core platform AppConfig. Keeps label='core' so existing DB tables and migrations stay unchanged."""

import importlib
import sys
import types

from django.apps import AppConfig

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


class PlatformConfig(AppConfig):
    name = "caseorg_core.platform"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        _install_legacy_task_aliases()
