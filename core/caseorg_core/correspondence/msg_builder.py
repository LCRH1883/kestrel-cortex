"""Build small synthetic Outlook .msg files for tests and the demo seed ([MS-OXMSG] layout, written with extract-msg's OleWriter).

Only what the adapter reads: message class, subject, bodies (plain / HTML /
compressed RTF), ids, transport headers, sender, recipients, a submit time,
by-value attachments and attached messages. Invented content only.
"""

import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone

from extract_msg.ole_writer import OleWriter

PT_LONG, PT_TIME, PT_UNICODE, PT_BINARY, PT_OBJECT = 0x0003, 0x0040, 0x001F, 0x0102, 0x000D
STORE_UNICODE = 0x00040000


@dataclass
class Att:
    filename: str = ""
    data: bytes = b""
    mime: str = "application/octet-stream"
    content_id: str = ""
    hidden: bool = False
    embedded: "Msg | None" = None


@dataclass
class Msg:
    subject: str = ""
    body: str | None = None
    html: bytes | None = None
    rtf: bytes | None = None  # uncompressed RTF; stored "uncompressed" per MS-OXRTFCP
    message_id: str = ""
    in_reply_to: str = ""
    headers: str = ""
    sender_name: str = ""
    sender_email: str = ""
    to: list[tuple[str, str]] = field(default_factory=list)
    cc: list[tuple[str, str]] = field(default_factory=list)
    sent: datetime | None = None
    attachments: list[Att] = field(default_factory=list)
    message_class: str = "IPM.Note"


def _tag(prop_id: int, prop_type: int) -> str:
    return f"__substg1.0_{prop_id:04X}{prop_type:04X}"


def _entry(prop_id: int, prop_type: int, value: bytes) -> bytes:
    return struct.pack("<II", (prop_id << 16) | prop_type, 0x6) + value.ljust(8, b"\0")


def _filetime(when: datetime) -> bytes:
    delta = when.astimezone(timezone.utc) - datetime(1601, 1, 1, tzinfo=timezone.utc)
    return struct.pack("<Q", int(delta.total_seconds() * 10_000_000))


def _rtf_uncompressed(rtf: bytes) -> bytes:
    # MS-OXRTFCP header: CompSize, RawSize, CompType "MELA" (uncompressed), CRC 0.
    return struct.pack("<II", len(rtf) + 12, len(rtf)) + b"MELA" + struct.pack("<I", 0) + rtf


class _Writer:
    def __init__(self):
        self.ole = OleWriter()

    def storage(self, path: str) -> None:
        self.ole.addEntry(path, storage=True)

    def stream(self, path: str, data: bytes) -> None:
        self.ole.addEntry(path, data=data)

    def string(self, base: str, prop_id: int, text: str, props: list[bytes]) -> None:
        data = text.encode("utf-16-le")
        self.stream(f"{base}{_tag(prop_id, PT_UNICODE)}", data)
        props.append(_entry(prop_id, PT_UNICODE, struct.pack("<I", len(data) + 2)))

    def binary(self, base: str, prop_id: int, data: bytes, props: list[bytes]) -> None:
        self.stream(f"{base}{_tag(prop_id, PT_BINARY)}", data)
        props.append(_entry(prop_id, PT_BINARY, struct.pack("<I", len(data))))

    def message(self, m: Msg, base: str, top: bool) -> None:
        props: list[bytes] = [_entry(0x340D, PT_LONG, struct.pack("<I", STORE_UNICODE))]
        self.string(base, 0x001A, m.message_class, props)
        if m.subject:
            self.string(base, 0x0037, m.subject, props)
        if m.body is not None:
            self.string(base, 0x1000, m.body, props)
        if m.html is not None:
            self.binary(base, 0x1013, m.html, props)
        if m.rtf is not None:
            self.binary(base, 0x1009, _rtf_uncompressed(m.rtf), props)
        if m.message_id:
            self.string(base, 0x1035, m.message_id, props)
        if m.in_reply_to:
            self.string(base, 0x1042, m.in_reply_to, props)
        if m.headers:
            self.string(base, 0x007D, m.headers, props)
        if m.sender_name:
            self.string(base, 0x0C1A, m.sender_name, props)
        if m.sender_email:
            self.string(base, 0x0C1F, m.sender_email, props)
            self.string(base, 0x5D01, m.sender_email, props)
            self.string(base, 0x0C1E, "SMTP", props)
        if m.sent:
            props.append(_entry(0x0039, PT_TIME, _filetime(m.sent)))
            props.append(_entry(0x0E06, PT_TIME, _filetime(m.sent)))

        recipients = [(1, n, a) for n, a in m.to] + [(2, n, a) for n, a in m.cc]
        for i, (rtype, name, address) in enumerate(recipients):
            rbase = f"{base}__recip_version1.0_#{i:08X}/"
            self.storage(rbase.rstrip("/"))
            rprops = [_entry(0x0C15, PT_LONG, struct.pack("<I", rtype)), _entry(0x3000, PT_LONG, struct.pack("<I", i))]
            self.string(rbase, 0x3001, name, rprops)
            self.string(rbase, 0x3003, address, rprops)
            self.string(rbase, 0x39FE, address, rprops)
            self.string(rbase, 0x3002, "SMTP", rprops)
            self.stream(f"{rbase}__properties_version1.0", b"\0" * 8 + b"".join(rprops))

        for i, att in enumerate(m.attachments):
            abase = f"{base}__attach_version1.0_#{i:08X}/"
            self.storage(abase.rstrip("/"))
            aprops = [_entry(0x0E21, PT_LONG, struct.pack("<I", i))]
            if att.embedded is not None:
                aprops.append(_entry(0x3705, PT_LONG, struct.pack("<I", 5)))
                inner = f"{abase}{_tag(0x3701, PT_OBJECT)}/"
                self.storage(inner.rstrip("/"))
                aprops.append(_entry(0x3701, PT_OBJECT, struct.pack("<I", 0xFFFFFFFF)))
                self.message(att.embedded, inner, top=False)
                if att.filename:
                    self.string(abase, 0x3001, att.filename, aprops)
            else:
                aprops.append(_entry(0x3705, PT_LONG, struct.pack("<I", 1)))
                self.binary(abase, 0x3701, att.data, aprops)
                self.string(abase, 0x3707, att.filename, aprops)
                self.string(abase, 0x3704, att.filename[:12], aprops)
                self.string(abase, 0x370E, att.mime, aprops)
                if att.content_id:
                    self.string(abase, 0x3712, att.content_id, aprops)
                if att.hidden:
                    aprops.append(_entry(0x7FFE, 0x000B, struct.pack("<H", 1)))
            self.stream(f"{abase}__properties_version1.0", b"\0" * 8 + b"".join(aprops))

        n_r, n_a = len(recipients), len(m.attachments)
        header = b"\0" * 8 + struct.pack("<IIII", n_r, n_a, n_r, n_a) + (b"\0" * 8 if top else b"")
        self.stream(f"{base}__properties_version1.0", header + b"".join(props))


def build(m: Msg) -> bytes:
    w = _Writer()
    w.storage("__nameid_version1.0")
    for stream in ("00020102", "00030102", "00040102"):
        w.stream(f"__nameid_version1.0/__substg1.0_{stream}", b"")
    w.message(m, "", top=True)
    import io

    buf = io.BytesIO()
    w.ole.write(buf)
    return buf.getvalue()
