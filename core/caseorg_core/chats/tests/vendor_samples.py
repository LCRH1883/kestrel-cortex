"""Made-up chat exports in the layouts each app writes. Every name, number and message is invented.

Expected messages were written by hand: (local time, sender, first line of the text). A sender of "" is an app notice.
The "basis" says where the layout comes from: "described" in a public parser's documentation or code, "existing" (the
layout this app was first built for), or "known" (general knowledge, not checked against a page or a real file).
"""

from dataclasses import dataclass

from . import samples as S

LRM = "\u200e"
NNBSP = "\u202f"


@dataclass(frozen=True)
class Sample:
    name: str
    profile: str
    basis: str
    text: str
    expected: list
    headings: int = 0  # lines with text that belong to no message
    confirm_order: bool = False  # read correctly, but the user is asked to confirm the date order


SAMPLES = [
    # Header shapes: https://docs.rs/crate/chatpack/0.6.0/source/src/parsing/whatsapp.rs
    Sample("whatsapp-ios-us", "whatsapp-ios", "described",
           f"[3/14/26, 9:14:03{NNBSP}PM] Quillfern Crew: {LRM}Messages and calls are end-to-end encrypted.\n"
           f"[3/14/26, 9:14:09{NNBSP}PM] Ada Quillfern: On my way: five minutes\n"
           f"[3/15/26, 12:01:00{NNBSP}AM] Bo Zebrawood: {LRM}image omitted\n",
           [("2026-03-14T21:14:03", "", "\u200eMessages and calls are end-to-end encrypted."),
            ("2026-03-14T21:14:09", "Ada Quillfern", "On my way: five minutes"),
            ("2026-03-15T00:01:00", "Bo Zebrawood", "\u200eimage omitted")]),
    Sample("whatsapp-ios-german", "whatsapp-ios", "described",
           "[14.03.26, 21:14:03] Ada Quillfern: Hallo\n[15.03.26, 08:00:00] Bo Zebrawood: Guten Morgen\n",
           [("2026-03-14T21:14:03", "Ada Quillfern", "Hallo"), ("2026-03-15T08:00:00", "Bo Zebrawood", "Guten Morgen")],
           confirm_order=True),  # 14.03.26 could also be 26 March 2014
    Sample("whatsapp-ios-korean", "whatsapp-ios-nocomma", "existing",
           "[2026. 3. 2. 오후 9:14:03] 퀼펀: 안녕하세요\n[2026. 3. 3. 오전 12:05:00] 제브라우드: 네\n",
           [("2026-03-02T21:14:03", "퀼펀", "안녕하세요"), ("2026-03-03T00:05:00", "제브라우드", "네")]),
    Sample("whatsapp-android-uk", "whatsapp-android", "described",
           "14/03/2026, 21:14 - Messages and calls are end-to-end encrypted.\n"
           "14/03/2026, 21:15 - Ada Quillfern: Two lines\nsecond line\n15/03/2026, 08:00 - Bo Zebrawood: ok\n",
           [("2026-03-14T21:14:00", "", "Messages and calls are end-to-end encrypted."),
            ("2026-03-14T21:15:00", "Ada Quillfern", "Two lines"), ("2026-03-15T08:00:00", "Bo Zebrawood", "ok")]),
    Sample("whatsapp-android-us", "whatsapp-android", "known",
           f"3/14/26, 9:14{NNBSP}PM - Ada Quillfern: <Media omitted>\n3/15/26, 8:00{NNBSP}AM - Bo Zebrawood: ok\n",
           [("2026-03-14T21:14:00", "Ada Quillfern", "<Media omitted>"), ("2026-03-15T08:00:00", "Bo Zebrawood", "ok")]),
    Sample("whatsapp-android-korean", "whatsapp-android-nocomma", "known",
           "2026. 3. 2. 오후 9:14 - 퀼펀: 안녕하세요\n2026. 3. 3. 오전 8:00 - 제브라우드: 네\n둘째 줄\n",
           [("2026-03-02T21:14:00", "퀼펀", "안녕하세요"), ("2026-03-03T08:00:00", "제브라우드", "네")]),
    Sample("sms-exporter", "sms-exporter", "existing", S.SMS_EXPORTER,
           [("2024-10-25T16:41:00", "Me", "First line"),
            ("2024-10-25T16:45:00", "Alex Doe", "A body with a dashed line"),
            ("2024-10-26T09:00:00", "Alex Doe", "Last")], headings=9),
    # Computer and Android layouts: https://github.com/uoneway/kakaotalk_msg_preprocessor
    Sample("kakao-pc-korean", "kakao-ko", "described",
           "퀼펀 님과 카카오톡 대화\n저장한 날짜 : 2026-03-05 15:04:05\n\n"
           "--------------- 2026년 3월 2일 월요일 ---------------\n[퀼펀] [오전 9:41] 안녕하세요\n"
           "[제브라우드] [오후 1:15] 첫 줄\n둘째 줄\n",
           [("2026-03-02T09:41:00", "퀼펀", "안녕하세요"), ("2026-03-02T13:15:00", "제브라우드", "첫 줄")], headings=3),
    Sample("kakao-pc-english", "kakao-en", "existing", S.KAKAO_EN,
           [("2024-10-09T09:41:00", "Alex Doe", "Are you there?"), ("2024-10-09T09:42:00", "Sam/Lee 🙂", "Yes"),
            ("2024-10-10T00:05:00", "Alex Doe", "Photo"), ("2024-10-10T13:15:00", "Sam/Lee 🙂", "[not] a [sender] line")],
           headings=4),
    Sample("kakao-android-korean", "kakao-mobile-ko", "described",
           "퀼펀 님과 카카오톡 대화\n저장한 날짜 : 2026년 3월 5일 오후 3:04\n\n\n"
           "2026년 3월 2일 오전 9:41\n2026년 3월 2일 오전 9:41, 퀼펀 : 안녕하세요\n"
           "2026년 3월 2일 오후 12:15, 제브라우드 : 약속: 두 시\n둘째 줄\n\n"
           "2026년 3월 3일 오전 12:01\n2026년 3월 3일 오전 12:01, 퀼펀님이 나갔습니다.\n",
           [("2026-03-02T09:41:00", "퀼펀", "안녕하세요"), ("2026-03-02T12:15:00", "제브라우드", "약속: 두 시"),
            ("2026-03-03T00:01:00", "", "퀼펀님이 나갔습니다.")], headings=4),
    Sample("kakao-iphone-korean", "kakao-mobile-ko", "known",
           "퀼펀 님과 카카오톡 대화\n저장한 날짜 : 2026. 3. 5. 오후 3:04\n\n2026년 3월 2일 월요일\n"
           "2026. 3. 2. 오전 9:41, 퀼펀 : 안녕하세요\n2026. 3. 2. 오후 1:15, 제브라우드 : 네\n",
           [("2026-03-02T09:41:00", "퀼펀", "안녕하세요"), ("2026-03-02T13:15:00", "제브라우드", "네")], headings=3),
    Sample("kakao-android-english", "kakao-mobile-en", "described",
           "KakaoTalk Chats with Quillfern\nDate Saved : March 5, 2026, 3:04 PM\n\n"
           "March 2, 2026, 9:41 AM\nMarch 2, 2026, 9:41 AM, Quillfern : Hello\n"
           "March 2, 2026, 1:15 PM, Zebrawood : March 9, 2026, at noon\n",
           [("2026-03-02T09:41:00", "Quillfern", "Hello"),
            ("2026-03-02T13:15:00", "Zebrawood", "March 9, 2026, at noon")], headings=3),
    Sample("teams-purview", "teams-purview", "existing", S.TEAMS_TRANSCRIPT,
           [("2024-10-13T10:05:12", "Alex Doe", "Budget is approved"),
            ("2024-10-13T10:06:40", "Sam Lee", "Thanks & noted"), ("2024-10-13T11:46:00", "Alex Doe", "edited later")]),
]
