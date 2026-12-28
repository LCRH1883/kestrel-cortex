"""Suggestions that are switched on for one language at a time, once they pass their check on text they were not tuned on."""

import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

LANGUAGES = frozenset({"en", "ko"})
KOREAN = re.compile(r"[가-힣]")


def switched_on(setting: str) -> frozenset[str]:
    """The languages named in the setting, as "en,ko". Empty by default."""
    value = getattr(settings, setting, "") or ""
    names = {name.strip() for name in (value.split(",") if isinstance(value, str) else value)} - {""}
    if unknown := names - LANGUAGES:
        raise ImproperlyConfigured(f"Unknown {setting}: {', '.join(sorted(unknown))}")
    return frozenset(names)


def languages_of(*texts: str) -> frozenset[str]:
    return frozenset("ko" if KOREAN.search(text) else "en" for text in texts)
