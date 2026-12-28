"""Microsoft Teams chat transcripts from a Purview eDiscovery (Premium) export ("Organize conversations into
HTML transcripts"). One HTML file holds one or more messages:

    <div class="message message--chat message--author|message--responder" id="<filetime>_<ms>_<ms>_<guid>">
      <span class="message__author">Name &lt;email&gt;</span>
      <span class="message__date">10/13/2024</span> <span class="message__time">10:05 AM</span>
      <div class="message__content"><p class="message__content-paragraph">…</p></div>
      <script type="application/json">{"CreatedDateTime": "…Z", "SkypeItemId": …, "ParentMessageId": …}</script>
    </div>

Rules (plan §5.3): the JSON is authoritative for data (exact UTC time, message id, reply parent) and the
visible HTML for wording. The sender's identity (``handle``) is the email in ``message__author``, lower-cased,
and failing that the Entra ID (user id) from the JSON, so one account is the same person in every file whatever
display name it has. ASSUMPTION, to be checked against real exports: the user id is read from
``From.user.id`` (the Graph chatMessage shape, keys in any case) or a flat ``SenderObjectId`` /
``SenderAadObjectId``; no real export was available when this was written. A display name that two different
accounts use in one file gets no identity (warning ``teams_name_shared``), so nothing is matched wrongly. The visible date and time are UTC with no label; they are kept as written
(``sent_raw``) and checked against the JSON time. "message--author" is the mailbox owner (sent).
Parsing never touches the network: no DTD, no entities, no external resources. Each message's byte range runs
from its ``<div`` through its closing tag, so it can be shown and
re-checked in the original.
"""

from __future__ import annotations

import bisect
import json
import re
from datetime import UTC, datetime

from lxml import etree
from lxml import html as lxml_html

from . import dates
from .teams_spans import message_spans

MESSAGE_XPATH = "//div[contains(concat(' ', normalize-space(@class), ' '), ' message ')]"
AUTHOR_RE = re.compile(r"^(?P<name>.*?)\s*<(?P<email>[^<>\s]+@[^<>\s]+)>\s*$")


def looks_like_transcript(data: bytes) -> bool:
    head = data[:512 * 1024]
    return b"message__author" in head and bool(re.search(
        rb"""(?i:<div\b[^<>]*?\sclass\s*=\s*)["'](?:[^"'<>]*\s)?message(?=\s|["'])""", head,
    ))


def _classes(el) -> set[str]:
    return set((el.get("class") or "").split())


def _owned(el, node) -> bool:
    """A quoted message in the body cannot supply the outer sender, time or metadata."""
    for ancestor in node.iterancestors("div"):
        if ancestor == el:
            return True
        if "message" in _classes(ancestor):
            return False
    return False


def _first(el, cls: str):
    found = el.xpath(f".//*[contains(concat(' ', normalize-space(@class), ' '), ' {cls} ')]")
    return next((node for node in found if _owned(el, node)), None)


def _text(el) -> str:
    return " ".join((el.text_content() if el is not None else "").split())


LINE = "\u2028"  # stands for a line break that the page shows, unlike a line break in the file
BLOCKS = ".//p|.//div|.//li|.//tr|.//blockquote|.//pre|.//h1|.//h2|.//h3"


def _body(el) -> str:
    """Paragraphs and <br> as lines; images as [image: name]; emoji as themselves; scripts and styles dropped."""
    if el is None:
        return ""
    for bad in el.xpath(".//script|.//style"):
        bad.drop_tree()
    for img in el.xpath(".//img"):
        name = img.get("alt") or (img.get("src") or "").rsplit("/", 1)[-1] or "image"
        img.tail = f"[image: {name[:120]}]" + (img.tail or "")
    for emoji in el.xpath(".//emoji"):
        emoji.text = emoji.text or emoji.get("alt")
    paras = bool(el.xpath(".//p"))
    for br in el.xpath(".//br"):
        br.tail = LINE + (br.tail or "")
    for block in el.xpath(BLOCKS):
        block.text = LINE + (block.text or "")
        block.tail = LINE + (block.tail or "")
    text = el.text_content()
    lines = (" ".join(line.split()) for line in (text.split(LINE) if paras else text.splitlines()))
    return "\n".join(line for line in lines if line)


def _meta(el) -> dict:
    for script in el.xpath(".//script[@type='application/json']"):
        if not _owned(el, script):
            continue
        try:
            data = json.loads(script.text or "")
        except (ValueError, RecursionError):
            continue
        if isinstance(data, dict):
            return data
    return {}


def _ci(data, key: str):
    """``data[key]`` whatever the key's case; None when ``data`` is not an object or has no such key."""
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(k, str) and k.lower() == key:
                return v
    return None


def _user_id(meta: dict) -> str:
    found = _ci(_ci(_ci(meta, "from"), "user"), "id") or _ci(meta, "senderobjectid") or _ci(meta, "senderaadobjectid")
    return found.strip()[:200] if isinstance(found, str) else ""


def _identifier(value) -> str:
    return str(value).strip() if type(value) in (str, int) else ""


def _utc(value) -> datetime | None:
    if not isinstance(value, str) or not re.search(r"[Tt ]\d{2}:\d{2}", value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def parse(raw: bytes, spec: dict, options, result_cls, message_cls, split_lines):
    """Messages of one transcript file. ``result_cls`` etc. come from engine (avoids a circular import)."""
    lines, facts = split_lines(raw)
    line_starts = [ln.start for ln in lines]
    parser = lxml_html.HTMLParser(no_network=True, remove_comments=True, remove_pis=True, encoding="utf-8",
                                  huge_tree=False)
    try:
        root = lxml_html.document_fromstring(raw, parser=parser) if raw.strip() else None
    except (etree.ParserError, ValueError):
        root = None
    blocks = root.xpath(MESSAGE_XPATH) if root is not None else []
    spans = message_spans(raw) if blocks else []
    # Only cite the exact original bytes. With malformed HTML the two readers may disagree.
    aligned = len(spans) == len(blocks)
    divs, unsent = [], []
    unresolved = 0
    for i, block in enumerate(blocks):
        if any("message__content" in _classes(a) for a in block.iterancestors()):
            continue  # a quoted message, already in the body
        if _first(block, "message__author") is None:
            unsent.append(block)
        elif not aligned or spans[i][1] < 0:
            unresolved += 1
            unsent.append(block)
        else:
            divs.append((block, spans[i]))

    messages, warnings = [], []
    if unresolved:
        warnings.append({"code": "teams_source_unresolved", "count": unresolved,
                         "message": f"{unresolved} message(s) could not be located exactly in the transcript"})
    mismatched = untimed = 0
    for d, (b0, b1) in divs:
        if options.limit and len(messages) >= options.limit:
            break
        meta = _meta(d)
        author = _text(_first(d, "message__author"))
        am = AUTHOR_RE.match(author)
        display = _ci(meta, "senderdisplayname")
        sender = ((am.group("name") if am else author) or (display if isinstance(display, str) else ""))[:200]
        raw_date, raw_time = _text(_first(d, "message__date")), _text(_first(d, "message__time"))
        sent_at = _utc(_ci(meta, "createddatetime"))
        precision = "second"
        if sent_at is None:
            try:
                visible = dates.local_time(raw_date, raw_time, "mdy")
                sent_at = visible.value.replace(tzinfo=UTC)
                precision = visible.precision
            except dates.BadTimestamp:
                untimed += 1
        else:
            try:
                shown = dates.local_time(raw_date, raw_time, "mdy")
                seconds = sent_at.second if shown.precision == "second" else 0
                if shown.value != sent_at.replace(tzinfo=None, second=seconds, microsecond=0):
                    mismatched += 1
            except dates.BadTimestamp:
                mismatched += 1
        classes = _classes(d)
        direction = "sent" if "message--author" in classes else "received" if "message--responder" in classes else ""
        own = (_identifier(_ci(meta, "skypeitemid")) or _identifier(_ci(meta, "servermessageid"))
               or d.get("id") or "")
        parent = _identifier(_ci(meta, "parentmessageid"))
        ls = bisect.bisect_right(line_starts, b0) or 1
        le = bisect.bisect_right(line_starts, max(b0, b1 - 1)) or ls
        msg = message_cls(
            seq=len(messages) + 1, raw_date=raw_date, raw_time=raw_time,
            sent_raw=f"{raw_date} {raw_time}".strip()[:120], sender=sender, phone="", direction=direction,
            kind="text", body=_body(_first(d, "message__content")), edited=False, media_refs=[],
            line_start=ls, line_end=le, byte_start=b0, byte_end=b1,
        )
        msg.sent_at = sent_at
        # Shown "local" time is UTC (Purview), to the second; sent_at keeps the milliseconds.
        msg.local = sent_at.replace(tzinfo=None, microsecond=0) if sent_at else None
        msg.precision = precision
        msg.tz_status = "ok" if sent_at else "unparsed"
        msg.external_id = own[:200]
        msg.reply_to = parent[:200] if parent and parent != own else ""
        msg.user_id = _user_id(meta)
        msg.handle = ((am.group("email") if am else "") or msg.user_id).lower()[:320]
        messages.append(msg)

    # One display name, two accounts: the name cannot say which, so neither is matched by identity.
    seen: dict[str, set[str]] = {}
    for m in messages:
        if m.handle:
            seen.setdefault(m.sender, set()).add(m.handle)
    shared = {name for name, handles in seen.items() if len(handles) > 1}
    for m in messages:
        if m.sender in shared:
            m.handle = ""
    if shared:
        warnings.append({"code": "teams_name_shared", "count": len(shared),
                         "message": f"{len(shared)} display name(s) are used by more than one account; "
                                    "those senders are not matched across chats by account"})

    backwards, prev, seqs = 0, None, []
    for m in messages:
        if m.sent_at and prev and m.sent_at < prev:
            backwards += 1
            if len(seqs) < 20:
                seqs.append(m.seq)
        prev = m.sent_at or prev
    if mismatched:
        warnings.append({"code": "teams_time_mismatch", "count": mismatched,
                         "message": f"{mismatched} message(s) show a time different from Teams' own record "
                                    "(often an edit); the recorded time is used"})
    if untimed:
        warnings.append({"code": "unparsed_time", "count": untimed, "message": f"{untimed} timestamp(s) could not be read"})
    if backwards:
        warnings.append({"code": "time_backwards", "count": backwards,
                         "message": f"Time goes backwards {backwards} time(s)"})
    title = _text(root.find(".//title")) if root is not None and root.find(".//title") is not None else ""
    result = result_cls(messages=messages, meta={"title": title} if title else {}, warnings=warnings,
                        encoding=facts.get("encoding", "utf-8"), line_count=len(lines), unrecognised=len(unsent),
                        unrecognised_lines=[d.sourceline or 0 for d in unsent],
                        nonblank=sum(1 for ln in lines if ln.text.strip()), backwards=backwards,
                        backwards_seqs=seqs)
    return result
