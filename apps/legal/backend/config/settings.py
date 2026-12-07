"""Django settings. Values come from the environment (.env via Compose)."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parents[2]


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable {name}")
    return value


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG", "0") == "1"
# Loopback by default; "app" is the Compose service name used by the web proxy.
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,app").split(",")
CSRF_TRUSTED_ORIGINS = env(
    "DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_q",
    "caseorg_core.platform",
    "caseorg_core.cases",
    "caseorg_core.documents",
    "caseorg_core.extraction",
    "caseorg_core.citations",
    "caseorg_legal.arguments",
    "caseorg_legal.binders",
    "caseorg_core.drafts",
    "caseorg_core.search",
    "caseorg_core.review",
    "caseorg_core.correspondence",
    "caseorg_core.chats",
    "caseorg_core.chronology",
    "caseorg_legal.authorities",
    "caseorg_legal.register",
    "caseorg_legal.applications",
    "caseorg_core.ai",
    "caseorg_core.tasks",
    "caseorg_legal.analysis",
    "caseorg_core.sync",
    "caseorg_legal.research",
    "caseorg_legal.legislation",
    "caseorg_legal.lawcite",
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
TIME_ZONE = "America/Vancouver"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Immutable source bytes, drafts and derivatives. Never inside the Git tree.
VAULT_DIR = Path(env("VAULT_DIR", str(REPO_ROOT / "vault")))
BACKUP_DIR = Path(env("BACKUP_DIR", str(VAULT_DIR / "_backups")))
# Isolated home, cache, binary and per-run scratch directories for managed AI CLIs.
AGENT_DATA_DIR = Path(env("AGENT_DATA_DIR", str(VAULT_DIR / "_agents")))
# Large uploads spool inside the private vault, never the shared /tmp.
FILE_UPLOAD_TEMP_DIR = str(VAULT_DIR / "tmp")
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
# Folders the server may read chat exports from by path (exports larger than an upload, or whole
# export folders with their media). Colon-separated absolute paths; empty disables path import.
CHAT_IMPORT_DIRS = [p for p in env("CHAT_IMPORT_DIRS", "").split(":") if p.strip()]
# Restore points taken by `manage.py upgrade` (database dump + manifest). Default: VAULT_DIR/restore-points.
RESTORE_POINT_DIR = os.environ.get("RESTORE_POINT_DIR") or None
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
    "timeout": 600,
    "retry": 720,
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
