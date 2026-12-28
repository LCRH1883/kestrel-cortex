"""Iterate an MBOX archive from a read-only staging copy.

A From_ envelope can follow a non-blank body line. A sentence starting with
"From " is not an envelope. Escaped ">From " lines stay exactly as stored.
The member is a byte slice without the envelope or the separating blank line.
"""

import re
from dataclasses import dataclass
from pathlib import Path

MAX_MESSAGES = 20000
_ENVELOPE = re.compile(
    rb"From [^ \t\r\n]+[ \t]+(?:[A-Za-z]{3},?[ \t]+)?"
    rb"(?:[A-Za-z]{3}[ \t]+\d{1,2}|\d{1,2}[ \t]+[A-Za-z]{3}|\d{4}-\d{2}-\d{2})"
    rb"[ \t]+(?:\d{4}[ \t]+)?\d{1,2}:\d{2}(?::\d{2})?(?:[ \t].*)?$"
)
# Some exporters include only the sender or an unconventional date.
_SENDER = re.compile(rb"From (?:[^ \t\r\n]+@[^ \t\r\n]+|MAILER-DAEMON|<>|-)(?:[ \t].*)?$")
_HEADER = re.compile(rb"[!-9;-~]+:")


@dataclass
class Member:
    index: int
    offset: int | None
    data: bytes
    from_line: str = ""
    error: str = ""


def _envelopes(raw):
    while True:
        offset = raw.tell()
        line = raw.readline()
        if not line:
            return
        if not line.startswith(b"From "):
            continue
        line = line.rstrip(b"\r\n")
        if _ENVELOPE.fullmatch(line) or (_SENDER.fullmatch(line) and _HEADER.match(raw.peek(256))):
            yield offset, raw.tell(), line.decode("latin-1").replace("\x00", "\ufffd")


def iterate(path: Path):
    with path.open("rb") as scan, path.open("rb") as raw:
        envelopes = _envelopes(scan)
        current = next(envelopes, None)
        if current is None:
            yield Member(0, None, b"", error="No message envelopes were found in this MBOX archive")
            return
        for index in range(MAX_MESSAGES):
            offset, start, envelope = current
            current = next(envelopes, None)
            end = current[0] if current else scan.tell()
            raw.seek(start)
            data = raw.read(end - start)
            if data.endswith(b"\r\n\r\n"):
                data = data[:-2]
            elif data.endswith(b"\n\n"):
                data = data[:-1]
            yield Member(index, offset, data, envelope, "" if data else f"Message {index + 1} is empty")
            if current is None:
                return
        yield Member(MAX_MESSAGES, None, b"",
                     error=f"Archive has more than {MAX_MESSAGES} messages; the rest were not extracted")
