"""The app's own command (``manage.py restore_backup``) and the desktop program that started it, talking in lines of JSON.

The desktop program owns the local server and the background worker, so only it can stop and start them. This side asks
and waits for the answer:

    first line in   {"plan": ..., "word": ..., "key": ...}      (``restore_plan.confirm`` gave the key)
    out             {"restore": "stop"} or {"restore": "start"}
    in              {"ok": true} or {"ok": false, "message": "..."}
    last line out   {"restore": "done", ...} or {"restore": "failed", "message": ..., "running": true or false}

When the other side is gone, reading ends, which counts as "no": the old copy then gets its place back.
"""

from __future__ import annotations

import json
from typing import TextIO

from .backups import BackupError


def read(source: TextIO) -> dict:
    line = source.readline()
    try:
        found = json.loads(line)
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise BackupError("The app stopped answering.")
    return found


class Shell:
    """``restore_plan.Services``, carried out by the desktop program."""

    def __init__(self, source: TextIO, out: TextIO):
        self.source, self.out, self.running = source, out, True

    def say(self, **words) -> None:
        self.out.write(json.dumps(words) + "\n")
        self.out.flush()

    def _ask(self, what: str) -> None:
        self.running = False  # until the answer says otherwise
        self.say(restore=what)
        answer = read(self.source)
        if answer.get("ok") is not True:
            raise BackupError(str(answer.get("message") or "A part of the app did not answer."))

    def stop(self) -> None:
        self._ask("stop")

    def start(self) -> None:
        self._ask("start")
        self.running = True
