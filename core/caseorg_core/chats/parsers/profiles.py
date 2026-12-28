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
    # iPhones write a document's own name and length first: "Lease.pdf • \u200e2 pages \u200e<attached: 0013-Lease.pdf>".
    {"match": r"^[^\n]{1,300}\u200e<attached: (?P<name>[^>]+)>$", "kind": "media"},
    {"match": r"^[^\n]{1,300}\u200edocument omitted$", "kind": "media_missing"},
    {"match": r"^\u200e?(?P<name>.+?\.[A-Za-z0-9]{1,6}) \(file attached\)$", "kind": "media"},
    {"match": r"^\u200e?(?:<Media omitted>|null|(?:image|video|audio|sticker|GIF|document|Contact card) omitted)$",
     "kind": "media_missing"},
    {"match": r"^\u200e?(?:This message was deleted|You deleted this message)\.?$", "kind": "deleted"},
    {"match": r"^\u200e?(?:Missed (?:voice|video) call|(?:Voice|Video) call)(?:, .*)?$", "kind": "call"},
    {"match": r"^\u200e?location: https?://\S+$", "kind": "location"},
    {"match": r"^\u200e?POLL:", "kind": "poll"},
]

WHATSAPP_SYSTEM = [
    r"^Messages and calls are end-to-end encrypted",
    r"^Your security code with .+ changed",
    r"^You (?:blocked|unblocked) this contact",
    r"^.+ (?:created (?:this )?group|added|removed|left|joined using this group's invite link)\b",
    r"^.+ changed (?:the subject|the group name|the group description)",
    r"^.+ changed (?:this group['’]s|the group) icon\.?$",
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

# Phones set to Korean write no comma between the date and the time: "2026. 3. 2. 오후 9:14 - 이름: 글".
WHATSAPP_ANDROID_NO_COMMA = {
    **copy.deepcopy(WHATSAPP_ANDROID),
    "key": "whatsapp-android-nocomma",
    "label": "WhatsApp (Android, no comma after the date)",
    "start": "{date} {time} - {rest}",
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

# KakaoTalk ``.txt``: a title line, "Saved Date : …", then day-separator lines that carry the date and
# "[sender] [time] text" messages with the time only. The Korean app writes the same with Korean words.
KAKAO_EN = {
    "key": "kakao-en",
    "label": "KakaoTalk (English)",
    "platform": "kakao",
    "layout": "lines",
    "title_line": True,
    "preamble": [{"match": r"^Saved Date ?: ?(?P<exported_on>.+)$"}],
    "day_line": "{rule} {weekday}, {month} {day}, {year} {rule}",
    "start": "[{sender}] [{time}] {body}",
    "sender_sep": ": ",
    "system": [],
    "markers": [
        {"match": r"^(?:Photo|\d{1,3} photos|Video|Voice Note|Emoticons?)$", "kind": "media_missing"},
        {"match": r"^(?:This message has been deleted\.?|Deleted message)$", "kind": "deleted"},
    ],
    "strip_leading": "\ufeff",
    "date_hint": "ymd",
}

KAKAO_KO = {
    **copy.deepcopy(KAKAO_EN),
    "key": "kakao-ko",
    "label": "KakaoTalk (Korean)",
    "preamble": [{"match": r"^(?:저장한 날짜|Saved Date) ?: ?(?P<exported_on>.+)$"}],
    "day_line": "{rule} {year}년 {month}월 {day}일 {weekday} {rule}",
    "markers": [
        {"match": r"^(?:사진(?: \d{1,3}장)?|동영상|음성메시지|이모티콘)$", "kind": "media_missing"},
        {"match": r"^삭제된 메시지입니다\.?$", "kind": "deleted"},
    ],
    # A computer's export writes these on a line of their own, with no name and no time.
    "notice": [r"^[^\n]{1,80}님이 (?:들어왔습니다|나갔습니다)\.?$",
               r"^[^\n]{1,80}님이 [^\n]{1,300}님을 초대(?:했|하였)습니다\.?$"],
}

# KakaoTalk phone exports: every message line has its own date and time, and a line with only a date (Android adds the
# time, iPhone the weekday) stands above each day. A line without " : " is a notice, such as someone leaving.
KAKAO_MOBILE_KO = {
    **copy.deepcopy(KAKAO_KO),
    "key": "kakao-mobile-ko",
    "label": "KakaoTalk (phone, Korean)",
    "start": "{date} {time}, {rest}",
    "sender_sep": " : ",
    "divider": [
        r"^\d{4}년 \d{1,2}월 \d{1,2}일 (?:오전|오후) \d{1,2}:\d{2}$",
        r"^\d{4}년 \d{1,2}월 \d{1,2}일 [월화수목금토일]요일$",
        r"^\d{4}\.\s?\d{1,2}\.\s?\d{1,2}\.\s?[월화수목금토일]요일$",
    ],
}
del KAKAO_MOBILE_KO["day_line"], KAKAO_MOBILE_KO["notice"]  # phones give notices a time

KAKAO_MOBILE_EN = {
    **copy.deepcopy(KAKAO_EN),
    "key": "kakao-mobile-en",
    "label": "KakaoTalk (phone, English)",
    "preamble": [{"match": r"^(?:Date Saved|Saved Date) ?: ?(?P<exported_on>.+)$"}],
    "start": "{date}, {time}, {rest}",
    "sender_sep": " : ",
    "divider": [r"^[A-Z][a-z]{2,8} \d{1,2}, \d{4}, \d{1,2}:\d{2}[ \u202f](?:AM|PM)$",
                r"^[A-Z][a-z]{5,8}, [A-Z][a-z]{2,8} \d{1,2}, \d{4}$"],
}
del KAKAO_MOBILE_EN["day_line"]

# Teams chat transcripts from a Purview eDiscovery export (parsers/teams.py). The rules are in code for now;
# HTML profiles become editable with the export-folder import.
TEAMS_PURVIEW = {
    "key": "teams-purview",
    "label": "Microsoft Teams (Purview transcript)",
    "platform": "teams",
    "layout": "teams_html",
    "utc_times": True,
    "markers": [],
    "date_hint": "mdy",
}

BUILT_IN = {p["key"]: p for p in (WHATSAPP_ANDROID, WHATSAPP_IOS, WHATSAPP_IOS_NO_COMMA, SMS_EXPORTER, KAKAO_EN,
                                  KAKAO_KO, TEAMS_PURVIEW, WHATSAPP_ANDROID_NO_COMMA, KAKAO_MOBILE_KO,
                                  KAKAO_MOBILE_EN)}


def get(key: str) -> dict:
    if key not in BUILT_IN:
        raise KeyError(f"Unknown format profile {key!r}")
    return copy.deepcopy(BUILT_IN[key])


def spec_sha256(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def summary() -> list[dict]:
    return [{"key": p["key"], "label": p["label"], "platform": p["platform"]} for p in BUILT_IN.values()]
