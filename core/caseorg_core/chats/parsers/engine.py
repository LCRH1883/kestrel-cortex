"""Deterministic chat-export parser driven by a format profile (profiles.py).

The same bytes, profile and settings always give the same messages. Every message keeps the 1-based
line range and the half-open byte range it came from in the original file, so the original text can
always be shown and re-checked (``raw_sha256``). Lines the profile does not explain are counted and
reported, never dropped silently.
"""

from __future__ import annotations

import codecs
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime

from caseorg_core.extraction.markdown import decode

from . import dates, patterns, teams

PARSER_VERSION = "chat-parse-v5"


@dataclass
class Line:
    no: int  # 1-based
    text: str
    start: int  # byte offsets in the original, half-open, line ending excluded
    end: int


@dataclass
class ParsedMessage:
    seq: int
    raw_date: str
    raw_time: str
    sent_raw: str
    sender: str
    phone: str
    direction: str
    kind: str
    body: str
    edited: bool
    media_refs: list
    line_start: int
    line_end: int
    byte_start: int
    byte_end: int
    raw_sha256: str = ""
    local: datetime | None = None
    sent_at: datetime | None = None
    precision: str = "minute"
    tz_status: str = "ok"
    external_id: str = ""  # the app's own message id (Teams)
    reply_to: str = ""  # external id of the message this one replies to
    handle: str = ""  # the sender's account identity (Teams: email in lower case, else Entra ID)
    user_id: str = ""  # the sender's directory id exactly as the export gives it (Teams)


@dataclass
class Options:
    timezone: str = "UTC"
    date_order: str = ""  # "" = decide from the file
    self_name: str = ""
    media_names: frozenset[str] | None = None  # attachment files available beside the chat, if known
    limit: int | None = None  # stop after this many messages (preview)


@dataclass
class ParseResult:
    messages: list[ParsedMessage]
    meta: dict
    warnings: list[dict]
    encoding: str
    line_count: int
    unrecognised: int
    unrecognised_lines: list[int] = field(default_factory=list)
    date_decision: dates.DateDecision | None = None
    backwards: int = 0
    backwards_seqs: list[int] = field(default_factory=list)  # first messages whose time is before the one above
    nonblank: int = 0


# ------------------------------------------------------------------ lines and bytes


def split_lines(raw: bytes) -> tuple[list[Line], dict]:
    text, facts = decode(raw)
    encoding = facts.get("encoding", "utf-8")
    if encoding == "utf-16":
        return _split_unicode(text, raw), facts
    lines: list[Line] = []
    pos = len(codecs.BOM_UTF8) if raw.startswith(codecs.BOM_UTF8) else 0
    for no, chunk in enumerate(raw[pos:].splitlines(keepends=True), start=1):
        body = chunk.rstrip(b"\r\n")
        lines.append(Line(no, body.decode(encoding, errors="replace"), pos, pos + len(body)))
        pos += len(chunk)
    return lines, facts


def _split_unicode(text: str, raw: bytes) -> list[Line]:
    codec = "utf-16-be" if raw.startswith(codecs.BOM_UTF16_BE) else "utf-16-le"
    pos = 2
    lines = []
    # Only CR/LF separate export records. An embedded Unicode line separator belongs to the body.
    start = 0
    for match in re.finditer(r"\r\n?|\n|\Z", text):
        if start == len(text):
            break
        body = text[start:match.start()]
        end = min(len(raw), pos + len(body.encode(codec)))
        lines.append(Line(len(lines) + 1, body, pos, end))
        pos = end + 2 * len(match[0])
        start = match.end()
    return lines


# ------------------------------------------------------------------ parsing


def parse(raw: bytes, spec: dict, options: Options | None = None) -> ParseResult:
    options = options or Options()
    if spec.get("layout") == "teams_html":
        result = teams.parse(raw, spec, options, ParseResult, ParsedMessage, split_lines)
        for msg in result.messages:
            msg.raw_sha256 = hashlib.sha256(raw[msg.byte_start:msg.byte_end]).hexdigest()
        _check(result, options)
        return result
    lines, facts = split_lines(raw)
    if spec.get("layout") == "blocks":
        messages, meta, unrecognised = _parse_blocks(lines, spec, options)
    else:
        messages, meta, unrecognised = _parse_lines(lines, spec, options)
    for msg in messages:
        msg.raw_sha256 = hashlib.sha256(raw[msg.byte_start:msg.byte_end]).hexdigest()
    result = ParseResult(
        messages=messages, meta=meta, warnings=[], encoding=facts.get("encoding", ""),
        line_count=len(lines), unrecognised=len(unrecognised), unrecognised_lines=unrecognised,
        nonblank=_nonblank(lines, messages[-1].line_end if options.limit and messages else None),
    )
    _resolve_times(result, spec, options)
    _check(result, options)
    return result


def _nonblank(lines: list[Line], upto: int | None) -> int:
    """Non-blank lines read (up to line ``upto`` when a preview stopped early)."""
    return sum(1 for ln in lines if ln.text.strip() and (upto is None or ln.no <= upto))


def _strip(text: str, chars: str) -> str:
    return text.lstrip(chars) if chars else text


def _day(m) -> str:
    """A day-separator match as an ISO date ("2024-10-09"), read as year-month-day."""
    return f"{int(m.group('year')):04d}-{dates.month_number(m.group('month')):02d}-{int(m.group('day')):02d}"


def _preamble(text: str, preamble, meta: dict) -> bool:
    for pattern in preamble:
        pm = patterns.match(pattern, text)
        if pm:
            for k, v in pm.groupdict().items():
                if v is not None:
                    if k == "stated_count":
                        meta["stated_count"] = meta.get("stated_count", 0) + int(v)
                    else:
                        meta.setdefault(k, v)
            return True
    return False


def _parse_lines(lines: list[Line], spec: dict, options: Options):
    """One message per start line; other lines continue it. A ``day_line`` (KakaoTalk) sets the date for the
    messages under it, whose start lines then carry only the time. A start template may name ``{sender}`` and
    ``{body}`` itself instead of ``{rest}`` split at ``sender_sep``. Before the first message, ``preamble``
    patterns and (with ``title_line``) the first line are read as file facts. A ``divider`` line (the date heading in
    KakaoTalk's phone exports) ends the message above it and belongs to none. A ``notice`` line (someone left, in
    KakaoTalk's computer exports) is a system line of its own: it has the day, and no time is made up for it."""
    start_re = patterns.compile_template(spec["start"])
    day_re = patterns.compile_template(spec["day_line"]) if spec.get("day_line") else None
    preamble = [patterns.compile_raw(p["match"]) for p in spec.get("preamble", [])]
    dividers = [patterns.compile_raw(p) for p in spec.get("divider", [])]
    notices = [patterns.compile_raw(p) for p in spec.get("notice", [])]
    named_sender = "sender" in start_re.groupindex
    sep = spec.get("sender_sep", ": ")
    strip = spec.get("strip_leading", "")
    system_res = [patterns.compile_raw(p) for p in spec.get("system", [])]
    messages: list[ParsedMessage] = []
    unrecognised: list[int] = []
    meta: dict = {}
    current: dict | None = None
    day: str | None = None

    def close():
        if current is not None:
            messages.append(_finish(current, spec, options, len(messages) + 1))

    def is_heading(i: int) -> bool:
        # A quoted day in the middle of a phone message must not cut off its continuation.
        if current is None or spec.get("platform") != "kakao":
            return True
        j = i + 1
        while j < len(lines) and not lines[j].text.strip():
            j += 1
        return j < len(lines) and bool(patterns.match(start_re, _strip(lines[j].text, strip)))

    for i, line in enumerate(lines):
        cleaned = _strip(line.text, strip)
        dm = patterns.match(day_re, cleaned) if day_re is not None and cleaned else None
        if dm:
            close()
            current = None
            try:
                day = _day(dm)
            except dates.BadTimestamp:
                day = None
                unrecognised.append(line.no)
            continue
        if cleaned and any(patterns.match(d, cleaned) for d in dividers) and is_heading(i):
            close()
            current = None
            continue
        if cleaned and any(patterns.match(n, cleaned) for n in notices):
            close()
            current = None
            if options.limit and len(messages) >= options.limit:
                break
            messages.append(_finish({
                "raw_date": day or "", "raw_time": "", "sent_raw": "", "sender": "", "system": True,
                "body_lines": [cleaned], "first": line, "last": line,
            }, spec, options, len(messages) + 1))
            continue
        m = patterns.match(start_re, cleaned) if cleaned else None
        if m:
            close()
            if options.limit and len(messages) >= options.limit:
                current = None
                break
            if named_sender:
                sender, body = m.group("sender").strip(), m.group("body") or ""
            else:
                rest = m.group("rest")
                sender, body = "", rest
            if not named_sender and sep in rest:
                candidate, after = rest.split(sep, 1)
                # A system line can contain ": " (e.g. a group subject); it is one when the text before
                # the separator already reads as a system event. Real messages are never tested whole,
                # so "Alex: I left early" stays a message.
                if 0 < len(candidate) <= 80 and not any(patterns.match(r, candidate) for r in system_res):
                    sender, body = candidate, after
                    # iPhone exports give WhatsApp's own notices a sender (the chat's name) and mark them with U+200E.
                    if after.startswith("\u200e") and any(patterns.match(r, after.lstrip("\u200e")) for r in system_res):
                        sender = ""
            has_date = "date" in start_re.groupindex  # else the day line gives the date
            ts_start = min(m.start("date"), m.start("time")) if has_date else m.start("time")
            ts_end = max(m.end("date"), m.end("time")) if has_date else m.end("time")
            current = {
                "raw_date": m.group("date") if has_date else (day or ""), "raw_time": m.group("time"),
                "sent_raw": cleaned[ts_start:ts_end],  # as written; the date was on the day line above
                "sender": sender, "phone": "", "direction": "", "system": not sender,
                "body_lines": [body], "first": line, "last": line,
            }
        elif current is not None:
            if (day_re is not None or dividers) and not line.text.strip():
                # Blank lines before a day or date line belong to no message; kept only if more text follows.
                current.setdefault("blank_tail", []).append(line)
                continue
            for blank in current.pop("blank_tail", []):
                current["body_lines"].append(blank.text)
            current["body_lines"].append(line.text)
            current["last"] = line
        elif not messages and spec.get("title_line") and line.no == 1 and cleaned.strip():
            meta["title"] = cleaned.strip()
        elif not messages and _preamble(cleaned, preamble, meta):
            pass
        elif line.text.strip():
            unrecognised.append(line.no)
    close()
    return messages, meta, unrecognised


def _parse_blocks(lines: list[Line], spec: dict, options: Options):
    header_re = patterns.compile_template(spec["header"], tuple(spec["directions"]))
    sep_re = patterns.compile_raw(spec["separator"])
    section_re = patterns.compile_raw(spec["section_rule"]) if spec.get("section_rule") else None
    preamble = [(patterns.compile_raw(p["match"]), p) for p in spec.get("preamble", [])]
    directions = spec["directions"]
    strip_first = spec.get("first_line_strip", "")
    messages: list[ParsedMessage] = []
    unrecognised: list[int] = []
    meta: dict = {}
    current: dict | None = None
    n = len(lines)

    def is_header(i: int) -> bool:
        return bool(patterns.match(header_re, lines[i].text))

    def ends_here(i: int) -> bool:
        j = i + 1
        while j < n and not lines[j].text.strip():
            j += 1
        return j >= n or is_header(j) or bool(section_re and patterns.match(section_re, lines[j].text))

    def close():
        if current is None:
            return
        body = current["body_lines"]
        while body and not body[-1][1].strip():
            body.pop()
        if body:
            current["last"] = body[-1][0]
        texts = [t for _, t in body]
        if texts and strip_first and texts[0].startswith(strip_first):
            texts[0] = texts[0][len(strip_first):]
        current["body_lines"] = texts or [""]
        messages.append(_finish(current, spec, options, len(messages) + 1))

    i = 0
    while i < n:
        line = lines[i]
        m = patterns.match(header_re, line.text)
        if m:
            close()
            current = None
            if options.limit and len(messages) >= options.limit:
                break
            direction = directions.get(m.group("direction"), "")
            other, phone = m.group("sender").strip(), (m.groupdict().get("phone") or "").strip()
            owner = options.self_name or "Me"
            ts_start = min(m.start("date"), m.start("time"))
            ts_end = max(m.end("date"), m.end("time"))
            current = {
                "raw_date": m.group("date"), "raw_time": m.group("time"), "sent_raw": line.text[ts_start:ts_end],
                "sender": owner if direction == "sent" else other,
                "phone": "" if direction == "sent" else phone,
                "direction": direction, "counterpart": other, "counterpart_phone": phone, "system": False,
                "body_lines": [], "first": line, "last": line, "await_blank": bool(spec.get("body_after_blank")),
            }
            meta.setdefault("counterparts", {})[other] = phone
        elif current is not None:
            if patterns.match(sep_re, line.text) and ends_here(i):
                close()
                current = None
            elif current["await_blank"] and not current["body_lines"] and not line.text.strip():
                current["await_blank"] = False
            else:
                current["body_lines"].append((line, line.text))
        else:
            text = line.text
            hit = False
            for pattern, _ in preamble:
                pm = patterns.match(pattern, text)
                if pm:
                    hit = True
                    for k, v in pm.groupdict().items():
                        if v is not None:
                            if k == "stated_count":
                                meta["stated_count"] = meta.get("stated_count", 0) + int(v)
                            else:
                                meta.setdefault(k, v)
                    break
            if not hit and text.strip() and not (section_re and patterns.match(section_re, text)) \
                    and not patterns.match(sep_re, text):
                unrecognised.append(line.no)
        i += 1
    close()
    return messages, meta, unrecognised


def _finish(cur: dict, spec: dict, options: Options, seq: int) -> ParsedMessage:
    body = "\n".join(cur["body_lines"])
    edited = False
    marker = spec.get("edited_marker")
    if marker and body.rstrip().endswith(marker):
        edited = True
        body = body.rstrip()[: -len(marker)].rstrip().removesuffix("\u200e").rstrip()  # iPhones mark it with U+200E
    kind = "system" if cur.get("system") else "text"
    media_refs: list = []
    first_line = body.split("\n", 1)[0]
    if kind != "system":
        for mk in spec.get("markers", []):
            mm = patterns.match(patterns.compile_raw(mk["match"]), first_line)
            if mm:
                kind = mk["kind"]
                name = mm.groupdict().get("name")
                if name:
                    present = None if options.media_names is None else name in options.media_names
                    media_refs.append({"name": name, "present": present})
                break
    direction = cur.get("direction", "")
    if not direction and kind != "system" and options.self_name:
        direction = "sent" if cur["sender"] == options.self_name else "received"
    first, last = cur["first"], cur["last"]
    return ParsedMessage(
        seq=seq, raw_date=cur["raw_date"], raw_time=cur["raw_time"], sent_raw=cur["sent_raw"],
        sender=cur["sender"], phone=cur.get("phone", ""), direction=direction, kind=kind, body=body,
        edited=edited, media_refs=media_refs, line_start=first.no, line_end=last.no,
        byte_start=first.start, byte_end=last.end,
    )


# ------------------------------------------------------------------ time and checks


def _resolve_times(result: ParseResult, spec: dict, options: Options) -> None:
    samples = [(m.raw_date, m.raw_time) for m in result.messages if m.raw_time]
    # Dates from day-separator lines are already year-month-day.
    forced = "ymd" if spec.get("day_line") else options.date_order
    decision = dates.decide_order(samples, hint=spec.get("date_hint", "dmy"), forced=forced)
    result.date_decision = decision
    tz = dates.zone(options.timezone)
    prev = None
    bad = untimed = ambiguous = nonexistent = backwards = 0
    for m in result.messages:
        if not m.raw_time:  # a notice the export gives no time
            m.tz_status = "unparsed"
            untimed += 1
            continue
        try:
            lt = dates.local_time(m.raw_date, m.raw_time, decision.order)
            m.sent_at, m.tz_status = dates.to_utc(lt.value, tz)
        except (dates.BadTimestamp, OverflowError):
            m.tz_status = "unparsed"
            bad += 1
            continue
        m.local, m.precision = lt.value, lt.precision
        ambiguous += m.tz_status == "ambiguous"
        nonexistent += m.tz_status == "nonexistent"
        if prev is not None and lt.value < prev:
            backwards += 1
            if len(result.backwards_seqs) < 20:
                result.backwards_seqs.append(m.seq)
        prev = lt.value
    result.backwards = backwards
    w = result.warnings
    if decision.ambiguous:
        w.append({"code": "date_order_ambiguous", "message": f"Day and month can't be told apart; read as "
                  f"{decision.order.upper()}. Check and confirm the date order.", "order": decision.order})
    if bad:
        w.append({"code": "unparsed_time", "count": bad, "message": f"{bad} timestamp(s) could not be read"})
    if untimed:
        w.append({"code": "notice_without_time", "count": untimed,
                  "message": f"{untimed} notice(s), such as someone leaving, have no time in this export"})
    if backwards:
        w.append({"code": "time_backwards", "count": backwards,
                  "message": f"Time goes backwards {backwards} time(s); the date order or timezone may be wrong"})
    if ambiguous or nonexistent:
        w.append({"code": "dst", "count": ambiguous + nonexistent,
                  "message": f"{ambiguous + nonexistent} message(s) fall in a daylight-saving change"})


def _check(result: ParseResult, options: Options) -> None:
    w = result.warnings
    if not result.messages:
        w.append({"code": "no_messages", "message": "No messages were found with this format"})
    if result.unrecognised:
        w.append({"code": "unrecognised_lines", "count": result.unrecognised, "lines": result.unrecognised_lines[:20],
                  "message": f"{result.unrecognised} line(s) outside any message were not recognised"})
    stated = result.meta.get("stated_count")
    if stated is not None and not options.limit and stated != len(result.messages):
        w.append({"code": "count_mismatch", "stated": stated, "found": len(result.messages),
                  "message": f"The file says {stated} messages; {len(result.messages)} were found"})


SNIFF_BYTES = 256 * 1024


def sample_head(raw: bytes, limit: int = SNIFF_BYTES) -> bytes:
    """The start of a file, cut at a line end so no multi-byte character is split (a split one
    would make the decoder fall back to a legacy code page)."""
    if len(raw) <= limit:
        return raw
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw[: limit - limit % 2]
    nl = raw.rfind(b"\n", 0, limit)
    return raw[: nl + 1] if nl > 0 else raw[:limit]


def structure_score(raw: bytes, spec: dict, sample_lines: int = 400) -> float:
    """Share of non-blank lines in a sample that the profile explains structurally."""
    if spec.get("layout") == "teams_html":
        return 1.0 if teams.looks_like_transcript(raw) else 0.0
    lines, _ = split_lines(sample_head(raw))
    lines = lines[:sample_lines]
    nonblank = [ln for ln in lines if ln.text.strip()]
    if not nonblank:
        return 0.0
    strip = spec.get("strip_leading", "")
    if spec.get("layout") == "blocks":
        header = patterns.compile_template(spec["header"], tuple(spec["directions"]))
        others = [patterns.compile_raw(spec["separator"])]
        if spec.get("section_rule"):
            others.append(patterns.compile_raw(spec["section_rule"]))
        others += [patterns.compile_raw(p["match"]) for p in spec.get("preamble", [])]
        hits = sum(1 for ln in nonblank if patterns.match(header, ln.text)
                   or any(patterns.match(o, ln.text) for o in others))
        headers = sum(1 for ln in nonblank if patterns.match(header, ln.text))
        return hits / len(nonblank) if headers else 0.0
    start = patterns.compile_template(spec["start"])
    others = [patterns.compile_template(spec["day_line"])] if spec.get("day_line") else []
    others += [patterns.compile_raw(p["match"]) for p in spec.get("preamble", [])]
    others += [patterns.compile_raw(p) for p in (*spec.get("divider", []), *spec.get("notice", []))]
    starts = sum(1 for ln in nonblank if patterns.match(start, _strip(ln.text, strip)))
    hits = sum(1 for ln in nonblank if patterns.match(start, _strip(ln.text, strip))
               or any(patterns.match(o, _strip(ln.text, strip)) for o in others))
    return hits / len(nonblank) if starts else 0.0
