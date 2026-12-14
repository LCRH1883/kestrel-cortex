"""Iterate an MBOX archive from a read-only staging copy.

Python's mailbox.mbox finds message boundaries at lines that start with
"From " after a blank line. Body lines escaped as ">From " stay exactly as
they are in the archive (mboxo and mboxrd escaping are indistinguishable, so
nothing is un-escaped). Each member's bytes are the exact archive slice
without its From_ separator line.
"""

import mailbox
from dataclasses import dataclass
from pathlib import Path

MAX_MESSAGES = 20000


@dataclass
class Member:
    index: int
    offset: int | None
    data: bytes
    from_line: str = ""
    error: str = ""


def iterate(path: Path):
    box = mailbox.mbox(str(path), create=False)
    try:
        keys = box.keys()
        toc = getattr(box, "_toc", {}) or {}
        with open(path, "rb") as raw:
            for index, key in enumerate(keys):
                if index >= MAX_MESSAGES:
                    yield Member(index=index, offset=None, data=b"",
                                 error=f"Archive has more than {MAX_MESSAGES} messages; the rest were not extracted")
                    return
                start = toc.get(key, (None, None))[0]
                from_line = ""
                if start is not None:
                    raw.seek(start)
                    from_line = raw.readline().decode("latin-1").rstrip("\r\n")
                try:
                    data = box.get_bytes(key)
                except Exception as exc:  # noqa: BLE001
                    yield Member(index=index, offset=start, data=b"",
                                 error=f"Message {index + 1} could not be read ({type(exc).__name__})")
                    continue
                yield Member(index=index, offset=start, data=data, from_line=from_line)
    finally:
        box.close()
