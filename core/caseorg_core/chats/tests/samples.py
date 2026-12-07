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
