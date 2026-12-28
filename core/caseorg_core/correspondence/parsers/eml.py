"""Parse one RFC 5322 / MIME message from its original bytes.

Pure functions: no database, no network. The caller stores the original
first and passes the vault bytes here. Nothing returned by this module is
ever written back as "the original".

Bounded: MIME nesting is expanded to MAX_DEPTH levels and at most MAX_PARTS
parts per message. Problems become defects or a partial/blocked status; the
original is always kept.
"""

import email.utils
import hashlib
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.generator import BytesGenerator
from email.header import decode_header, make_header
from email.message import Message
from email.parser import BytesParser
from io import BytesIO

from caseorg_core.extraction.html_encoding import declared

from .html_text import html_to_text
from .mail_encoding import attached_message, display_bytes, readable

PARSER_VERSION = f"email-v3/py{sys.version_info.major}.{sys.version_info.minor}"
MAX_DEPTH = 10
MAX_PARTS = 500
MAX_DECODED_BYTES = 256 * 1024 * 1024

ADDRESS_ROLES = [("from", "From"), ("sender", "Sender"), ("to", "To"), ("cc", "Cc"), ("bcc", "Bcc"),
                 ("reply_to", "Reply-To")]
# Generator policy that keeps original header folding when an attached message has to be rebuilt.
_REBUILD = policy.default.clone(refold_source="none", max_line_length=0)


class ParseFailed(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status  # "failed" or "blocked"
        self.message = message


@dataclass
class Part:
    path: str
    parent_path: str | None
    order: int
    depth: int
    content_type: str
    disposition: str
    filename_raw: str
    content_id: str
    charset: str
    transfer_encoding: str
    role: str
    payload: bytes | None = None
    exact: bool = True  # for embedded messages: original octets after any transfer decoding
    note: str = ""

    @property
    def size(self) -> int | None:
        return None if self.payload is None else len(self.payload)

    @property
    def sha256(self) -> str:
        return "" if self.payload is None else hashlib.sha256(self.payload).hexdigest()


@dataclass
class Section:
    segment: str  # header | body | quote | signature
    text: str
    part_path: str = ""
    start: int = 0
    end: int = 0


@dataclass
class Parsed:
    header_block: str
    headers: list[list[str]]
    parts: list[Part]
    defects: list[dict]
    status: str = "parsed"  # parsed | partial | blocked
    status_message: str = ""
    message_id_raw: str | None = None
    message_id: str = ""
    in_reply_to: str = ""
    references: list[str] = field(default_factory=list)
    subject: str = ""
    date_raw: str = ""
    date: datetime | None = None
    date_reported: str = ""
    tz_offset_minutes: int | None = None
    date_precision: str = "unknown"
    received_at: datetime | None = None
    participants: list[tuple[str, int, str, str]] = field(default_factory=list)  # role, pos, name, address
    sections: list[Section] = field(default_factory=list)


# ---------------------------------------------------------------- identifiers


def normalize_id(value: str) -> str:
    """'<ABC@Example.COM>' -> 'ABC@example.com'. Local part keeps its case (RFC 5322)."""
    value = (value or "").strip()
    match = re.search(r"<([^<>]*)>", value)
    token = match.group(1) if match else (value.split()[0] if value.split() else "")
    token = re.sub(r"\s+", "", token)
    if "@" in token:
        local, _, domain = token.rpartition("@")
        token = f"{local}@{domain.lower()}"
    return token[:900]


def ids_in(value: str) -> list[str]:
    found = [normalize_id(f"<{m}>") for m in re.findall(r"<([^<>]+)>", value or "")]
    if not found and (value or "").strip():
        found = [normalize_id(t) for t in value.split()]
    return [f for f in found if f]


# ---------------------------------------------------------------- helpers


_BREAK = rb"(?:\r?\n|\r(?!\n))"
_HEAD_END = re.compile(_BREAK + _BREAK)


def _unfold(value: str) -> str:
    return re.sub(r"(?:\r?\n|\r)[ \t]+", " ", value or "").strip()


def _decode_words(value: str) -> str:
    try:
        return readable(str(make_header(decode_header(_unfold(value)))))
    except Exception:  # noqa: BLE001 - malformed encoded-words: keep raw
        return _unfold(value)


def _header_block(data: bytes) -> str:
    match = _HEAD_END.search(data)
    block = data[: match.start()] if match else data
    return readable(block.decode("utf-8", errors="replace"))


def _split_entity(raw: bytes) -> tuple[bytes, bytes]:
    if raw.startswith(b"\r\n"):
        return b"", raw[2:]
    if raw.startswith((b"\n", b"\r")):
        return b"", raw[1:]
    match = _HEAD_END.search(raw)
    if not match:
        return raw, b""
    return raw[: match.start()], raw[match.end():]


def _split_multipart(body: bytes, boundary: str) -> list[bytes] | None:
    """Cut a multipart body into its raw child entities, or None if it does not line up."""
    try:
        bnd = boundary.encode("ascii")
    except UnicodeEncodeError:
        return None
    marks = list(re.finditer(rb"(?:^|" + _BREAK + rb")--" + re.escape(bnd) + rb"(--)?[ \t]*(?=[\r\n]|$)", body))
    out = []
    for this, nxt in zip(marks, marks[1:]):
        if this.group(1):
            break
        start = this.end()
        if body[start:start + 2] == b"\r\n":
            start += 2
        elif body[start:start + 1] in (b"\n", b"\r"):
            start += 1
        out.append(body[start:nxt.start()])
    return out or None


def _role(part: Message, ctype: str, disposition: str, filename: str) -> str:
    if ctype in {"message/rfc822", "message/global"}:
        return "embedded_message"
    if part.is_multipart():
        return "other"
    if disposition == "attachment":
        return "attachment"
    if ctype == "text/plain" and not filename:
        return "body_text"
    if ctype == "text/html" and not filename:
        return "body_html"
    if disposition == "inline" or part.get("Content-ID"):
        return "inline"
    return "attachment"


def _rebuild(msg: Message) -> bytes:
    buf = BytesIO()
    BytesGenerator(buf, mangle_from_=False, policy=_REBUILD).flatten(msg)
    return buf.getvalue()


# ---------------------------------------------------------------- parse


def parse(data: bytes) -> Parsed:
    try:
        msg = BytesParser(policy=policy.default).parsebytes(data)
    except RecursionError as exc:
        raise ParseFailed("blocked", "MIME structure is nested too deeply to parse safely") from exc
    except Exception as exc:  # noqa: BLE001
        raise ParseFailed("failed", f"The message could not be parsed ({type(exc).__name__})") from exc

    headers = [[readable(name), readable(str(value))] for name, value in msg.raw_items()]
    out = Parsed(header_block=_header_block(data), headers=headers, parts=[], defects=[])
    if "\ufffd" in out.header_block:
        out.defects.append({"path": "", "defect": "HeaderEncoding", "detail": "Check the original header text"})
    _read_headers(msg, out)

    limits: list[str] = []
    try:
        _walk(msg, data, "0" if msg.is_multipart() and not _is_embedded(msg) else "1", None, 0, out, limits,
              [0], [0])
    except RecursionError:
        limits.append("MIME structure is nested too deeply; deeper parts were not expanded")

    for note in limits:
        out.defects.append({"path": "", "defect": "Limit", "detail": note})

    out.sections = _sections(out)
    _classify(msg, out)
    return out


def _is_embedded(msg: Message) -> bool:
    return msg.get_content_type() in {"message/rfc822", "message/global"}


def _read_headers(msg: Message, out: Parsed) -> None:
    raw = {}
    for name, value in out.headers:
        raw.setdefault(name.lower(), []).append(value)

    if "message-id" in raw:
        out.message_id_raw = _unfold(raw["message-id"][0])[:1000]
        out.message_id = normalize_id(out.message_id_raw)
    irt = ids_in(_unfold(raw.get("in-reply-to", [""])[0]))
    out.in_reply_to = irt[0] if irt else ""
    out.references = ids_in(" ".join(_unfold(v) for v in raw.get("references", [])))[:200]
    out.subject = _decode_words(raw.get("subject", [""])[0])[:500]

    if "date" in raw:
        out.date_raw = _unfold(raw["date"][0])[:300]
        _parse_date(out)
    if "received" in raw:
        stamp = _unfold(raw["received"][0]).rpartition(";")[2].strip()
        try:
            when = email.utils.parsedate_to_datetime(stamp)
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            out.received_at = when.astimezone(timezone.utc)
        except (TypeError, ValueError, IndexError, OverflowError):
            pass

    _header_participants(raw, out)


def _header_participants(raw: dict, out: Parsed) -> None:
    """Prefer stored Outlook recipients when present. Use transport headers for any missing role."""
    recorded = {role for role, _, _, _ in out.participants}
    for role, header in ADDRESS_ROLES:
        if role in recorded:
            continue
        values = raw.get(header.lower(), [])
        if not values:
            continue
        try:
            pairs = email.utils.getaddresses([_unfold(v) for v in values])
        except (ValueError, IndexError, RecursionError):
            pairs = []
        if not any(n or a for n, a in pairs) and any(v.strip() for v in values):
            out.defects.append({"path": "", "defect": "AddressHeader", "detail": f"Check the {header} header"})
        pos = 0
        for name, address in pairs:
            if not (name or address):
                continue
            out.participants.append((role, pos, _decode_words(name)[:300], address[:320]))
            pos += 1


def _parse_date(out: Parsed) -> None:
    raw = out.date_raw
    try:
        when = email.utils.parsedate_to_datetime(raw)
        if when.tzinfo:
            when.astimezone(timezone.utc)  # the database must be able to store the UTC instant
    except (TypeError, ValueError, IndexError, OverflowError):
        out.defects.append({"path": "", "defect": "InvalidDateHeader", "detail": "Date header could not be read"})
        return
    if when.tzinfo is None:  # "-0000": time stated, zone explicitly unknown
        out.date = when.replace(tzinfo=timezone.utc)
        out.tz_offset_minutes = None
        out.date_reported = when.isoformat()
    else:
        out.date = when
        out.tz_offset_minutes = int(when.utcoffset().total_seconds() // 60)
        out.date_reported = when.isoformat()
    if re.search(r"\b\d{1,2}:\d{2}:\d{2}\b", raw):
        out.date_precision = "second"
    elif re.search(r"\b\d{1,2}:\d{2}\b", raw):
        out.date_precision = "minute"
    else:
        out.date_precision = "day"


def _walk(part: Message, raw: bytes | None, path: str, parent: str | None, depth: int, out: Parsed,
          limits: list[str], count: list[int], decoded: list[int]) -> None:
    if count[0] >= MAX_PARTS:
        if f"More than {MAX_PARTS} MIME parts" not in " ".join(limits):
            limits.append(f"More than {MAX_PARTS} MIME parts; the rest were not expanded")
        return
    count[0] += 1

    ctype = part.get_content_type()
    disposition = (part.get_content_disposition() or "").lower()
    try:
        filename = part.get_filename() or ""
    except Exception:  # noqa: BLE001
        filename = ""
    role = _role(part, ctype, disposition, filename)
    info = Part(
        path=path, parent_path=parent, order=count[0], depth=depth, content_type=readable(ctype),
        disposition=readable(disposition)[:30], filename_raw=readable(filename)[:500],
        content_id=readable(_unfold(str(part.get("Content-ID", ""))))[:500],
        charset=readable(part.get_content_charset() or "")[:60],
        transfer_encoding=readable(_unfold(str(part.get("Content-Transfer-Encoding", "")))).lower()[:40],
        role=role,
    )
    out.parts.append(info)
    for defect in part.defects:
        out.defects.append({"path": path, "defect": type(defect).__name__, "detail": readable(str(defect))[:200]})
    _, raw_body = _split_entity(raw) if raw is not None else (b"", None)

    if role == "embedded_message":
        inner = part.get_payload()
        inner_msg = inner[0] if isinstance(inner, list) and inner else None
        if raw_body is not None:
            try:
                payload = attached_message(raw_body, info.transfer_encoding)
            except ValueError:
                payload = None
        elif inner_msg is not None and info.transfer_encoding in {"", "7bit", "8bit", "binary"}:
            payload = _rebuild(inner_msg)
            info.exact = False
            info.note = "Attached message rebuilt from the parsed parent (not cut byte-for-byte)"
        else:
            payload = None
        if not payload:
            info.note = "Attached message could not be decoded"
            out.defects.append({"path": path, "defect": "MessageEncoding", "detail": info.note})
            return
        _keep_payload(info, payload, decoded, limits)
        return

    if part.is_multipart():
        children = part.get_payload()
        if not isinstance(children, list):
            return
        if depth + 1 > MAX_DEPTH:
            limits.append(f"MIME nesting deeper than {MAX_DEPTH} levels was not expanded (at part {path})")
            info.note = "Nested parts below this level were not expanded"
            return
        raw_children = None
        boundary = part.get_boundary()
        if raw_body is not None and boundary:
            raw_children = _split_multipart(raw_body, boundary)
            if raw_children is not None and len(raw_children) != len(children):
                raw_children = None
        for i, child in enumerate(children, start=1):
            child_path = str(i) if path == "0" else f"{path}.{i}"
            _walk(child, raw_children[i - 1] if raw_children else None, child_path, path, depth + 1, out, limits,
                  count, decoded)
        return

    before = len(part.defects)
    try:
        payload = part.get_payload(decode=True)
    except Exception:  # noqa: BLE001
        payload = None
        info.note = "Content could not be decoded"
        out.defects.append({"path": path, "defect": "PayloadEncoding", "detail": info.note})
        return
    # The library only reports bad base64 once get_payload has tried to decode it.
    for defect in part.defects[before:]:
        out.defects.append({"path": path, "defect": type(defect).__name__, "detail": readable(str(defect))[:200]})
    if len(part.defects) > before and role in {"inline", "attachment"}:
        info.note = "Attachment transfer encoding needs review"
        return
    if isinstance(payload, str):
        payload = payload.encode("utf-8", errors="surrogateescape")
    _keep_payload(info, payload or b"", decoded, limits)
    if role == "body_html" and not info.charset and (hint := declared(info.payload or b"")):
        info.charset = hint[0][:60]


def _keep_payload(info: Part, payload: bytes, decoded: list[int], limits: list[str]) -> None:
    decoded[0] += len(payload)
    if decoded[0] > MAX_DECODED_BYTES:
        limits.append("Decoded content exceeds the size limit; remaining parts were not decoded")
        info.note = "Not decoded: size limit"
        return
    info.payload = payload


ENCRYPTED_TYPES = {"multipart/encrypted", "application/pgp-encrypted"}


def _classify(msg: Message, out: Parsed) -> None:
    types = {p.content_type for p in out.parts}
    smime = any(
        p.content_type in {"application/pkcs7-mime", "application/x-pkcs7-mime"} for p in out.parts
    ) and "signed-data" not in str(msg.get("Content-Type", "")).lower()
    pgp_inline = any(
        p.role == "body_text" and p.payload and b"-----BEGIN PGP MESSAGE-----" in p.payload for p in out.parts
    )
    if types & ENCRYPTED_TYPES or smime or pgp_inline:
        kind = "S/MIME" if smime else "PGP"
        out.status = "blocked"
        out.status_message = (
            f"Encrypted ({kind}) content. The original is stored unchanged but cannot be read without the key."
        )
        return
    if out.defects:
        out.status = "partial"
        names = sorted({d["defect"] for d in out.defects})
        out.status_message = f"{len(out.defects)} parsing problem(s): {', '.join(names)[:200]}"
    if "multipart/signed" in types and not out.status_message:
        out.status_message = "A digital signature is present; it has not been verified."


# ---------------------------------------------------------------- text sections


def _children(parts: list[Part], path: str) -> list[Part]:
    return [p for p in parts if p.parent_path == path]


def _body_parts(parts: list[Part], node: Part) -> list[Part]:
    if node.content_type == "multipart/alternative":
        kids = _children(parts, node.path)
        for want in ("body_text", "body_html"):
            pick = next((k for k in kids if k.role == want and k.payload and k.payload.strip()), None)
            if pick:
                return [pick]
        nested = next((k for k in kids if k.content_type.startswith("multipart/")), None)
        return _body_parts(parts, nested) if nested else []
    if node.content_type.startswith("multipart/"):
        found = []
        for kid in _children(parts, node.path):
            found.extend(_body_parts(parts, kid))
        return found
    return [node] if node.role in {"body_text", "body_html"} else []


def body_text_of(part: Part, defects: list[dict] | None = None) -> str:
    if part.payload is None:
        return ""
    text, changed = display_bytes(part.payload, part.charset)
    if changed and defects is not None:
        defects.append({"path": part.path, "defect": "BodyEncoding", "detail": "Check the original body text"})
    text = text.replace("\r\n", "\n")
    return html_to_text(text) if part.role == "body_html" else text


def _decode_payload(part: Part) -> str:
    return display_bytes(part.payload or b"", part.charset)[0]


def _sections(out: Parsed) -> list[Section]:
    sections = [Section("header", header_summary(out))]
    if not out.parts:
        return sections
    for part in _body_parts(out.parts, out.parts[0]):
        text = body_text_of(part, out.defects)
        for segment, start, end in segment_text(text):
            sections.append(Section(segment, text[start:end], part.path, start, end))
    return sections


def header_summary(out: Parsed) -> str:
    def people(role: str) -> str:
        return ", ".join(
            f"{name} <{addr}>" if name and addr else (name or addr) for r, _, name, addr in out.participants if r == role
        )

    lines = [f"From: {people('from')}"]
    for role, label in (("to", "To"), ("cc", "Cc"), ("bcc", "Bcc")):
        if any(p[0] == role for p in out.participants):
            lines.append(f"{label}: {people(role)}")
    lines.append(f"Date: {out.date_raw or '(no Date header)'}")
    lines.append(f"Subject: {out.subject or '(no subject)'}")
    return "\n".join(lines)


ATTRIBUTION = re.compile(r"^\s*(On\s.{1,300}\swrote:|.{1,200}\swrote:)\s*$", re.IGNORECASE)
ORIGINAL = re.compile(r"^\s*-{2,}\s*(Original Message|Forwarded message|Begin forwarded message)\s*-*\s*:?\s*$",
                      re.IGNORECASE)
OUTLOOK_FROM = re.compile(r"^\s*From:\s.+$")
OUTLOOK_NEXT = re.compile(r"^\s*(Sent|Date|To):\s", re.IGNORECASE)


def segment_text(text: str) -> list[tuple[str, int, int]]:
    """Split a body into (segment, start, end) runs: body, quote, signature.

    Offsets are code-point offsets into `text`; every character belongs to
    exactly one run, so nothing is discarded.
    """
    lines = text.splitlines(keepends=True)
    runs: list[list] = []
    pos = 0
    mode = "body"
    rest_quoted = False
    for i, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if rest_quoted:
            seg = "quote"
        elif ORIGINAL.match(bare) or (
            OUTLOOK_FROM.match(bare) and any(OUTLOOK_NEXT.match(n) for n in lines[i + 1:i + 3])
        ):
            rest_quoted = True
            seg = "quote"
        elif bare.lstrip().startswith(">") or ATTRIBUTION.match(bare):
            seg = "quote"
        elif bare in {"-- ", "--"}:
            mode = "signature"
            seg = "signature"
        elif not bare.strip():
            seg = runs[-1][0] if runs else "body"
        else:
            if mode == "signature" and runs and runs[-1][0] == "quote":
                mode = "body"
            seg = "signature" if mode == "signature" else "body"
        end = pos + len(line)
        if runs and runs[-1][0] == seg:
            runs[-1][2] = end
        else:
            runs.append([seg, pos, end])
        pos = end
    return [(s, a, b) for s, a, b in runs if text[a:b].strip()]
