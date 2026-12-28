"""Per-machine opt-ins shared by the desktop app and its worker."""

from pathlib import Path

from django.conf import settings

from caseorg_core.platform import document_intelligence as rollout

FEATURES = {"facts": rollout.Feature.FACT_EXTRACTION, "search": rollout.Feature.MEANING_SEARCH}


def desktop():
    return settings.CASEORG_MODE == "desktop" and bool(settings.DATA_DIR)


def _flag(key):
    if not desktop() or key not in FEATURES:
        raise ValueError("Unknown desktop option.")
    return Path(settings.DATA_DIR) / f"embedded-{key}.enabled"


def enabled(key):
    return desktop() and rollout.enabled(FEATURES[key]) and _flag(key).is_file()


def _models():
    from caseorg_core.search import embedded as search
    from . import embedded

    return {"facts": embedded, "search": search}


def options():
    return {key: {"available": module.available() and rollout.enabled(FEATURES[key]),
                  "enabled": enabled(key)}
            for key, module in _models().items()}


def update(key, value):
    flag = _flag(key)
    if value:
        model = _models()[key]
        if not rollout.enabled(FEATURES[key]) or not model.available():
            raise ValueError("This local model is unavailable or disabled.")
        from caseorg_core.ai.services.local_embeddings import LocalEmbeddingError
        from .embedded import EmbeddedInferenceError

        try:
            model.verify()
        except (EmbeddedInferenceError, LocalEmbeddingError) as exc:
            raise ValueError("The local model could not complete its synthetic readiness check.") from exc
        flag.touch(mode=0o600, exist_ok=True)
    else:
        flag.unlink(missing_ok=True)
