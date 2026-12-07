"""Built-in format profiles. Profiles are plain data, so they can be stored, versioned,
copied and edited by the user (C1b) and proposed by AI (C2b) without code changes.

Two layouts:

``lines``  one message starts on a line that matches ``start``; other lines continue it
           (WhatsApp). ``sender_sep`` splits ``{rest}`` into sender and body; a rest that
           matches a ``system`` pattern, or has no separator, is a system line.
``blocks`` a header line starts a message, the body follows after a blank line, and a
           ``separator`` line ends it (SMS Exporter). ``preamble`` patterns read file headers
           such as the stated message count.

``markers`` map a whole message body to a kind (attachment, deleted, missing media ...). A marker's
named group ``name`` records the attachment file name. Patterns are raw ``regex`` patterns run with
a timeout (patterns.match); templates use the bounded pieces from patterns.PIECES.
"""

from __future__ import annotations

import copy
import hashlib
import json

WHATSAPP_MARKERS = [
    {"match": r"^\u200e?(?P<name>.+?\.vcf) \(file attached\)$", "kind": "contact"},
    {"match": r"^\u200e?<attached: (?P<name>[^>]+)>$", "kind": "media"},
    {"match": r"^\u200e?(?P<name>.+?\.[A-Za-z0-9]{1,6}) \(file attached\)$", "kind": "media"},
    {"match": r"^\u200e?(?:<Media omitted>|null|(?:image|video|audio|sticker|GIF|document|Contact card) omitted)$",
     "kind": "media_missing"},
    {"match": r"^\u200e?(?:This message was deleted|You deleted this message)\.?$", "kind": "deleted"},
    {"match": r"^\u200e?(?:Missed (?:voice|video) call|(?:Voice|Video) call(?:, .*)?)$", "kind": "call"},
    {"match": r"^\u200e?location: https?://\S+$", "kind": "location"},
    {"match": r"^\u200e?POLL:", "kind": "poll"},
]

WHATSAPP_SYSTEM = [
    r"^Messages and calls are end-to-end encrypted",
    r"^Your security code with .+ changed",
    r"^You (?:blocked|unblocked) this contact",
    r"^.+ (?:created group|added|removed|left|joined using this group's invite link)\b",
    r"^.+ changed (?:the subject|this group's icon|the group description)",
    r"^.+ changed their phone number",
    r"^Disappearing messages",
    r"^This chat is with a business account",
]

WHATSAPP_ANDROID = {
    "key": "whatsapp-android",
    "label": "WhatsApp (Android)",
    "platform": "whatsapp",
    "layout": "lines",
    "start": "{date}, {time} - {rest}",
    "sender_sep": ": ",
    "system": WHATSAPP_SYSTEM,
    "markers": WHATSAPP_MARKERS,
    "edited_marker": "<This message was edited>",
    "strip_leading": "\u200e\u200f\ufeff",
    "date_hint": "dmy",
    "self_names": ["You"],
}

WHATSAPP_IOS = {
    **copy.deepcopy(WHATSAPP_ANDROID),
    "key": "whatsapp-ios",
    "label": "WhatsApp (iPhone)",
    "start": "[{date}, {time}] {rest}",
}

# iPhone exports in locales that write the date with dots and no comma before the time,
# e.g. Korean "[2024. 1. 5. 오후 9:14:03] Name: text".
WHATSAPP_IOS_NO_COMMA = {
    **copy.deepcopy(WHATSAPP_ANDROID),
    "key": "whatsapp-ios-nocomma",
    "label": "WhatsApp (iPhone, no comma after the date)",
    "start": "[{date} {time}] {rest}",
}

SMS_EXPORTER = {
    "key": "sms-exporter",
    "label": "SMS Exporter (Android)",
    "platform": "sms",
    "layout": "blocks",
    "header": "{direction} {sender} ({phone}) on {date}, {time}",
    "directions": {"Sent to": "sent", "Received from": "received"},
    "body_after_blank": True,
    "first_line_strip": " ",
    "separator": r"^-{20,}$",
    "section_rule": r"^={20,}$",
    "preamble": [
        {"match": r"^\[Exported on (?P<exported_on>.+?) with (?P<tool>.+?):$"},
        {"match": r"^Conversation with (?P<title>.+?)(?: \((?P<phone>[^()]*)\))?$"},
        {"match": r"^(?P<stated_count>\d+) messages?$"},
        {"match": r"^https?://\S+\]?$"},
    ],
    "markers": [],
    "date_hint": "mdy",
}

BUILT_IN = {p["key"]: p for p in (WHATSAPP_ANDROID, WHATSAPP_IOS, WHATSAPP_IOS_NO_COMMA, SMS_EXPORTER)}


def get(key: str) -> dict:
    if key not in BUILT_IN:
        raise KeyError(f"Unknown format profile {key!r}")
    return copy.deepcopy(BUILT_IN[key])


def spec_sha256(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def summary() -> list[dict]:
    return [{"key": p["key"], "label": p["label"], "platform": p["platform"]} for p in BUILT_IN.values()]
