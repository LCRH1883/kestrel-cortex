"""Independent Django project for the local OSINT workspace."""

import os
from pathlib import Path

from caseorg_core.platform.desktop_config import resolve_web_dist_dir

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
OSINT_VAULT_DIR = Path(os.environ.get("OSINT_VAULT_DIR", "/var/lib/osint/vault"))
SPEECH_MODELS_DIR = Path(os.environ.get("SPEECH_MODELS_DIR", "/var/lib/osint/speech"))
SPEECH_CPU_THREADS = 4
# One decoding pass per window. Repeated temperature fallbacks can outlast a short queue task.
SPEECH_DECODE_OPTIONS = {"temperature": 0.0, "beam_size": 3, "condition_on_previous_text": False}
OSINT_BROWSER_HELPER_DIR = Path(__file__).resolve().parents[2] / "browser"
FILE_UPLOAD_HANDLERS = [
    "caseorg_osint.upload_limits.EvidenceUploadLimit",
    "django.core.files.uploadhandler.MemoryFileUploadHandler",
    "django.core.files.uploadhandler.TemporaryFileUploadHandler",
]
DEBUG = False
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")]
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
CSRF_TRUSTED_ORIGINS = [PUBLIC_URL] if PUBLIC_URL else []
CASEORG_SETUP_ALLOW_REMOTE = os.environ.get("CASEORG_SETUP_ALLOW_REMOTE", "0") == "1"
ROOT_URLCONF = "osint_config.urls"
WSGI_APPLICATION = "osint_config.wsgi.application"
USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_q",
    "caseorg_core.workspaces",
    "caseorg_osint",
]
MIDDLEWARE = [
    "caseorg_core.platform.headers.SecurityHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "caseorg_osint.audit.AuditMiddleware",
]
WEB_DIST_DIR = resolve_web_dist_dir(os.environ)
WHITENOISE_ROOT = str(WEB_DIST_DIR) if WEB_DIST_DIR else None
STATIC_URL = "/static/"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "caseorg_osint"),
        "USER": os.environ.get("POSTGRES_USER", "caseorg_osint"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

SESSION_COOKIE_NAME = "osint_sessionid"
CSRF_COOKIE_NAME = "osint_csrftoken"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = PUBLIC_URL.startswith("https://")
SECURE_REFERRER_POLICY = "no-referrer"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_THROTTLE_RATES": {"sign_in": "15/min"},
}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "osint_cache"}}
Q_CLUSTER = {"name": "osint", "orm": "default", "workers": 1, "timeout": 90, "retry": 120, "catch_up": False}
