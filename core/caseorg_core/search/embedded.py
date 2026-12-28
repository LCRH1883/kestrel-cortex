"""Optional offline BGE-M3 embedding for desktop meaning search.

The model (``embedded_model``) runs in a helper process of its own, started when it is first asked something. How that
works, and why: ``platform.model_helper``. Each process that uses it has a copy of its own, until it was not asked anything
for two minutes: a person's search never waits for a background worker, and not for the language model either.
"""

import atexit
import os
from importlib.util import find_spec
from pathlib import Path

from caseorg_core.ai.services.local_embeddings import (
    BGE_BATCH, BGE_DIMENSIONS, LocalEmbeddingError, validated_vector,
)
from caseorg_core.platform.model_helper import Helper

from . import embedded_model
from .embedded_model import MODEL_DIGEST

_helper = Helper(Path(embedded_model.__file__), LocalEmbeddingError, "Desktop BGE-M3 could not embed the selected text.",
                 name="meaning search", wait_s=30, answer_s=120, turns=False)
atexit.register(_helper.close)


def available() -> bool:
    if os.name != "posix":
        return False
    try:
        embedded_model.fingerprint(embedded_model.model_path().lstat())
        return find_spec("llama_cpp") is not None
    except (embedded_model.Unavailable, ImportError, OSError, ValueError):
        return False


class EmbeddedBgeM3:
    identity = f"embedded-bge-m3-v1@{MODEL_DIGEST}"

    def check_model(self) -> None:
        self._ask([])

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not 0 < len(texts) <= BGE_BATCH or any(not text.strip() or len(text) > 1200 for text in texts):
            raise LocalEmbeddingError("Embedding input is outside the local search bounds.")
        raw = self._ask(texts)
        vectors = []
        for value in raw:
            vector = validated_vector(value, dimensions=BGE_DIMENSIONS)
            if vector is None:
                raise LocalEmbeddingError("Desktop BGE-M3 returned an invalid vector.")
            vectors.append(vector)
        return vectors

    @staticmethod
    def _ask(texts: list[str]) -> list[list[float]]:
        if os.name != "posix":
            raise LocalEmbeddingError("The embedded BGE-M3 runtime is unavailable on this platform.")
        return _helper.ask(texts)


def verify() -> None:
    """Qualify the local runtime and vector shape on synthetic text."""
    EmbeddedBgeM3().embed(["Synthetic readiness check."])
