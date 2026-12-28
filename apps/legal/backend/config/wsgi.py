import os
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = (_BACKEND_DIR / "../../..").resolve()
for _p in (_BACKEND_DIR, _REPO_ROOT / "core", _REPO_ROOT / "modules" / "legal"):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()
