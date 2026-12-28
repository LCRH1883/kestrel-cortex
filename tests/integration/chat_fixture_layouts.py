"""How each app lays out a chat export as text. Used by chat_fixtures.py; see there for what these files are."""

from __future__ import annotations

import html
import json
from datetime import date, datetime

LRM, NNBSP = "\u200e", "\u202f"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
KOREAN_DAYS = "월화수목금토일"


def _twelve(at: datetime, am: str, pm: str, seconds: bool = False) -> tuple[str, str]:
    clock = f"{at.hour % 12 or 12}:{at.minute:02d}" + (f":{at.second:02d}" if seconds else "")
    return clock, pm if at.hour >= 12 else am


def _english(at, am="AM", pm="PM", space=NNBSP, seconds=False) -> str:
    return space.join(_twelve(at, am, pm, seconds))


def _korean(at, seconds=False) -> str:
    return " ".join(reversed(_twelve(at, "오전", "오후", seconds)))


HEADS = {
    "ca": lambda t: f"{t:%Y-%m-%d}, {_english(t, 'a.m.', 'p.m.')} - ",
    "uk": lambda t: f"{t:%d/%m/%Y}, {t:%H:%M} - ",
    "us": lambda t: f"{t.month}/{t.day}/{t:%y}, {_english(t)} - ",
    "ko": lambda t: f"{t.year}. {t.month}. {t.day}. {_korean(t)} - ",
    "ios-us": lambda t: f"[{t.month}/{t.day}/{t:%y}, {_english(t, seconds=True)}] ",
    "ios-de": lambda t: f"[{t:%d.%m.%y}, {t:%H:%M:%S}] ",
    "ios-ko": lambda t: f"[{t.year}. {t.month}. {t.day}. {_korean(t, seconds=True)}] ",
}


def whatsapp(rows, style: str, newline: str = "\n", chat: str = "") -> bytes:
    """``chat``: iPhones write WhatsApp's own notices as if the chat had sent them."""
    out = []
    for m in rows:
        body = m.written or m.text
        who = m.who or chat
        mark = LRM if style.startswith("ios") and body.startswith(LRM) else ""  # iPhones also mark the line itself
        out.append(f"{mark}{HEADS[style](m.at)}{who + ': ' if who else ''}{body}".replace("\n", newline))
    return (newline.join(out) + newline).encode()


def sms(conversations, others) -> bytes:
    rule, line = "=" * 50, "-" * 50
    out = ["[Exported on 02/01/2026, 10:31 with SMS Exporter android app:", "https://example.test/sms-exporter]", "", ""]
    for i, (rows, other) in enumerate(zip(conversations, others, strict=False)):
        person = f"{other} (+1555010{i:04d})"
        out += [rule, f"Conversation with {person}", f"{len(rows)} messages", rule, ""]
        for m in rows:
            out += [f"{'Sent to' if m.who == 'Me' else 'Received from'} {person} on {m.at:%m/%d/%Y, %H:%M}", "",
                    f" {m.text}", line, ""]
    return "\n".join(out).encode()


def _day_line(day: date, lang: str) -> str:
    rule = "-" * 15
    if lang == "ko":
        return f"{rule} {day.year}년 {day.month}월 {day.day}일 {KOREAN_DAYS[day.weekday()]}요일 {rule}"
    return f"{rule} {DAYS[day.weekday()]}, {MONTHS[day.month - 1]} {day.day}, {day.year} {rule}"


def kakao_pc(rows, lang: str, title: str) -> bytes:
    """A computer's export: UTF-8 with a mark at the start, CRLF, the date on a line of its own."""
    out = [title, ("저장한 날짜" if lang == "ko" else "Saved Date") + " : 2027-01-02 03:45:54"]
    day = None
    for m in rows:
        if m.at and m.at.date() != day:
            day = m.at.date()
            out += ["", _day_line(day, lang)]
        time = m.at and (_korean(m.at) if lang == "ko" else _english(m.at, space=" "))
        out.append(f"[{m.who}] [{time}] {m.text}" if m.who else m.text)  # notices have no time
    return b"\xef\xbb\xbf" + ("\n".join(out).replace("\n", "\r\n") + "\r\n").encode()


def kakao_phone(rows, phone: str, title: str) -> bytes:
    """A phone's export: the date and time on every message, and a line above each day."""
    def stamp(t):
        if phone == "english":
            return f"{MONTHS[t.month - 1]} {t.day}, {t.year}, {_english(t, space=' ')}"
        return f"{t.year}. {t.month}. {t.day}. {_korean(t)}" if phone == "iphone" else \
            f"{t.year}년 {t.month}월 {t.day}일 {_korean(t)}"

    def heading(t):
        return f"{t.year}년 {t.month}월 {t.day}일 {KOREAN_DAYS[t.weekday()]}요일" if phone == "iphone" else stamp(t)

    out = [title, ("Date Saved" if phone == "english" else "저장한 날짜") + f" : {stamp(datetime(2027, 1, 2, 15, 4))}", ""]
    day = None
    for m in rows:
        if m.at.date() != day:
            day = m.at.date()
            out += ["", heading(m.at)]
        out.append(f"{stamp(m.at)}, {m.who + ' : ' if m.who else ''}{m.text}")
    return ("\n".join(out) + "\n").encode()


def teams(rows, first: int, title: str) -> bytes:
    """A Purview transcript. ``first`` keeps a message's id the same in every file that holds it."""
    people = sorted({m.who for m in rows})
    out = [f'<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>{title}</title></head>\n<body>\n']
    for i, m in enumerate(rows, start=first):
        ident = str(1770000000000 + i)
        address = m.who.lower().replace(" ", ".") + "@example.test"
        meta = {"CreatedDateTime": f"{m.at.isoformat()}Z", "SkypeItemId": ident,
                "From": {"user": {"id": f"00000000-aaaa-4000-8000-{sum(map(ord, m.who)):012d}", "displayName": m.who}},
                **({"ParentMessageId": str(1770000000000 + i - 1)} if i % 5 == 4 else {})}
        body = m.written or "".join(f"<p>{html.escape(line)}</p>" for line in m.text.split("\n"))
        out.append(
            f'<div class="message message--chat message--{"author" if m.who == people[0] else "responder"}" id="m_{ident}">\n'
            f'  <span class="message__author">{m.who} &lt;{address}&gt;</span>\n'
            f'  <span class="message__date">{m.at:%m/%d/%Y}</span>'
            f' <span class="message__time">{_english(m.at, space=" ")}</span>\n'
            f'  <div class="message__content">{body}</div>\n'
            f'  <script type="application/json">{json.dumps(meta)}</script>\n</div>\n')
    return ("".join(out) + "</body></html>\n").encode()
