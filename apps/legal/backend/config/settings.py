"""Django settings. Values come from the environment (.env via Compose)."""

import os
from pathlib import Path

from caseorg_core.platform import document_intelligence
from caseorg_core.platform.desktop_config import (
    derive_data_paths,
    derive_hosts_and_origins,
    has_web_dist,
    normalize_base_path,
    resolve_mode,
    resolve_network_share,
    resolve_web_dist_dir,
)

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = (BASE_DIR / "../../..").resolve()  # exists even when the app is installed near the drive's root


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable {name}")
    return value


SECRET_KEY = env("DJANGO_SECRET_KEY")
CASEORG_MODE = resolve_mode(os.environ)
# The desktop app's second server, which answers another computer (caseorg_core/platform/network_share.py).
CASEORG_NETWORK_SHARE = resolve_network_share(os.environ)
DEBUG = env("DJANGO_DEBUG", "0") == "1" and not CASEORG_NETWORK_SHARE
PUBLIC_URL = (os.environ.get("PUBLIC_URL") or "").strip()
BASE_PATH = normalize_base_path(os.environ.get("BASE_PATH"))
# Loopback by default; "app" is the Compose service name used by the web proxy.
ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS = derive_hosts_and_origins(os.environ)
if CASEORG_NETWORK_SHARE:  # started with the main server's environment, whose addresses do not apply here
    PUBLIC_URL, ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS = "", ["127.0.0.1", "localhost"], []
if PUBLIC_URL.lower().startswith("https://"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_q",
    "caseorg_core.platform",
    "caseorg_core.workspaces",
    "caseorg_core.cases",
    "caseorg_core.documents",
    "caseorg_core.extraction",
    "caseorg_core.citations",
    "caseorg_legal.arguments",
    "caseorg_legal.binders",
    "caseorg_legal.production",
    "caseorg_core.drafts",
    "caseorg_core.search",
    "caseorg_core.review",
    "caseorg_core.correspondence",
    "caseorg_core.chats",
    "caseorg_core.transcripts",
    "caseorg_core.chronology",
    "caseorg_legal.authorities",
    "caseorg_legal.register",
    "caseorg_legal.applications",
    "caseorg_legal.court_calendar",
    "caseorg_legal.relief",
    "caseorg_legal.intake",
    "caseorg_legal.people",
    "caseorg_core.ai",
    "caseorg_core.tasks",
    "caseorg_legal.analysis",
    "caseorg_core.sync",
    "caseorg_legal.research",
    "caseorg_legal.legislation",
    "caseorg_legal.lawcite",
    "caseorg_legal.testimony",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Security headers and the activity log. Django sets the CSP and the other headers on every response (Nginx no
# longer adds them to /api/), so the desktop app without Nginx keeps them. Policy: caseorg_core/platform/headers.py.
INSTALLED_APPS += ["caseorg_core.audit"]
MIDDLEWARE.insert(0, "caseorg_core.platform.headers.SecurityHeadersMiddleware")
MIDDLEWARE.append("caseorg_core.audit.middleware.AuditContextMiddleware")
MIDDLEWARE.append("caseorg_core.platform.rls.RlsContextMiddleware")
# Automatic sign-out (server edition). Right after sign-in is known, before anything uses it.
MIDDLEWARE.insert(MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
                  "caseorg_core.platform.session_limits.SessionLimitsMiddleware")
# Outermost: a read that failed while the database was restarting is tried once more (platform/resilience.py).
MIDDLEWARE.insert(0, "caseorg_core.platform.resilience.ResilienceMiddleware")
SECURE_REFERRER_POLICY = "no-referrer"
if CASEORG_NETWORK_SHARE:  # before everything else, so nothing answers a request it would refuse
    MIDDLEWARE.insert(0, "caseorg_core.platform.network_share.NetworkShareMiddleware")

# Optional built SPA directory for standalone / desktop serving without Nginx.
WEB_DIST_DIR = resolve_web_dist_dir(os.environ)
if has_web_dist(WEB_DIST_DIR):
    _sec_idx = MIDDLEWARE.index("django.middleware.security.SecurityMiddleware")
    MIDDLEWARE.insert(_sec_idx + 1, "whitenoise.middleware.WhiteNoiseMiddleware")
    WHITENOISE_ROOT = str(WEB_DIST_DIR)

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "caseorg"),
        "USER": env("POSTGRES_USER", "caseorg"),
        "PASSWORD": env("POSTGRES_PASSWORD", ""),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "ATOMIC_REQUESTS": False,
        # Separate test databases let several test runs proceed at once.
        "TEST": {"NAME": env("TEST_DB_NAME", "test_caseorg")},
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "en-ca"
TIME_ZONE = env("TIME_ZONE", "America/Vancouver")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Immutable source bytes, drafts and derivatives. Never inside the Git tree.
_DATA_PATHS = derive_data_paths(os.environ, REPO_ROOT)
DATA_DIR = _DATA_PATHS["DATA_DIR"]
VAULT_DIR = _DATA_PATHS["VAULT_DIR"]
BACKUP_DIR = _DATA_PATHS["BACKUP_DIR"]
# Isolated home, cache, binary and per-run scratch directories for managed AI CLIs. A folder of its own beside
# the vault (/agent-data in the container), never inside the vault, the backup folder or an evidence drive.
AGENT_DATA_DIR = _DATA_PATHS["AGENT_DATA_DIR"]
# Large uploads spool inside the private vault, never the shared /tmp.
FILE_UPLOAD_TEMP_DIR = str(VAULT_DIR / "tmp")
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
# Folders the server may read chat exports from by path (exports larger than an upload, or whole
# export folders with their media). Absolute paths separated by a colon (a semicolon on Windows); empty disables path import.
CHAT_IMPORT_DIRS = [p for p in env("CHAT_IMPORT_DIRS", "").split(os.pathsep) if p.strip()]
# Restore points taken by `manage.py upgrade` (database dump + manifest). Default: VAULT_DIR/restore-points.
RESTORE_POINT_DIR = _DATA_PATHS["RESTORE_POINT_DIR"]
# "Restore…" in Settings → Backups of the desktop app. Off until the owner has seen it work in the installed app.
CASEORG_RESTORE_WINDOW = os.environ.get("CASEORG_RESTORE_WINDOW") == "1"
# Bundled external programs (desktop builds): searched after CASEORG_TOOL_<NAME> overrides and before PATH
# (caseorg_core.platform.tools). Empty: PATH and the usual install places only.
TOOLS_DIR = os.environ.get("CASEORG_TOOLS_DIR") or None
# Streamable HTTP MCP (/mcp) remote-access override. Unset (None) defaults to loopback-only in desktop/local mode
# and allowed behind a reverse proxy in server mode.
_mcp_remote_env = os.environ.get("MCP_HTTP_ALLOW_REMOTE", "").strip().lower()
MCP_HTTP_ALLOW_REMOTE = None if not _mcp_remote_env else _mcp_remote_env in ("1", "true", "yes")
if CASEORG_NETWORK_SHARE:
    MCP_HTTP_ALLOW_REMOTE = False
# External HTTP MCP URL reached by sandboxed agent CLI runs (outside the Landlock sandbox).
AGENT_MCP_URL = os.environ.get("AGENT_MCP_URL", "http://127.0.0.1:8000/mcp")
CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = document_intelligence.parse_disabled(
    env("CASEORG_DOCUMENT_INTELLIGENCE_DISABLED", ""),
)
# Languages in which the on-device AI may add a "supports or contradicts" hint to a suggested link (link_ai_advice).
CASEORG_AI_DIRECTION_LANGUAGES = "en"
# Languages in which the on-device AI may read several passages together for one fact (link_combination).
CASEORG_COMBINED_PASSAGES_LANGUAGES = "en,ko"
# Languages in which the chronology also suggests ongoing problems, things not done by a day, documents named by date, and
# record-style notes (timeline_states, timeline_notes, timeline_more_dates).
CASEORG_CHRONOLOGY_STATES_LANGUAGES = "en,ko"
CASEORG_FACT_OLLAMA_PORT = os.environ.get("CASEORG_FACT_OLLAMA_PORT", "")
CASEORG_SEARCH_OLLAMA_PORT = os.environ.get("CASEORG_SEARCH_OLLAMA_PORT", "")
CASEORG_PDF_LAYOUT_PACK = os.environ.get("CASEORG_PDF_LAYOUT_PACK", "")
CASEORG_PDF_OCR_PACK = os.environ.get("CASEORG_PDF_OCR_PACK", "")
CASEORG_PDF_CURSIVE = os.environ.get("CASEORG_PDF_CURSIVE") == "1"
CASEORG_PDF_NOTE_PORT = os.environ.get("CASEORG_PDF_NOTE_PORT", "")
CASEORG_PDF_VISION_SHA256 = os.environ.get("CASEORG_PDF_VISION_SHA256", "")
if CASEORG_MODE == "desktop" and TOOLS_DIR and "CASEORG_PAGE_OCR" not in os.environ:
    _reader = Path(TOOLS_DIR) / "bin/page-ocr"
    _reader_pin = Path(TOOLS_DIR) / "page-ocr.sha256"
    if _reader.is_file() and _reader_pin.is_file():
        os.environ["CASEORG_PAGE_OCR"] = str(_reader)
        os.environ["CASEORG_PAGE_OCR_SHA256"] = _reader_pin.read_text(encoding="ascii").strip()
if CASEORG_MODE == "desktop" and TOOLS_DIR and "CASEORG_PDF_OCR_PACK" not in os.environ:
    _vision = Path(TOOLS_DIR) / "BilingualVision.app"
    _pin = Path(TOOLS_DIR) / "vision.sha256"
    if _vision.is_dir() and _pin.is_file():
        CASEORG_PDF_OCR_PACK = str(_vision)
        CASEORG_PDF_VISION_SHA256 = _pin.read_text(encoding="ascii").strip()
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "UNAUTHENTICATED_USER": None,
}

# Shared cache so the app can read the worker's cluster status (Django Q2 Stat).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
    }
}

# Django Q2 with the ORM broker: one PostgreSQL service for data and queue.
# timeout < retry so a running task is never re-leased while still alive.
Q_CLUSTER = {
    "name": "caseorg",
    "orm": "default",
    "workers": 2,
    "timeout": 960,   # above pdf.OCR_TIMEOUT_S (900) so OCR records a clean timeout before Q kills it
    "retry": 1080,
    "max_attempts": 3,
    "ack_failures": True,
    "save_limit": 500,
    "catch_up": False,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"fontTools": {"level": "WARNING"}},
}
