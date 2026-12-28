"""The BGE-M3 model for meaning search itself. Runs only in a helper process (``platform.model_helper``), never in the app's own.

Loaded there by its path, so it may use the standard library and the model's runtime and nothing of the app.
"""

import hashlib
import os
import stat
from pathlib import Path

MODEL_DIGEST = "daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c"
MODEL_SIZE = 1_157_671_200
DIMENSIONS = 1024
NOT_THERE = "The pinned desktop BGE-M3 model is unavailable."
IDLE_S = 120  # without a question: free the memory. Loading takes about a second
_loaded = None


class Unavailable(RuntimeError):
    """The model is unavailable or could not embed the text."""


def model_path() -> Path:
    return Path.home() / ".ollama" / "models" / "blobs" / f"sha256-{MODEL_DIGEST}"


def fingerprint(info):
    if not stat.S_ISREG(info.st_mode) or info.st_size != MODEL_SIZE:
        raise Unavailable(NOT_THERE)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _close_model():
    global _loaded
    if _loaded is not None:
        _, _, model = _loaded
        _loaded = None
        model.close()


def _load():
    """Cache only a verified, successfully loaded model."""
    global _loaded
    path = model_path()
    try:
        if os.name != "posix":
            raise Unavailable("The embedded BGE-M3 runtime is unavailable on this platform.")
        signature = fingerprint(path.lstat())
        if _loaded is not None and _loaded[:2] == (path, signature):
            return _loaded[2]
        _close_model()
        from llama_cpp import Llama, llama_supports_gpu_offload

        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as blob:
            before = fingerprint(os.fstat(blob.fileno()))
            digest = hashlib.file_digest(blob, "sha256").hexdigest()
            if (before != signature or fingerprint(os.fstat(blob.fileno())) != signature
                    or digest != MODEL_DIGEST or fingerprint(path.lstat()) != signature):
                raise Unavailable("The desktop BGE-M3 model failed verification.")
            # Reopen the verified file descriptor and retain independent weights in memory.
            blob.seek(0)
            model = Llama(model_path=f"/dev/fd/{blob.fileno()}", embedding=True, use_mmap=False, verbose=False,
                          n_ctx=8192, n_batch=8192, n_ubatch=8192,
                          n_gpu_layers=-1 if llama_supports_gpu_offload() else 0, n_threads=4)
            if fingerprint(os.fstat(blob.fileno())) != signature or model.n_embd() != DIMENSIONS:
                model.close()
                raise Unavailable("The desktop BGE-M3 model is incompatible or changed during loading.")
    except Unavailable:
        raise
    except (ImportError, OSError, RuntimeError, TypeError, ValueError, AttributeError):
        raise Unavailable("The pinned desktop BGE-M3 model or runtime is unavailable.") from None
    _loaded = path, signature, model
    return model


def loaded() -> bool:
    return _loaded is not None


def replaced() -> bool:
    try:
        return _loaded is not None and _loaded[:2] != (model_path(), fingerprint(model_path().lstat()))
    except (OSError, Unavailable):
        return True


def answer(texts: list[str]) -> list[list[float]]:
    """A vector for each text. Without any text: only make sure that the pinned model is there and loaded."""
    model = _load()
    try:
        return [model.embed(text, normalize=True, truncate=False) for text in texts]
    except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
        raise Unavailable("Desktop BGE-M3 could not embed the selected text.") from None
