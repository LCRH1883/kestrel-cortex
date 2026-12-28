#!/usr/bin/env python
import os
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent
_REPO_ROOT = (_BACKEND_DIR / "../../..").resolve()  # exists even when the app is installed near the drive's root
for _p in (_BACKEND_DIR, _REPO_ROOT / "core", _REPO_ROOT / "modules" / "legal"):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
