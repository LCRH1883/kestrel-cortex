"""List or extract the files attached to one preserved email, in a bounded helper process."""

import json
import resource
import sys
import tempfile

from .document_reading import Unreadable, attached_parts, parse_email


def main(extension, wanted=None):
    # The caller passes the verified open file, so a parser never reopens the vault by name.
    with tempfile.NamedTemporaryFile(suffix=extension) as copy:
        copy.write(sys.stdin.buffer.read())
        copy.flush()
        message = parse_email(copy.name, extension)
    items, payload = [], b""
    for part in attached_parts(message):
        items.append({
            "part": part.path, "filename": part.filename_raw, "content_type": part.content_type,
            "size": part.size, "message": part.role == "embedded_message", "exact": part.exact, "note": part.note,
        })
        if part.path == wanted:
            payload = part.payload or b""
    return {"items": items}, payload


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024**2, 1024 * 1024**2))
    try:
        header, data = main(*sys.argv[1:])
    except Unreadable as exc:
        header, data = {"items": [], "unreadable": str(exc)}, b""
    sys.stdout.buffer.write(json.dumps(header).encode() + b"\n" + data)
