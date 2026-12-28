"""How loud a recording is from moment to moment, for the strip drawn in the player.

One byte for each tenth of a second: the loudest value of the first sound track in that time, 0 to 255. It says nothing
about who speaks or what is said. The bytes are a derived file, like a chat photo's preview: kept beside the write-once
store (``VAULT_DIR/cases/<case>/_derived/media-peaks``) under the recording's sha256, never evidence, never
synchronised, and made again when missing. A small ``.state`` file beside it says that a drawing is being made, or why
it could not be made. The recording is opened to read and never changed.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django_q.tasks import async_task

from caseorg_core.platform import files
from caseorg_core.review import policy

from . import media_sound, scope, volumes
from .models import DocumentVersion

log = logging.getLogger(__name__)

TASK = "caseorg_core.documents.media_peaks.run"
TASK_TIMEOUT_S = 900  # below the queue's own limit
STOP_S = 840  # the work ends itself first, so its state is written
ABANDONED_S = 20 * 60
LAYOUT = "v1"
RATE = 8000
PER_SECOND = 10
STEP = RATE // PER_SECOND
MAX_POINTS = 432_000  # twelve hours at ten a second; a longer recording gets fewer points a second

NO_SOUND, UNREADABLE, TOO_LONG, OFFLINE, STOPPED = "no_sound", "unreadable", "too_long", "offline", "stopped"


class PeaksError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# --------------------------------------------------------------------------- files


def _folder(proceeding) -> Path:
    return Path(settings.VAULT_DIR) / "cases" / str(proceeding.storage_key) / "_derived" / "media-peaks"


def _paths(proceeding, sha256: str) -> tuple[Path, Path]:
    base = _folder(proceeding) / sha256[:2]
    return base / f"{sha256}-{LAYOUT}.bin", base / f"{sha256}-{LAYOUT}.state"


def _owner(version: DocumentVersion, proceeding):
    """The case whose folder holds the drawing: the item's own, so that erasing the item finds it."""
    return version.evidence_item.proceeding or proceeding


def _write(path: Path, data: bytes) -> None:
    temp = path.with_name(f".{uuid.uuid4().hex}.part")
    try:
        temp.write_bytes(data)
        files.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _state(path: Path) -> dict | None:
    """What the state file says; None when there is none, or when the work it names was given up."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        old = time.time() - float(state["at"]) > ABANDONED_S
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "failed", "reason": STOPPED, "token": ""}
    return None if state["state"] == "queued" and old else state


def remove(proceeding, sha256s) -> None:
    """After an item is erased: its drawing goes too."""
    for sha256 in sha256s:
        for path in _paths(proceeding, sha256):
            try:
                files.remove(path)
            except OSError:
                log.exception("Couldn't remove a recording's drawing")


# --------------------------------------------------------------------------- reading and starting


def payload(proceeding, version: DocumentVersion) -> dict:
    """{state: none | working | ready | failed, reason, per_second, duration_s, peaks (base64)}."""
    drawing, state_file = _paths(_owner(version, proceeding), version.blob.sha256)
    out = {"state": "none", "reason": "", "per_second": None, "duration_s": None, "peaks": ""}
    try:
        head, _, peaks = drawing.read_bytes().partition(b"\n")
        return {**out, "state": "ready", **json.loads(head), "peaks": base64.b64encode(peaks).decode()}
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        log.exception("A recording's drawing could not be read")
    state = _state(state_file)
    if state is None:
        return out
    if state["state"] == "queued":
        return {**out, "state": "working"}
    return {**out, "state": "failed", "reason": state.get("reason") or STOPPED}


def start(proceeding, version: DocumentVersion, user) -> None:
    """Draw the sound, unless it is drawn or being drawn. A failed drawing is tried again."""
    drawing, state_file = _paths(_owner(version, proceeding), version.blob.sha256)
    if payload(proceeding, version)["state"] in ("ready", "working"):
        return
    _ = version.blob.path  # raises VolumeOffline: nothing is started for a drive that is not connected
    drawing.parent.mkdir(parents=True, exist_ok=True)
    files.remove(drawing)  # there only when it could not be read
    files.remove(state_file)  # a failure, or work that was given up
    token = uuid.uuid4().hex
    try:  # made only if it is not there, so two starts at once give one task
        with open(state_file, "x", encoding="utf-8") as f:
            json.dump({"state": "queued", "at": time.time(), "token": token}, f)
    except FileExistsError:
        return
    transaction.on_commit(lambda: async_task(TASK, version.pk, proceeding.pk, user.pk, token, timeout=TASK_TIMEOUT_S,
                                             task_name=f"media-peaks-{version.pk}-{token[:8]}"))


# --------------------------------------------------------------------------- the task


def run(version_id: int, proceeding_id: int, user_id: int, token: str) -> None:
    """Worker task. Does nothing when its state file is gone or names another start."""
    from django.contrib.auth import get_user_model

    from caseorg_core.cases.models import Proceeding

    version = DocumentVersion.objects.select_related("blob", "evidence_item__proceeding").filter(pk=version_id).first()
    proceeding = Proceeding.objects.filter(pk=proceeding_id).first()
    user = get_user_model().objects.filter(pk=user_id).first()
    if version is None or proceeding is None or user is None:
        return
    drawing, state_file = _paths(_owner(version, proceeding), version.blob.sha256)

    def current() -> bool:
        state = _state(state_file)
        return bool(state and state["state"] == "queued" and state["token"] == token)

    if not current():
        return
    if not (scope.all_visible_versions(proceeding).filter(pk=version.pk).exists()
            and policy.decide(user, proceeding, version=version, destination=policy.UI).allowed):
        files.remove(state_file)
        return
    try:
        per_second, duration, peaks = _draw(version)
        head = json.dumps({"per_second": per_second, "duration_s": duration}).encode()
        if current():  # the item may have been erased meanwhile
            _write(drawing, head + b"\n" + peaks)
            files.remove(state_file)
        return
    except PeaksError as exc:
        reason = exc.reason
    except volumes.VolumeOffline:
        reason = OFFLINE
    except Exception:  # noqa: BLE001 - the work must end in a written state
        log.exception("Drawing the sound of version %s failed", version_id)
        reason = STOPPED
    if current():
        _write(state_file, json.dumps({"state": "failed", "reason": reason, "at": time.time(), "token": token}).encode())


def _draw(version: DocumentVersion) -> tuple[float, float, bytes]:
    with open(version.blob.path, "rb") as sound:
        return measure(sound)


def measure(sound, *, stop_after: float = STOP_S) -> tuple[float, float, bytes]:
    """(points a second, length in seconds, points) of the first sound track in an open file, read a piece at a time."""
    try:
        import numpy as np
    except ImportError as exc:
        raise PeaksError(STOPPED) from exc
    began = time.monotonic()
    points = bytearray()
    rest = np.zeros(0, dtype=np.int16)
    heard = 0  # samples so far

    def add(samples) -> None:
        nonlocal rest
        rest = np.concatenate([rest, samples])
        whole = len(rest) // STEP * STEP
        if whole:
            loudest = np.abs(rest[:whole].astype(np.int32)).reshape(-1, STEP).max(axis=1)
            points.extend((loudest * 255 // 32768).astype(np.uint8).tobytes())
            rest = rest[whole:]

    try:
        for samples in media_sound.pieces(sound, RATE):
            if time.monotonic() - began > stop_after:
                raise PeaksError(TOO_LONG)
            heard += len(samples)
            add(samples)
    except media_sound.NoSound as exc:
        raise PeaksError(NO_SOUND) from exc
    except media_sound.SoundError as exc:
        raise PeaksError(UNREADABLE) from exc
    length = round(heard / RATE, 2)
    if len(rest):
        add(np.zeros(STEP - len(rest), dtype=np.int16))
    fewer = -(-len(points) // MAX_POINTS)
    if fewer > 1:
        values = np.frombuffer(bytes(points) + b"\0" * (-len(points) % fewer), dtype=np.uint8)
        points = bytearray(values.reshape(-1, fewer).max(axis=1).tobytes())
    return PER_SECOND / fewer, length, bytes(points)
