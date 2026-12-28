"""Speech models on this machine: the short list offered, the folder they live in, downloading one on request.

Models are not shipped with the app and nothing is ever downloaded by itself. A download is a queue task started by
the user: it fetches the model's files into the models folder (``SPEECH_MODELS_DIR``; by default a folder beside the
evidence store, never inside it), continues where it stopped (a stopped or failed download keeps its ``.part``
files; a long one is worked through in several queue tasks), then reads every file back, checks it against the
sha256 the download site states, and records each file's sha256 on ``SpeechModel``. From then on the model is only
read from disk: transcribing works offline, and a model whose files no longer match what was recorded is refused.

A model copied into the folder by hand (a machine that is never online) is taken into use with ``adopt``.
``fetcher`` is the only thing here that talks to the network; a test puts a fake there.
"""

from __future__ import annotations

import fnmatch
import hashlib
import logging
import os
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.platform.files import replace

from ..models import SpeechModel
from . import speech_engine
from .speech_fetch import HubFetcher, ModelError, RemoteFile  # noqa: F401  (ModelError is raised from here too)

log = logging.getLogger(__name__)

TASK = "caseorg_core.chats.services.speech_models.download"
TASK_TIMEOUT_S = 600  # the queue's limit for one task
BUDGET_S = 420  # nothing more is fetched after this long in one task; the rest goes to a follow-up task
STALE = timedelta(seconds=TASK_TIMEOUT_S + 120)
PROGRESS_EVERY_S = 1.0
CHUNK = 1024 * 1024
# The files a model consists of (the same list the engine itself would fetch); anything else is left alone.
PATTERNS = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*")
REQUIRED = ("config.json", "model.bin", "tokenizer.json", "vocabulary.*")
Status = SpeechModel.Status
ACTIVE = (Status.QUEUED, Status.DOWNLOADING)
clock = time.monotonic
fetcher = HubFetcher()


@dataclass(frozen=True)
class Entry:
    repo: str
    approx_bytes: int
    note: str
    offered: bool = True  # False: not offered for download, but taken into use when copied into the folder
    recommended: bool = False


CATALOG: dict[str, Entry] = {
    "small": Entry("Systran/faster-whisper-small", 486_000_000, "Quick; weaker on Korean"),
    "large-v3-turbo": Entry("mobiuslabsgmbh/faster-whisper-large-v3-turbo", 1_620_000_000,
                            "Good Korean and English, about as fast as small on a recent computer", recommended=True),
    "large-v3": Entry("Systran/faster-whisper-large-v3", 3_090_000_000, "Best, slowest"),
    "tiny": Entry("Systran/faster-whisper-tiny", 78_000_000, "Rough; for trying things out", offered=False),
}
PREFERRED = ("large-v3-turbo", "large-v3", "small", "tiny")


class _Cancelled(Exception):
    pass


class _Later(Exception):
    pass


def models_dir() -> Path:
    configured = getattr(settings, "SPEECH_MODELS_DIR", None) or os.environ.get("SPEECH_MODELS_DIR")
    return Path(configured) if configured else Path(settings.VAULT_DIR).resolve().parent / "speech-models"


def model_dir(name: str) -> Path:
    if name not in CATALOG:
        raise ModelError("That speech model is not one this app knows.", 404)
    return models_dir() / speech_engine.ENGINE_NAME / name


def folder_state() -> dict:
    """Where models are kept and whether the app can write there, in words."""
    root = models_dir()
    try:
        vault = Path(settings.VAULT_DIR).resolve()
        if root.resolve() == vault or vault in root.resolve().parents:
            return {"path": str(root), "ok": False, "detail": "The models folder is inside the evidence store. "
                    "Set SPEECH_MODELS_DIR to a folder outside it."}
        root.mkdir(parents=True, exist_ok=True)
        if not os.access(root, os.W_OK | os.X_OK):
            raise PermissionError
    except OSError:
        return {"path": str(root), "ok": False, "detail": "The app can't write to this folder. Set SPEECH_MODELS_DIR "
                "to a folder it can write to."}
    return {"path": str(root), "ok": True, "detail": ""}


def wanted(name: str) -> bool:
    return "/" not in name and "\\" not in name and any(fnmatch.fnmatchcase(name, p) for p in PATTERNS)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_sha256(files: list[dict]) -> str:
    """One sha256 for the whole model: of its file names and their sha256, in name order."""
    lines = "\n".join(f"{f['name']}:{f['sha256']}" for f in sorted(files, key=lambda f: f["name"]))
    return hashlib.sha256(lines.encode()).hexdigest()


# ------------------------------------------------------------------ what the settings page shows


def _retire_stale() -> None:
    old = timezone.now() - STALE
    for row in SpeechModel.objects.filter(status=Status.DOWNLOADING):
        if (row.heartbeat_at or row.updated_at) < old:
            _end(row, Status.FAILED, "The download stopped responding. What was downloaded is kept; start it again "
                                     "to go on.")


def model_out(name: str, row: SpeechModel | None) -> dict:
    entry = CATALOG[name]
    here = row is not None and row.status != Status.REMOVED
    return {
        "name": name, "engine": speech_engine.ENGINE_NAME, "offered": entry.offered, "recommended": entry.recommended,
        "note": entry.note, "approx_bytes": entry.approx_bytes, "repo": entry.repo,
        "status": row.status if here else "none",
        "status_label": row.get_status_display() if here else "Not downloaded",
        "size": row.size if here else 0, "done_bytes": row.done_bytes if here else 0,
        "files": row.files if here else [], "sha256": row.sha256 if here else "",
        "revision": row.revision if here else "", "copied_in": bool(here and row.status == Status.INSTALLED
                                                                    and not row.repo),
        "error": row.error if here else "", "cancel_requested": bool(here and row.cancel_requested),
        "installed_at": row.installed_at if here else None,
    }


def listing() -> dict:
    _retire_stale()
    rows = {r.name: r for r in SpeechModel.objects.all()}
    shown = [n for n, e in CATALOG.items() if e.offered or (n in rows and rows[n].status != Status.REMOVED)]
    default = default_model()
    return {"folder": folder_state(), "engine": {"name": speech_engine.engine.name,
                                                 "available": speech_engine.engine.available()},
            "default": default.name if default else None, "models": [model_out(n, rows.get(n)) for n in shown]}


def default_model() -> SpeechModel | None:
    rows = {r.name: r for r in SpeechModel.objects.filter(status=Status.INSTALLED)}
    return next((rows[n] for n in PREFERRED if n in rows), None)


# ------------------------------------------------------------------ download


def _queue(name: str, follow_up: bool = False) -> None:
    transaction.on_commit(lambda: async_task(TASK, name, follow_up, timeout=TASK_TIMEOUT_S,
                                             task_name=f"speech-model-{name}-{int(time.time())}"))


def start_download(name: str, user) -> SpeechModel:
    entry = CATALOG.get(name)
    if entry is None or not entry.offered:
        raise ModelError("That speech model is not offered for download.", 404)
    folder = folder_state()
    if not folder["ok"]:
        raise ModelError(folder["detail"])
    _retire_stale()
    with transaction.atomic():
        row, created = SpeechModel.objects.select_for_update().get_or_create(name=name,
                                                                             defaults={"repo": entry.repo})
        if row.status == Status.INSTALLED:
            raise ModelError(f"The speech model {name} is already installed.", 409)
        if row.status in ACTIVE and not created:
            raise ModelError(f"The speech model {name} is already being downloaded.", 409)
        row.status, row.cancel_requested, row.error = Status.QUEUED, False, ""
        row.engine, row.repo, row.requested_by = speech_engine.ENGINE_NAME, entry.repo, user
        row.heartbeat_at = timezone.now()
        row.save()
        _queue(name)
    return row


def cancel(name: str) -> SpeechModel:
    row = SpeechModel.objects.filter(name=name, status__in=ACTIVE).first()
    if row is None:
        raise ModelError("No download of that speech model is going.", 409)
    SpeechModel.objects.filter(id=row.id).update(cancel_requested=True)
    SpeechModel.objects.filter(id=row.id, status=Status.QUEUED).update(status=Status.CANCELLED)
    row.refresh_from_db()
    return row


def _end(row: SpeechModel, status: str, error: str = "") -> None:
    SpeechModel.objects.filter(id=row.id).update(status=status, error=error[:2000], updated_at=timezone.now())


def download(name: str, follow_up: bool = False, budget_s: float = BUDGET_S) -> str:
    """Worker task. Only a queued download starts (a follow-up task only continues a running one)."""
    row = SpeechModel.objects.filter(name=name).first()
    if row is None or name not in CATALOG:
        return "skipped"
    if follow_up:
        if row.status != Status.DOWNLOADING:
            return "skipped"
    elif not SpeechModel.objects.filter(id=row.id, status=Status.QUEUED).update(status=Status.DOWNLOADING,
                                                                               heartbeat_at=timezone.now()):
        return "skipped"
    try:
        _fetch_all(row, clock() + budget_s)
    except _Later:
        with transaction.atomic():
            _queue(name, follow_up=True)
        return "continuing"
    except _Cancelled:
        _end(row, Status.CANCELLED)
        return "cancelled"
    except ModelError as exc:
        _end(row, Status.FAILED, str(exc))
        return "failed"
    except Exception:  # noqa: BLE001 - the download must end in a recorded state
        log.exception("Speech model download %s failed", name)
        _end(row, Status.FAILED, "The download stopped unexpectedly. What was downloaded is kept; start it again to "
                                 "go on.")
        return "failed"
    return "installed"


def _fetch_all(row: SpeechModel, deadline: float) -> None:
    entry, folder = CATALOG[row.name], model_dir(row.name)
    folder.mkdir(parents=True, exist_ok=True)
    revision, remote = fetcher.listing(entry.repo, row.revision or None)
    remote = [f for f in remote if wanted(f.name)]
    names = [f.name for f in remote]
    if not all(any(fnmatch.fnmatchcase(n, p) for n in names) for p in REQUIRED):
        raise ModelError("The download site did not list the files this model needs.")
    total = sum(f.size for f in remote)
    SpeechModel.objects.filter(id=row.id).update(revision=revision[:64], size=total)
    state = {"at": 0.0}

    def on_disk() -> int:
        n = 0
        for f in remote:
            for path in (folder / f.name, folder / f"{f.name}.part"):
                if path.is_file():
                    n += min(path.stat().st_size, f.size)
                    break
        return n

    def tick(_n: int = 0, force: bool = False) -> None:
        now = clock()
        if not force and now - state["at"] < PROGRESS_EVERY_S:
            return
        state["at"] = now
        SpeechModel.objects.filter(id=row.id).update(done_bytes=on_disk(), heartbeat_at=timezone.now())
        if SpeechModel.objects.filter(id=row.id, cancel_requested=True).exists():
            raise _Cancelled()
        if now > deadline:
            raise _Later()

    for f in remote:
        final, part = folder / f.name, folder / f"{f.name}.part"
        if final.is_file() and final.stat().st_size == f.size:
            continue
        tick(force=True)
        offset = part.stat().st_size if part.is_file() else 0
        if offset > f.size:
            part.unlink()
            offset = 0
        if offset < f.size or not part.is_file():
            fetcher.fetch(entry.repo, revision, f.name, part, offset, tick)
        if part.stat().st_size != f.size:
            raise ModelError(f"{f.name} did not download completely. Start the download again to go on.")
        replace(part, final)
    files = []
    for f in remote:
        digest = sha256_file(folder / f.name)
        if f.sha256 and digest != f.sha256:
            (folder / f.name).unlink()
            raise ModelError(f"{f.name} was damaged in the download and was removed. Start the download again.")
        files.append({"name": f.name, "size": f.size, "sha256": digest})
    _install(row, files, total)


def _install(row: SpeechModel, files: list[dict], total: int) -> None:
    SpeechModel.objects.filter(id=row.id).update(
        status=Status.INSTALLED, files=files, sha256=manifest_sha256(files), size=total, done_bytes=total, error="",
        cancel_requested=False, installed_at=timezone.now(), heartbeat_at=timezone.now(), updated_at=timezone.now())


# ------------------------------------------------------------------ copied in by hand, removed, checked before use


def adopt(name: str, user) -> SpeechModel:
    """Take a model that was copied into its folder by hand into use, recording each file's sha256."""
    folder = model_dir(name)
    found = sorted(p for p in folder.iterdir() if p.is_file() and wanted(p.name)) if folder.is_dir() else []
    names = [p.name for p in found]
    if not all(any(fnmatch.fnmatchcase(n, p) for n in names) for p in REQUIRED):
        raise ModelError(f"No complete model was found in {folder}. It needs config.json, model.bin, tokenizer.json "
                         "and a vocabulary file.")
    with transaction.atomic():
        row, created = SpeechModel.objects.select_for_update().get_or_create(name=name)
        if row.status in ACTIVE and not created:
            raise ModelError(f"The speech model {name} is being downloaded.", 409)
        files = [{"name": p.name, "size": p.stat().st_size, "sha256": sha256_file(p)} for p in found]
        if row.status != Status.INSTALLED or manifest_sha256(files) != row.sha256:
            row.repo, row.revision, row.requested_by, row.engine = "", "", user, speech_engine.ENGINE_NAME
            row.save()
            _install(row, files, sum(f["size"] for f in files))
    row.refresh_from_db()
    return row


def remove(name: str) -> SpeechModel:
    """Delete a model's files from the models folder. Transcripts it made stay, with its name and sha256."""
    row = SpeechModel.objects.filter(name=name).exclude(status=Status.REMOVED).first()
    if row is None:
        raise ModelError("That speech model is not on this computer.", 404)
    if row.status in ACTIVE:
        raise ModelError("Stop the download first.", 409)
    folder = model_dir(name)
    if folder.is_dir():
        for path in folder.iterdir():
            if path.is_file() and (wanted(path.name) or (path.name.endswith(".part") and wanted(path.name[:-5]))):
                path.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()
    SpeechModel.objects.filter(id=row.id).update(status=Status.REMOVED, files=[], done_bytes=0, error="",
                                                 cancel_requested=False, updated_at=timezone.now())
    row.refresh_from_db()
    return row


_checked: dict[str, tuple] = {}  # model sha256 -> the files' sizes and times when they were last read back


def ready(name: str | None = None) -> tuple[SpeechModel, Path]:
    """The installed model to use (the one named, or the best installed), with its files checked against what was
    recorded. Raises ModelError with the reason in words."""
    row = SpeechModel.objects.filter(name=name).first() if name else default_model()
    if row is None or row.status != Status.INSTALLED:
        raise ModelError(f"The speech model {name} is not installed." if name else
                         "No speech model is installed yet. Download one under Settings › Local AI › Speech.")
    folder = model_dir(row.name)
    try:
        stamp = tuple((f["name"], (folder / f["name"]).stat().st_size, (folder / f["name"]).stat().st_mtime_ns)
                      for f in row.files)
        if _checked.get(row.sha256) != stamp:
            for f in row.files:
                if (folder / f["name"]).stat().st_size != f["size"] or sha256_file(folder / f["name"]) != f["sha256"]:
                    raise ModelError(f"The files of the speech model {row.name} are not the ones that were recorded. "
                                     "Remove it and download it again.")
            _checked[row.sha256] = stamp
    except OSError as exc:
        raise ModelError(f"The files of the speech model {row.name} can't be read. Remove it and download it "
                         "again.") from exc
    return row, folder
