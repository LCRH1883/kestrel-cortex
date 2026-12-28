#!/usr/bin/env python
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[3]
    if (repo / "apps/osint/backend/manage.py").is_file():
        sys.path[:0] = [str(repo / "core"), str(repo / "modules/osint")]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "osint_config.settings")

    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
