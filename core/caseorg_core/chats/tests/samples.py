"""Synthetic chat exports for tests. Layouts copy real exports; every name, number and text is invented."""

import io
import zipfile

NB = " "  # narrow no-break space WhatsApp writes before a.m./p.m.
LRM = "‎"

WHATSAPP_ANDROID_CA = (
    f"2024-10-13, 12:06{NB}a.m. - Messages and calls are end-to-end encrypted. No one outside of this chat, "
    f"not even WhatsApp, can read or listen to them. Tap to learn more.\n"
    f"2024-10-13, 12:06{NB}a.m. - Alex Doe: Running late\n"
    f"2024-10-13, 12:07{NB}a.m. - Sam Lee: IMG-20241013-WA0001.jpg (file attached)\n"
    f"Caption for the photo\n"
    f"second caption line\n"
    f"2024-10-13, 12:11{NB}a.m. - Alex Doe: null\n"
    f"2024-10-13, 1:15{NB}p.m. - Sam Lee: Re: the plan: ok <This message was edited>\n"
    f"2024-10-14, 3:02{NB}p.m. - You blocked this contact. Tap to unblock.\n"
    f"2024-10-14, 3:03{NB}p.m. - Alex Doe: You deleted this message\n"
    f"2024-10-15, 9:00{NB}a.m. - Sam Lee: 오늘 늦어요\n"
)

WHATSAPP_IOS_DMY = (
    f"[05/01/2024, 21:14:03] Alex Doe: {LRM}<attached: 00000012-PHOTO-2024-01-05-21-14-03.jpg>\n"
    f"[05/01/2024, 21:15:40] Sam Lee: First line\n"
    f"continued line\n"
    f"[13/01/2024, 08:01:00] Alex Doe: Day above twelve settles the order\n"
)

# Day and month can't be told apart (all parts <= 12), and both orders keep time moving forward.
WHATSAPP_IOS_AMBIGUOUS = (
    "[01/02/2024, 10:00:00] Alex Doe: one\n"
    "[01/02/2024, 11:00:00] Sam Lee: two\n"
)

# KakaoTalk: title line, saved date, day lines carrying the date, "[sender] [time] text"; CRLF and LF mixed.
KAKAO_EN = (
    "Chat with Alex Doe\r\n"
    "Saved Date : 2025-03-02 03:45:54\r\n"
    "\r\n"
    "--------------- Wednesday, October 9, 2024 ---------------\r\n"
    "[Alex Doe] [9:41 AM] Are you there?\n"
    "[Sam/Lee 🙂] [9:42 AM] Yes\r\n"
    "second line\r\n"
    "\r\n"
    "--------------- Thursday, October 10, 2024 ---------------\n"
    "[Alex Doe] [12:05 AM] Photo\n"
    "[Sam/Lee 🙂] [1:15 PM] [not] a [sender] line\n"
)

KAKAO_KO = (
    "알렉스 님과 카카오톡 대화\n"
    "저장한 날짜 : 2025-03-02 03:45:54\n"
    "\n"
    "--------------- 2024년 10월 9일 수요일 ---------------\n"
    "[알렉스] [오전 9:41] 안녕하세요\n"
    "[샘] [오후 1:15] 네\n"
)

WHATSAPP_KOREAN_12H = (
    "[2024. 1. 5. 오후 9:14:03] Alex Doe: 안녕하세요\n"
    "[2024. 1. 5. 오전 10:01:00] Sam Lee: goes backwards on purpose\n"
)

SMS_EXPORTER = """[Exported on 08/11/2025, 10:31 with SMS Exporter android app:
https://play.google.com/store/apps/details?id=com.smartpositive.sms_exporter]



==================================================
Conversation with Alex Doe (+15550100000)
3 messages
==================================================

Sent to Alex Doe (+15550100000) on 10/25/2024, 16:41

 First line
second line
--------------------------------------------------

Received from Alex Doe (+15550100000) on 10/25/2024, 16:45

 A body with a dashed line
--------------------------------------------------
inside it
--------------------------------------------------

Received from Alex Doe (+15550100000) on 10/26/2024, 09:00

 Last
--------------------------------------------------
"""


def sms_with_count(stated: int) -> str:
    return SMS_EXPORTER.replace("\n3 messages\n", f"\n{stated} messages\n")


def whatsapp_zip(chat: str = WHATSAPP_ANDROID_CA, chat_name: str = "WhatsApp Chat with Sam Lee.txt",
                 media: tuple[str, ...] = ("IMG-20241013-WA0001.jpg",), extra_texts: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(chat_name, chat.encode("utf-8"))
        for name in media:
            z.writestr(name, b"\xff\xd8\xff\xe0synthetic-jpeg")
        for name in extra_texts:
            z.writestr(name, b"not the chat\n")
    return buf.getvalue()


def _teams_message(role: str, ident: str, author: str, date: str, time: str, paras: list[str], meta: dict) -> str:
    import json as _json
    body = "".join(f'<p class="message__content-paragraph">{p}</p>' for p in paras)
    return (
        f'<div class="message message--chat message--{role}" id="{ident}">\n'
        f'  <span class="message__author">{author}</span>\n'
        f'  <span class="message__date">{date}</span> <span class="message__time">{time}</span>\n'
        f'  <p class="message__recepient">To: Sam Lee</p>\n'
        f'  <div class="message__content">{body}</div>\n'
        f'  <script type="application/json">{_json.dumps(meta)}</script>\n'
        f'</div>\n'
    )


# Purview eDiscovery transcript layout (names, ids and text invented). Visible times are UTC with no label.
# "From" (the sender's Entra ID) is an assumed field: see the parser docstring.
ALEX_ID, SAM_ID = "00000000-aaaa-4000-8000-000000000001", "00000000-aaaa-4000-8000-000000000002"
ALEX = "Alex Doe &lt;alex.doe@example.test&gt;"
SAM = "Sam Lee &lt;sam.lee@example.test&gt;"


def _from(user_id: str, name: str) -> dict:
    return {"From": {"user": {"id": user_id, "displayName": name}}}


def _teams_file(title: str, *messages: str) -> str:
    return (f"<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"><title>{title}</title>"
            "<style>.message{}</style></head>\n<body>\n<div class=\"conversation\">\n"
            + "".join(messages) + "</div>\n</body></html>\n")


_TEAMS_1 = _teams_message(
    "responder", "133725000000000000_1728813900000_1728813900000_aa11", ALEX, "10/13/2024", "10:05 AM",
    ["Budget is approved", "see attached <img src=\"https://example.test/x/chart.png\" alt=\"chart.png\">"],
    {"CreatedDateTime": "2024-10-13T10:05:12.345Z", "SkypeItemId": "1728813912345",
     "ParentMessageId": "1728813912345", "MessageType": "RichText", **_from(ALEX_ID, "Alex Doe")})
_TEAMS_2 = _teams_message(
    "author", "133725000000000001_1728814000000_1728814000000_bb22", SAM, "10/13/2024", "10:06 AM",
    ["Thanks &amp; noted"],
    {"CreatedDateTime": "2024-10-13T10:06:40Z", "SkypeItemId": "1728814000000", "ParentMessageId": "1728813912345",
     **_from(SAM_ID, "Sam Lee")})
_TEAMS_3 = _teams_message(
    "responder", "133725000000000002_1728820000000_1728820000000_cc33", ALEX, "10/13/2024", "11:50 AM",
    ["edited later"], {"CreatedDateTime": "2024-10-13T11:46:00Z", "SkypeItemId": "1728820000000"})

TEAMS_TRANSCRIPT = _teams_file("Chat with Alex Doe", _TEAMS_1, _TEAMS_2, _TEAMS_3)

# A second file of the same chat, as Purview writes overlapping time frames: it holds messages 2 and 3 of the first
# file again (same Teams ids) and one new message. Alex's display name has changed; the account has not.
TEAMS_TRANSCRIPT_LATER = _teams_file(
    "Chat with Alex Doe (2)",
    _TEAMS_2,
    _TEAMS_3.replace(ALEX, "Alexandra Doe-Roy &lt;Alex.Doe@example.test&gt;"),
    _teams_message("responder", "133725000000000003_1728830000000_1728830000000_dd44",
                   "Alexandra Doe-Roy &lt;Alex.Doe@example.test&gt;", "10/13/2024", "2:33 PM", ["Final numbers sent"],
                   {"CreatedDateTime": "2024-10-13T14:33:20Z", "SkypeItemId": "1728830000000",
                    **_from(ALEX_ID, "Alexandra Doe-Roy")}),
)
