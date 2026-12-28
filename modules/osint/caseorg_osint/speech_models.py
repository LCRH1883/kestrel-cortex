"""Explicit, resumable downloads of two pinned, multilingual models. Never send recording data."""

from dataclasses import dataclass
import fcntl
from functools import lru_cache
from hashlib import file_digest
from http.client import HTTPException
from pathlib import Path
from time import monotonic
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache

from caseorg_core.chats.services.speech_fetch import HubFetcher, ModelError


@dataclass(frozen=True)
class Model:
    revision: str
    files: dict[str, tuple[int, str]]


# Exact files in Systran/faster-whisper-{base,small}. No user-provided URLs, revisions or filenames.
VOCABULARY = {
    "tokenizer.json": (2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    "vocabulary.txt": (459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
}
MODELS = {
    "base": Model("ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66", {
        "config.json": (2309, "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a"),
        **VOCABULARY,
        "model.bin": (145217532, "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
    }),
    "small": Model("536b0662742c02347bc0e980a01041f333bce120", {
        "config.json": (2370, "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
        **VOCABULARY,
        "model.bin": (483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    }),
}
SLICE_SECONDS = 20  # yield to other work well before the queue timeout, even after a slow network read
EXPIRES = 600  # a stopped worker cannot keep a model permanently busy


def folder(name):
    return Path(settings.SPEECH_MODELS_DIR) / name / MODELS[name].revision


@lru_cache(maxsize=32)
def _fingerprint(path, identity):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _verified(path, size, digest):
    if path.is_symlink() or not path.is_file():
        return False
    info = path.stat()
    identity = info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size
    return info.st_size == size and _fingerprint(path, identity) == digest


def installed(name):
    """The files, not a database flag, decide readiness even after a restore or a manual installation."""
    if name not in MODELS:
        return False
    directory, files = folder(name), MODELS[name].files
    try:
        return (not directory.is_symlink() and not directory.parent.is_symlink()
                and {p.name for p in directory.iterdir()} == files.keys()
                and all(_verified(directory / file, *expected) for file, expected in files.items()))
    except OSError:
        return False


def _key(name):
    # Cache entries and queue items are excluded from backups. Restoring never starts a network request.
    return f"osint.speech.{name}.{MODELS[name].revision}"


def _received(name):
    total = 0
    for file, (size, digest) in MODELS[name].files.items():
        path = folder(name) / file
        try:
            if _verified(path, size, digest):
                total += size
            else:
                total += min(size, path.with_name(file + ".part").stat().st_size)
        except OSError:
            pass
    return total


def status(name):
    size = sum(size for size, _ in MODELS[name].files.values())
    ready = installed(name)
    key = _key(name)
    return {"name": name, "revision": MODELS[name].revision, "size": size,
            "received": size if ready else _received(name),
            "state": "ready" if ready else "downloading" if cache.get(key) else "absent",
            "error": "" if ready else cache.get(key + ".error", "")}


def enqueue(name, run):
    from django_q.tasks import async_task

    async_task("caseorg_osint.speech_models.download", name, run, save=False)


def request_download(name):
    key, run = _key(name), uuid4().hex
    if not installed(name) and cache.add(key, run, EXPIRES):
        cache.delete(key + ".error")
        enqueue(name, run)


def pause(name):
    cache.delete(_key(name))


class _Pause(Exception):
    pass


def _receive(name, run):
    model, dest, key = MODELS[name], folder(name), _key(name)
    deadline = monotonic() + SLICE_SECONDS
    last_check = 0

    def progress(_=0):
        nonlocal last_check
        if partial.stat().st_size > size:
            partial.unlink()
            raise ModelError("Unexpected file size. Start the download again.")
        now = monotonic()
        if now - last_check > 0.5:
            if cache.get(key) != run:
                raise _Pause
            last_check = now
        if now >= deadline:
            if cache.get(key) == run:
                cache.touch(key, EXPIRES)
                enqueue(name, run)
            raise _Pause

    for file, (size, digest) in model.files.items():
        target, partial = dest / file, dest / (file + ".part")
        if target.is_symlink() or partial.is_symlink():
            raise ModelError("Check the model folder for unexpected links.")
        if _verified(target, size, digest):
            continue
        if cache.get(key) != run:
            raise _Pause
        offset = partial.stat().st_size if partial.exists() else 0
        if offset < size:
            HubFetcher().fetch(f"Systran/faster-whisper-{name}", model.revision, file, partial, offset, progress)
        if not _verified(partial, size, digest):
            partial.unlink(missing_ok=True)
            raise ModelError("A model file failed verification. Download it again.")
        partial.replace(target)
    if not installed(name):
        raise ModelError("Unexpected files in the speech model folder. Check the installation.")


def download(name, run):
    """Django Q entry point. A duplicate task must never append to the same partial file."""
    key = _key(name)
    if cache.get(key) != run:
        return
    error = ""
    try:
        directory = folder(name)
        if directory.is_symlink() or directory.parent.is_symlink():
            raise ModelError("Check the model folder for unexpected links.")
        directory.mkdir(parents=True, exist_ok=True)
        with (directory.parent / ".download.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _receive(name, run)
    except _Pause:
        return
    except ModelError as exc:
        error = str(exc)
    except (OSError, HTTPException):
        error = "Download interrupted. Check the connection and available disk space, then try again."
    if cache.get(key) == run:
        if error:
            cache.set(key + ".error", error, 86400)
        cache.delete(key)
