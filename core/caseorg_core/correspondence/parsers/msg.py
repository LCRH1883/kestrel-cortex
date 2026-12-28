"""Outlook .msg adapter (extract-msg, GPL-3.0; approved for this private, undistributed deployment).

Maps a MAPI message onto the same Parsed structure as eml.parse, so storage,
families, threading, text and rendering are shared. The native .msg is
the original; nothing here produces an EML "original".

Synthetic part tree (MSG has no MIME paths):
    0        container (application/vnd.ms-outlook)
    1        bodies (multipart/alternative)
    1.1      plain body       (PR_BODY, or de-encapsulated from RTF by extract-msg)
    1.2      HTML body        (PR_HTML, or de-encapsulated from RTF)
    1.3      RTF body         (kept as a part when present; never rendered)
    2..n     attachments in storage order; an attached .msg is re-exported
             as a standalone .msg (a reconstructed derivative, labelled so)

Transport headers, when Outlook kept them, supply the raw header block, the
Date with its original offset and References. Otherwise header values come
from MAPI properties and the absence is recorded as a defect.
"""

import re
from datetime import timezone
from email import policy
from email.parser import HeaderParser
from pathlib import Path

from caseorg_core.extraction.html_encoding import declared

from .mail_encoding import readable
from .eml import (
    MAX_PARTS,
    Parsed,
    ParseFailed,
    Part,
    Section,
    _body_parts,
    _decode_words,
    _header_participants,
    _parse_date,
    body_text_of,
    header_summary,
    ids_in,
    normalize_id,
    segment_text,
)

try:  # Imported lazily so the rest of the app works where extract-msg is absent.
    import extract_msg
    from extract_msg.enums import AttachmentType

    VERSION = getattr(extract_msg, "__version__", "?")
except ImportError:  # pragma: no cover
    extract_msg = None
    VERSION = "missing"

PARSER_VERSION = f"msg-v3/extract-msg {VERSION}"
MEDIA = "application/vnd.ms-outlook"
ROLE_BY_RECIPIENT = {1: "to", 2: "cc", 3: "bcc"}


def parse(path: Path) -> Parsed:
    if extract_msg is None:
        raise ParseFailed("unsupported", "Outlook .msg support (extract-msg) is not installed; the original is stored.")
    try:
        msg = extract_msg.openMsg(str(path))
    except Exception as exc:  # noqa: BLE001 - damaged or not really a message
        raise ParseFailed("failed", f"The .msg file could not be opened ({type(exc).__name__})") from exc
    try:
        return _parse(msg)
    except ParseFailed:
        raise
    except RecursionError as exc:
        raise ParseFailed("blocked", "The .msg structure is nested too deeply to parse safely") from exc
    except Exception as exc:  # noqa: BLE001
        raise ParseFailed("failed", f"The .msg file could not be parsed ({type(exc).__name__})") from exc
    finally:
        try:
            msg.close()
        except Exception:  # noqa: BLE001
            pass


def _safe(getter, default=None):
    try:
        value = getter()
    except Exception:  # noqa: BLE001 - one unreadable property never stops the rest
        return default
    return default if value is None else value


def _parse(msg) -> Parsed:
    defects: list[dict] = []
    header_text = _safe(lambda: msg.headerText, "") or ""
    if readable(header_text) != header_text:
        header_text = readable(header_text)
        defects.append({"path": "", "defect": "HeaderEncoding", "detail": "Check the original transport headers"})
    headers: list[list[str]] = []
    if header_text.strip():
        parsed_headers = HeaderParser(policy=policy.default).parsestr(header_text)
        headers = [[name, str(value)] for name, value in parsed_headers.raw_items()]
    else:
        defects.append({"path": "", "defect": "NoTransportHeaders",
                        "detail": "Outlook kept no transport headers; values come from MAPI properties"})

    out = Parsed(header_block=header_text.strip("\r\n"), headers=headers, parts=[], defects=defects)
    out.parser_version = PARSER_VERSION  # type: ignore[attr-defined]
    raw = {}
    for name, value in headers:
        raw.setdefault(name.lower(), []).append(re.sub(r"\r?\n[ \t]+", " ", value).strip())

    message_id = _safe(lambda: msg.messageId, "") or (raw.get("message-id") or [""])[0]
    if message_id:
        out.message_id_raw = message_id.strip()[:1000]
        out.message_id = normalize_id(message_id)
    in_reply_to = _safe(lambda: msg.inReplyTo, "") or (raw.get("in-reply-to") or [""])[0]
    irt = ids_in(in_reply_to)
    out.in_reply_to = irt[0] if irt else ""
    out.references = ids_in(" ".join(raw.get("references", [])))[:200]
    out.subject = readable(_safe(lambda: msg.subject, "") or _decode_words(raw.get("subject", [""])[0]))[:500]

    if raw.get("date"):
        out.date_raw = raw["date"][0][:300]
        _parse_date(out)
    else:
        when = _safe(lambda: msg.date)
        if when is not None and hasattr(when, "isoformat"):
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            out.date = when.astimezone(timezone.utc)
            out.date_raw = f"(MAPI submit time) {out.date.isoformat()}"
            out.date_reported = out.date.strftime("%Y-%m-%dT%H:%M:%SZ")  # UTC, not a sender offset
            out.tz_offset_minutes = None  # the sender's own offset is not recorded in MAPI times
            out.date_precision = "second"
    received = _safe(lambda: msg.receivedTime)
    if received is not None and hasattr(received, "isoformat"):
        out.received_at = received if received.tzinfo else received.replace(tzinfo=timezone.utc)

    _participants(msg, raw, out)
    _bodies(msg, out)
    _attachments(msg, out)
    out.sections = [Section("header", header_summary(out))]
    for part in _body_parts(out.parts, out.parts[1]):
        text = body_text_of(part, out.defects)
        for segment, start, end in segment_text(text):
            out.sections.append(Section(segment, text[start:end], part.path, start, end))
    _classify(msg, out)
    return out


def _participants(msg, raw: dict, out: Parsed) -> None:
    counters: dict[str, int] = {}
    for recipient in _safe(lambda: msg.recipients, []) or []:
        rtype = _safe(lambda: int(recipient.type), 1)
        role = ROLE_BY_RECIPIENT.get(rtype, "to")
        name = _safe(lambda: recipient.name, "") or ""
        address = _safe(lambda: recipient.email, "") or ""
        if not (name or address):
            continue
        out.participants.append((role, counters.get(role, 0), readable(name)[:300], readable(address)[:320]))
        counters[role] = counters.get(role, 0) + 1
    if not raw.get("from") and (sender := _safe(lambda: msg.sender, "")):
        raw["from"] = [readable(sender)]
    _header_participants(raw, out)


def _bodies(msg, out: Parsed) -> None:
    out.parts.append(Part(path="0", parent_path=None, order=1, depth=0, content_type=MEDIA, disposition="",
                          filename_raw="", content_id="", charset="", transfer_encoding="", role="other",
                          note="Outlook message: MAPI properties mapped to MIME-like parts"))
    out.parts.append(Part(path="1", parent_path="0", order=2, depth=1, content_type="multipart/alternative",
                          disposition="", filename_raw="", content_id="", charset="", transfer_encoding="",
                          role="other"))
    stored = int(_safe(lambda: msg.detectedBodies, 0) or 0)  # 1 plain, 2 RTF, 4 HTML actually stored
    plain = _safe(lambda: msg.body, "") or ""
    html = _safe(lambda: msg.htmlBody, b"") or b""
    rtf = _safe(lambda: msg.rtfBody, b"") or b""
    if html and not stored & 4 and b"\\fromhtml" not in rtf[:4096]:
        html = b""  # extract-msg wraps plain text in HTML when no HTML exists; that is not a stored body
    order = 3
    if plain:
        part = _body("1.1", order, "text/plain", "body_text", plain.encode("utf-8"), "utf-8")
        if not stored & 1:
            part.note = "Plain text de-encapsulated from the RTF body by extract-msg"
        out.parts.append(part)
        order += 1
    if html:
        payload = html if isinstance(html, bytes) else readable(html).encode("utf-8")
        hint = declared(payload) if isinstance(html, bytes) else None
        part = _body("1.2", order, "text/html", "body_html", payload, hint[0][:60] if hint else "utf-8")
        if not stored & 4:
            part.note = "HTML de-encapsulated from the RTF body by extract-msg"
        out.parts.append(part)
        order += 1
    if rtf:
        part = _body("1.3", order, "application/rtf", "other", rtf, "")
        part.note = "RTF body kept as stored (decompressed); not rendered"
        out.parts.append(part)
        if not plain and not html:
            out.defects.append({"path": "1.3", "defect": "RtfBodyNotRendered",
                                "detail": "Only an RTF body is present and it could not be converted to text"})
    if not (plain or html or rtf):
        out.defects.append({"path": "1", "defect": "NoBody", "detail": "The message has no body"})


def _body(path, order, ctype, role, payload: bytes, charset: str) -> Part:
    return Part(path=path, parent_path="1", order=order, depth=2, content_type=ctype, disposition="",
                filename_raw="", content_id="", charset=charset, transfer_encoding="", role=role, payload=payload)


def _attachments(msg, out: Parsed) -> None:
    attachments = _safe(lambda: msg.attachments, []) or []
    for index, att in enumerate(attachments[:MAX_PARTS], start=2):
        path = str(index)
        att_type = _safe(lambda: att.type)
        filename = (_safe(lambda: att.longFilename, "") or _safe(lambda: att.shortFilename, "")
                    or _safe(lambda: att.displayName, "") or "")
        cid = _safe(lambda: att.contentId, "") or _safe(lambda: att.cid, "") or ""
        mimetype = _safe(lambda: att.mimetype, "") or "application/octet-stream"
        hidden = bool(_safe(lambda: att.hidden, False))
        part = Part(path=path, parent_path="0", order=len(out.parts) + 1, depth=1, content_type=mimetype,
                    disposition="inline" if hidden or cid else "attachment", filename_raw=readable(filename)[:500],
                    content_id=f"<{readable(cid).strip('<>')[:498]}>" if cid else "", charset="", transfer_encoding="",
                    role="inline" if (hidden and cid) else "attachment")
        if att_type == AttachmentType.MSG:
            part.role = "embedded_message"
            part.content_type = MEDIA
            part.exact = False
            part.note = "Attached Outlook message re-exported as a standalone .msg (reconstructed)"
            inner = _safe(lambda: att.data)
            exported = _safe(lambda: inner.exportBytes()) if inner is not None else None
            if exported:
                part.payload = bytes(exported)
                if not filename.lower().endswith(".msg"):
                    part.filename_raw = f"{(filename or _safe(lambda: inner.subject, '') or 'attached message')[:200]}.msg"
            else:
                part.note = "Attached Outlook message could not be exported"
                out.defects.append({"path": path, "defect": "EmbeddedMessageUnreadable", "detail": part.note})
        elif att_type == AttachmentType.DATA:
            data = _safe(lambda: att.data)
            if isinstance(data, (bytes, bytearray)):
                part.payload = bytes(data)
            else:
                part.note = "Attachment data could not be read"
                out.defects.append({"path": path, "defect": "AttachmentUnreadable", "detail": part.note})
        else:
            kind = getattr(att_type, "name", str(att_type))
            part.note = f"Attachment type {kind} is recorded but not extracted"
            out.defects.append({"path": path, "defect": "AttachmentNotExtracted", "detail": part.note})
        out.parts.append(part)
    if len(attachments) > MAX_PARTS:
        out.defects.append({"path": "", "defect": "Limit",
                            "detail": f"More than {MAX_PARTS} attachments; the rest were not extracted"})


def _classify(msg, out: Parsed) -> None:
    message_class = (_safe(lambda: msg.classType, "") or "").lower()
    if "smime" in message_class and "multipartsigned" not in message_class:
        out.status = "blocked"
        out.status_message = (
            "Encrypted (S/MIME) Outlook message. The original is stored unchanged but cannot be read without the key."
        )
        return
    if out.defects:
        serious = [d for d in out.defects if d["defect"] != "NoTransportHeaders"]
        out.status = "partial" if serious else "parsed"
        names = sorted({d["defect"] for d in out.defects})
        out.status_message = f"{len(out.defects)} note(s): {', '.join(names)[:200]}"
