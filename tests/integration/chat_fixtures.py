"""Make the synthetic chat exports in tests/fixtures/chats, with the known answers for each. No Django, no database.

    python3 tests/integration/chat_fixtures.py            check that the files on disk are what this makes
    python3 tests/integration/chat_fixtures.py --write    write them again after a change here

Every person, number and message is invented. The layouts are the ones the app says it reads; no real export was used,
so they show that the reader handles these layouts, not that every phone writes them. Each chat is a list of ``Msg``
first and a file second: the known answers come from the list, never from reading the file back.
"""

from __future__ import annotations

import io
import json
import random
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chat_fixture_layouts as layouts  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "chats"
SEED = 1709
LRM = "\u200e"
VANCOUVER, SEOUL, TORONTO = "America/Vancouver", "Asia/Seoul", "America/Toronto"
EN = ("Ada Quillfern", "Bo Zebrawood", "Cy Marrowby")
KO = ("퀼펀", "제브라우드", "매로우비")
CREW = "Marble Lane Crew"

TALK = {
    "en": ("The parcel is at the side door", "Can we move it to Thursday?", "Fine by me", "I paid the second invoice",
           "Who has the blue ladder?", "Re: the plan: ok", "It was 40.50, not 45.00", "Running late, ten minutes",
           "See https://example.test/a?b=1", "[not] a [sender] line", "Yes 👍🏽", "The heater is off again - same as before"),
    "ko": ("택배는 옆문에 있어요", "목요일로 옮길 수 있을까요?", "저는 괜찮아요", "두 번째 청구서를 냈어요",
           "파란 사다리 누가 가지고 있나요?", "약속: 두 시", "45,000원이 아니라 40,500원이에요", "10분 늦어요",
           "네 👍🏽", "히터가 또 꺼졌어요 - 지난번과 같아요"),
}


@dataclass(frozen=True)
class Msg:
    at: datetime | None  # the time on the phone; None when the export gives none
    who: str  # "" is a notice from the app
    text: str
    kind: str = "text"
    edited: bool = False
    file: str = ""
    written: str = ""  # what the export writes, when it is not ``text``


@dataclass(frozen=True)
class Fixture:
    name: str
    profile: str
    data: bytes
    messages: list[Msg]
    timezone: str = "UTC"
    self_name: str = ""
    present: frozenset | None = None  # the files beside the chat, when the export is a zip
    warnings: tuple[str, ...] = ()
    meta: dict = field(default_factory=dict)

    def answers(self) -> dict:
        return {
            "profile": self.profile, "timezone": self.timezone, "self_name": self.self_name,
            "warnings": sorted(self.warnings), "meta": self.meta, "count": len(self.messages),
            "messages": [{
                "at": m.at.isoformat() if m.at else None, "sender": m.who, "kind": m.kind, "text": m.text,
                **({"edited": True} if m.edited else {}),
                **({"file": m.file, "present": None if self.present is None else m.file in self.present}
                   if m.file else {}),
            } for m in self.messages],
        }


def talk(seed: str, start: datetime, people, lang: str, count: int, step: int = 400, seconds: bool = False) -> list[Msg]:
    """Ordinary messages, always the same for the same seed, each later than the one before."""
    rng = random.Random(f"{SEED}-{seed}")
    out, at = [], start
    for _ in range(count):
        out.append(Msg(at, rng.choice(people), rng.choice(TALK[lang])))
        at += timedelta(minutes=rng.randint(1, step), seconds=rng.randint(0, 59) if seconds else 0)
    return out


def after(rows: list[Msg], minutes: int = 3) -> datetime:
    return rows[-1].at + timedelta(minutes=minutes)


def then(rows: list[Msg], *parts) -> list[Msg]:
    """Add messages three minutes apart. Each part is (who, text) or (who, text, {other fields})."""
    for who, text, *more in parts:
        rows.append(Msg(after(rows), who, text, **(more[0] if more else {})))
    return rows


# ------------------------------------------------------------------ WhatsApp

SYSTEM = {"kind": "system"}


def _whatsapp_group(extra: int = 0) -> list[Msg]:
    a, b, c = EN
    rows = [Msg(datetime(2026, 1, 13, 0, 6), "", "Messages and calls are end-to-end encrypted. Tap to learn more.", "system")]
    then(rows, ("", f'{a} created group "{CREW}: north"', SYSTEM), ("", f"{a} added {b}", SYSTEM),
         ("", f"{c} joined using this group's invite link", SYSTEM))
    rows += talk("ca", after(rows), EN, "en", 9)
    then(rows, (a, "Three things:\n- keys\n\n9:15 AM at the gate\n2026-01-20 is the last day"),
         (b, "I will bring them", {"edited": True, "written": "I will bring them <This message was edited>"}),
         (c, "This message was deleted", {"kind": "deleted"}), (a, "<Media omitted>", {"kind": "media_missing"}),
         (b, "오늘 늦어요 👩‍👩‍👧‍👦"), (c, "Reacted ❤️ to “I will bring them”"),
         ("", f'{a} changed the group name from "{CREW}: north" to "{CREW}: south"', SYSTEM),
         ("", f"{c} left", SYSTEM), (a, "Missed voice call", {"kind": "call"}))
    return rows + talk("ca-later", after(rows), EN[:2], "en", extra)


def _whatsapp_us() -> list[Msg]:
    a, b = EN[:2]
    rows = talk("us", datetime(2026, 3, 14, 11, 58), EN[:2], "en", 12)
    return then(rows, (a, "null", {"kind": "media_missing"}), (b, "POLL:\nWhich day?\nOPTION: Monday (1 vote)", {"kind": "poll"}),
                (a, "location: https://maps.example.test/?q=1,2", {"kind": "location"}))


def _whatsapp_zip() -> tuple[list[Msg], frozenset]:
    a, b = EN[:2]
    rows = talk("uk", datetime(2026, 2, 27, 21, 14), EN[:2], "en", 6)
    here, gone, card = "IMG-20260228-WA0001.jpg", "PTT-20260228-WA0002.opus", "Cy Marrowby.vcf"
    then(rows, (a, f"{here} (file attached)\nThe crack above the door", {"kind": "media", "file": here}),
         (b, f"{gone} (file attached)", {"kind": "media", "file": gone}),
         (b, f"{card} (file attached)", {"kind": "contact", "file": card}))
    return rows, frozenset({here, card})


def _whatsapp_ios() -> list[Msg]:
    a, b, c = EN
    rows = [Msg(datetime(2026, 3, 14, 21, 14, 3), "", f"{LRM}Messages and calls are end-to-end encrypted.", "system")]
    then(rows, ("", f"{LRM}You created this group", SYSTEM), ("", f"{LRM}{a} added {b}", SYSTEM))
    rows += talk("ios", after(rows), EN, "en", 8, seconds=True)
    photo, pdf = "00000012-PHOTO-2026-03-16-08-00-00.jpg", "00000013-Lease.pdf"
    return then(
        rows, (a, f"{LRM}<attached: {photo}>", {"kind": "media", "file": photo}),
        (b, f"Lease.pdf • {LRM}2 pages {LRM}<attached: {pdf}>", {"kind": "media", "file": pdf}),
        (c, f"{LRM}image omitted", {"kind": "media_missing"}),
        (c, f"Notes.pdf • {LRM}1 page {LRM}document omitted", {"kind": "media_missing"}),
        (a, "First line\n\nthird line"), (b, f"{LRM}This message was deleted.", {"kind": "deleted"}),
        (a, "Moved to noon", {"edited": True, "written": f"Moved to noon {LRM}<This message was edited>"}),
        (b, f"{LRM}Missed voice call, {LRM}Tap to call back", {"kind": "call"}),
        ("", f"{LRM}{c} left", SYSTEM), ("", f"{LRM}{a} changed the group name to “{CREW}: east”", SYSTEM))


def _whatsapp_korean(seconds: bool) -> list[Msg]:
    a, b, _ = KO
    rows = talk("ko-ios" if seconds else "ko", datetime(2026, 3, 2, 23, 58), KO[:2], "ko", 9, seconds=seconds)
    return then(rows, (a, "첫 줄\n둘째 줄\n오후 3:00에 봐요"), (b, "Okay, see you at 3 🙂"), (a, "오후 12:30 점심 어때요?"))


# ------------------------------------------------------------------ KakaoTalk


def _kakao_pc_ko() -> list[Msg]:
    a, b, c = KO
    rows = talk("kakao-ko", datetime(2026, 3, 2, 9, 41), KO, "ko", 8)
    then(rows, (a, "첫 줄\n둘째 줄\n\n넷째 줄"), (b, "사진", {"kind": "media_missing"}), (b, "사진 3장", {"kind": "media_missing"}),
         (c, "삭제된 메시지입니다.", {"kind": "deleted"}), (a, "이모티콘", {"kind": "media_missing"}))
    rows.append(Msg(None, "", f"{c}님이 나갔습니다.", "system"))
    rows.append(Msg(None, "", f"{a}님이 {c}님을 초대했습니다.", "system"))
    rows.append(Msg(rows[-3].at + timedelta(days=1), a, "어제 민수님이 나갔습니다. 다시 올까요?"))
    return rows


def _kakao_pc_en() -> list[Msg]:
    rows = talk("kakao-en", datetime(2026, 10, 9, 11, 55), EN[:2], "en", 8)
    return then(rows, (EN[0], "Two lines\nand [a bracket] here"), (EN[1], "Photo", {"kind": "media_missing"}),
                (EN[1], "안녕하세요 😀"), (EN[0], "This message has been deleted.", {"kind": "deleted"}))


def _kakao_phone_ko() -> list[Msg]:
    a, b, c = KO
    rows = talk("kakao-phone", datetime(2026, 3, 2, 9, 41), KO, "ko", 8)
    return then(rows, (a, "첫 줄\n둘째 줄"), (b, "사진", {"kind": "media_missing"}), ("", f"{c}님이 나갔습니다.", SYSTEM),
                (a, "끝: 네 시"))


def _kakao_phone_en() -> list[Msg]:
    rows = talk("kakao-phone-en", datetime(2026, 3, 2, 9, 41), EN[:2], "en", 8)
    return then(rows, (EN[0], "March 9, 2026, at noon : same place"), (EN[1], "Photo", {"kind": "media_missing"}))


# ------------------------------------------------------------------ SMS, Teams, time zones


def _sms() -> list[list[Msg]]:
    """Two conversations in one file. "Me" is the phone's owner."""
    first = talk("sms", datetime(2026, 1, 25, 16, 41), ("Me", EN[0]), "en", 8)
    then(first, (EN[0], "A dashed line\n" + "-" * 50 + "\ninside it"), (EN[0], ""), ("Me", "Liked “Fine by me”"),
         (EN[0], "네, 알겠습니다 🙂\n\n끝"))
    return [first, talk("sms-2", datetime(2026, 1, 28, 8, 0), ("Me", EN[1]), "en", 4)]


def _teams() -> list[Msg]:
    a, b = EN[:2]
    rows = talk("teams", datetime(2026, 2, 13, 10, 5), EN[:2], "en", 6, step=50, seconds=True)
    return then(rows, (a, "Line one\nLine two\nLine three", {"written": "<p>Line one<br>Line two</p><p>Line three</p>"}),
                (b, "Sounds good 😀", {"written": '<p>Sounds good <emoji id="grinning" alt="😀"></emoji></p>'}),
                (b, "[image: plan.png]", {"written": '<p><img src="https://example.test/x/plan.png" alt="plan.png"></p>'}),
                (a, ""), (a, "예산이 승인됐어요 & done", {"written": "<div>예산이 승인됐어요 &amp; done</div>"}),
                (b, "Before the list\nitem", {"written": "Before the list<p>item</p>"}))


def _two_zones(zone: str) -> list[Msg]:
    """One conversation as two phones show it: the same moments, a different time (and day) on the page."""
    rows = talk("zones", datetime(2026, 3, 5, 20, 10), EN[:2], "en", 14)
    return [Msg(m.at.replace(tzinfo=UTC).astimezone(ZoneInfo(zone)).replace(tzinfo=None), m.who, m.text) for m in rows]


def _clock_change() -> list[Msg]:
    """1 November 2026 in Toronto: 1:00 to 2:00 a.m. happens twice, and the export does not say which is meant."""
    times = ((0, 50), (1, 20), (1, 55), (1, 10), (1, 40), (2, 5))
    return [Msg(datetime(2026, 11, 1, h, m), EN[i % 2], f"Message {i + 1}") for i, (h, m) in enumerate(times)] + \
        talk("clock", datetime(2026, 11, 13, 9, 0), EN[:2], "en", 3)


# ------------------------------------------------------------------ the set


def _zip(members: list[tuple[str, bytes]]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:  # stored, with a fixed date: the same bytes everywhere
        for name, data in members:
            info = zipfile.ZipInfo(name, (2026, 3, 1, 0, 0, 0))
            info.create_system = 3
            z.writestr(info, data)
    return out.getvalue()


def fixtures() -> list[Fixture]:
    wa = layouts.whatsapp
    group, longer = _whatsapp_group(), _whatsapp_group(extra=6)
    zipped, present = _whatsapp_zip()
    kakao_title = f"{CREW} 님과 카카오톡 대화"
    teams = _teams()
    out = [
        Fixture("whatsapp-android-canada.txt", "whatsapp-android", wa(group, "ca"), group, VANCOUVER, EN[0]),
        Fixture("whatsapp-android-canada-exported-again.txt", "whatsapp-android", wa(longer, "ca"), longer, VANCOUVER, EN[0]),
        Fixture("whatsapp-android-uk.zip", "whatsapp-android", _zip(
            [("WhatsApp Chat with Bo Zebrawood.txt", wa(zipped, "uk"))]
            + [(name, b"synthetic, not a real file") for name in sorted(present)]), zipped, "Europe/London", EN[0], present),
        Fixture("whatsapp-android-us.txt", "whatsapp-android", wa(_whatsapp_us(), "us", newline="\r\n"), _whatsapp_us(),
                VANCOUVER),
        Fixture("whatsapp-android-korea.txt", "whatsapp-android-nocomma", wa(_whatsapp_korean(False), "ko"),
                _whatsapp_korean(False), SEOUL, KO[0]),
        Fixture("whatsapp-iphone-us.txt", "whatsapp-ios", wa(_whatsapp_ios(), "ios-us", newline="\r\n", chat=CREW),
                _whatsapp_ios(), VANCOUVER, EN[1]),
        Fixture("whatsapp-iphone-germany.txt", "whatsapp-ios", wa(rows := talk(
            "de", datetime(2026, 3, 14, 21, 14), EN[:2], "en", 8, seconds=True), "ios-de"), rows, "Europe/Berlin",
            warnings=("date_order_ambiguous",)),
        Fixture("whatsapp-iphone-korea.txt", "whatsapp-ios-nocomma", wa(_whatsapp_korean(True), "ios-ko"),
                _whatsapp_korean(True), SEOUL),
        Fixture("whatsapp-phone-in-seoul.txt", "whatsapp-android", wa(_two_zones(SEOUL), "ca"), _two_zones(SEOUL), SEOUL),
        Fixture("whatsapp-phone-in-vancouver.txt", "whatsapp-android", wa(_two_zones(VANCOUVER), "ca"),
                _two_zones(VANCOUVER), VANCOUVER),
        Fixture("whatsapp-clock-change.txt", "whatsapp-android", wa(_clock_change(), "ca"), _clock_change(), TORONTO,
                warnings=("dst", "time_backwards")),
        Fixture("sms-exporter.txt", "sms-exporter", layouts.sms(_sms(), EN[:2]), [m for part in _sms() for m in part],
                VANCOUVER, meta={"stated_count": 16, "title": EN[0]}),
        Fixture("kakao-computer-korea.txt", "kakao-ko", layouts.kakao_pc(_kakao_pc_ko(), "ko", kakao_title), _kakao_pc_ko(),
                SEOUL, KO[1], warnings=("notice_without_time",), meta={"title": kakao_title}),
        Fixture("kakao-computer-english.txt", "kakao-en", layouts.kakao_pc(_kakao_pc_en(), "en", f"Chat with {CREW}"),
                _kakao_pc_en(), SEOUL, meta={"title": f"Chat with {CREW}"}),
        *(Fixture(f"kakao-{phone}-korea.txt", "kakao-mobile-ko", layouts.kakao_phone(_kakao_phone_ko(), phone, kakao_title),
                  _kakao_phone_ko(), SEOUL, meta={"title": kakao_title}) for phone in ("android", "iphone")),
        Fixture("kakao-android-english.txt", "kakao-mobile-en", layouts.kakao_phone(
            _kakao_phone_en(), "english", f"KakaoTalk Chats with {CREW}"), _kakao_phone_en(), SEOUL,
            meta={"title": f"KakaoTalk Chats with {CREW}"}),
        # Purview splits one chat into files that overlap: the last four messages of part 1 are also in part 2.
        Fixture("teams-purview-part-1.html", "teams-purview", layouts.teams(teams[:9], 0, "Part 1"), teams[:9],
                meta={"title": "Part 1"}),
        Fixture("teams-purview-part-2.html", "teams-purview", layouts.teams(teams[5:], 5, "Part 2"), teams[5:],
                meta={"title": "Part 2"}),
    ]
    return out


def long_chat(style: str, count: int = 20_000) -> Fixture:
    """A very long chat. Made when it is needed and never stored."""
    rows = talk(f"long-{style}", datetime(2024, 1, 13, 9, 0), KO if style == "kakao" else EN,
                "ko" if style == "kakao" else "en", count, step=60)
    if style == "whatsapp":
        return Fixture("long.txt", "whatsapp-android", layouts.whatsapp(rows, "ca"), rows)
    if style == "kakao":
        return Fixture("long.txt", "kakao-ko", layouts.kakao_pc(rows, "ko", "긴 대화"), rows, meta={"title": "긴 대화"})
    if style == "sms":
        rows = [Msg(m.at, "Me" if m.who == EN[1] else EN[0], m.text) for m in rows]
        return Fixture("long.txt", "sms-exporter", layouts.sms([rows], EN[:1]), rows,
                       meta={"stated_count": count, "title": EN[0]})
    return Fixture("long.html", "teams-purview", layouts.teams(rows, 0, "Long"), rows, meta={"title": "Long"})


def files() -> dict[str, bytes]:
    made = fixtures()
    answers = json.dumps({f.name: f.answers() for f in made}, ensure_ascii=False, indent=1) + "\n"
    return {**{f.name: f.data for f in made}, "answers.json": answers.encode()}


def main() -> int:
    wrong = []
    for name, data in files().items():
        path = FOLDER / name
        if "--write" in sys.argv:
            path.write_bytes(data)
        elif not path.exists() or path.read_bytes() != data:
            wrong.append(name)
    print("Different from what this makes: " + ", ".join(wrong) if wrong else "The files are up to date.")
    return bool(wrong)


if __name__ == "__main__":
    raise SystemExit(main())
