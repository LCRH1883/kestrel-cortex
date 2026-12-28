"""The numbers of an English or Korean text by value, for ``suggestion_numbers``: "41만", "410,000" and "0.41 million".

``read`` gives each number once, with every meaning its form allows: "20일" is the 20th or 20 days. A number that may not
be one ("one", "이 분", "third") is read too, but marked as not sure. Nothing here compares or decides anything.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from .english_numbers import ONES as _ONES, ORDINALS as _ORDINALS, TENS as _TENS
from .number_units import CLOCK, DAY_NO, HOURS, MONTH_NO, YEAR_NO, Meaning, unit_of, with_unit


@dataclass(frozen=True)
class Number:
    start: int
    written: str
    meanings: tuple[Meaning, ...]
    sure: bool = True
    figures: bool = True  # written in figures, not in words

    @property
    def long(self) -> bool:
        """Of two or more digits, as a value."""
        return any(unit == CLOCK or abs(value) >= 10 or value != value.to_integral_value() for value, unit in self.meanings)


_DASHES = str.maketrans("‘’‐‑‒–—−〜～", "''-------~")

# ------------------------------------------------------------------ words and large numbers

_BIG = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9, "trillion": 10**12}
_WORD = "|".join(sorted((*_ONES, *_TENS, *_BIG, "dozen"), key=len, reverse=True))
_WORDS = re.compile(rf"\b(?:(?:an?\s)(?=(?:{'|'.join(_BIG)}|dozen)\b))?(?:{_WORD})(?:(?:[\s-]|\sand\s)(?:{_WORD}))*\b", re.I)
_NTH = re.compile(rf"\b({'|'.join(_TENS)})[\s-]({'|'.join(_ORDINALS)})\b", re.I)
_SHORT_BIG = {"k": 1000, "m": 10**6, "mn": 10**6, "bn": 10**9, "b": 10**9}
_FIG = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_FIGURES = re.compile(rf"(?<![\d.,])(?:{_FIG})(?!\d|,\d{{3}})")
_BIG_FIGURES = re.compile(rf"(?<![\d.,])({_FIG})(?:[\s-]?(hundred|thousand|million|billion|trillion)\b|\s?(k|mn|bn)\b|(m|b)\b)", re.I)

_SINO = {c: n for n, c in enumerate("영일이삼사오육칠팔구")} | {"륙": 6}
_KOREAN_BIG = {"십": 10, "백": 100, "천": 1000, "만": 10**4, "억": 10**8, "조": 10**12}
_TENTHS = re.compile(r"(?<![가-힣\d.])(\d|[일이삼사오육칠팔구](?=할))\s?할(?!\s?(?:수|것|일|때|말|만|줄|지))(?:\s?(\d|[일이삼사오육칠팔구])\s?푼)?")
_KOREAN = re.compile(  # "3억 5천만", "1만 5천", "4억 1,200만", "300여만", "삼천오백만", "3만 5,000"
    rf"(?<![\d.,가-힣])(?!만\s?\d+\s?(?:세|살))(?:(?:{_FIG})|[일이삼사오육륙칠팔구십백천만])(?:\s?여\s?)?(?:\s?[십백천만억조](?![가-힣]?소)|(?<=[십백천만억조])\s?(?:{_FIG}|[일이삼사오육륙칠팔구](?=[십백천만억조])))*")
_NATIVE_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}
_NATIVE = {"한": 1, "두": 2, "세": 3, "석": 3, "네": 4, "넉": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
_NATIVE_FORM = rf"(?:(?:{'|'.join(_NATIVE_TENS)})(?:{'|'.join(_NATIVE)})?|{'|'.join(_NATIVE)})"
_NATIVE_WORD = re.compile(rf"(?<![가-힣])({_NATIVE_FORM})(?=\s?(?:명|개|번|장|건|대|병|채|시간|달|주|살|권|마리|가지|곳|군데|차례|잔|쌍|층|칸|단위|사람|배|회|통|상자|알|차|분))")
_SPANS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "이레": 7, "여드레": 8, "아흐레": 9, "열흘": 10, "보름": 15}
_ABOUT = re.compile(r"(한두|두세|두어|서너|너덧|네댓|대여섯|예닐곱|일고여덟)(?=\s)")


def _words_value(words: list[str]) -> int:
    total = part = 0
    for word in words:
        if word in _BIG:
            part = max(part, 1) * _BIG[word]
            if _BIG[word] > 100:
                total, part = total + part, 0
        elif word == "dozen":
            part = max(part, 1) * 12
        else:
            part += _ONES.get(word, _TENS.get(word, 0))
    return total + part


def _figure(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _korean_value(text: str) -> Decimal | None:
    """None when the parts do not make one number."""
    total = part = Decimal(0)
    last: Decimal | None = None
    for token in re.findall(rf"{_FIG}|[가-힣]", text):
        if token == "여":
            continue
        if token in _SINO or token[0].isdigit():
            if last is not None:
                return None
            last = Decimal(_SINO[token]) if token in _SINO else _figure(token)
        elif _KOREAN_BIG[token] < 10**4:
            part, last = part + (1 if last is None else last) * _KOREAN_BIG[token], None
        else:
            group = part + (last or 0)
            total, part, last = total + (group or 1) * _KOREAN_BIG[token], Decimal(0), None
    return total + part + (last or 0)


# ------------------------------------------------------------------ dates, times and lengths of time

_MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MONTH = (r"(?P<mon>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|"
          r"Nov(?:ember)?|Dec(?:ember)?)\b\.?")
_HOUR = rf"(?:\d{{1,2}}|{'|'.join(list(_ONES)[1:13])})"
_DATES = {
    "en": tuple(re.compile(p) for p in (
        rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s(?:of\s)?{_MONTH}(?:,?\s(?P<y>\d{{4}})(?!\d))?",
        rf"\b{_MONTH}\s(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])(?:,?\s(?P<y>\d{{4}})(?!\d))?", rf"\b{_MONTH},?\s(?P<y>\d{{4}})(?!\d)", rf"\b{_MONTH}")),
    "ko": tuple(re.compile(p) for p in (
        r"(?<!\d)(?P<y>\d{4}|\d{2})\s?년\s*(?P<m>\d{1,2})\s?월(?:\s*(?P<d>\d{1,2})\s?일)?", r"(?<!\d)(?P<m>\d{1,2})\s?월(?:\s*(?P<d>\d{1,2})\s?일)?",
        r"(?<![\d.])'?(?P<y>\d{4}|\d{2})\.\s?(?P<m>\d{1,2})\.\s?(?P<d>\d{1,2})(?!\d)", r"(?<!\d)(?P<y>(?:19|20)\d\d)\s?년")),
    "both": (re.compile(r"(?<![\d-])(?P<y>\d{4})[-/.]\s?(?P<m>\d{1,2})[-/.]\s?(?P<d>\d{1,2})(?![\d-])"),),
}
_ANY_ORDER = re.compile(r"(?<![\d/.-])(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?!\d)")
_TO_99 = rf"(?:(?:{'|'.join(_TENS)})(?:[\s-](?:{'|'.join(list(_ONES)[1:10])}))?|{'|'.join(_ONES)})"
_CLOCKS = {
    "en": (
        re.compile(rf"\b(?P<h>{_HOUR})(?:[:.](?P<m>\d\d))?\s?(?:-|to|and|until)\s?(?=(?:{_HOUR})(?:[:.]\d\d)?\s?[ap]\.?\s?m\b)", re.I),
        re.compile(rf"\b(?P<h>{_HOUR})(?:[:.](?P<m>\d\d))?\s?(?:[ap]\.?\s?m\b|o'clock)", re.I),
        re.compile(rf"\b(?P<w>five|ten|twenty[\s-]five|twenty|quarter|half|\d{{1,2}})(?:\sminutes)?\s(?P<way>past)\s(?P<h>{_HOUR})\b", re.I),
        re.compile(rf"\b(?:at|by|until|till|before|after|around|about|nearly|almost|was|from)\s(?:an?\s)?(?P<w>five|ten|twenty[\s-]five|twenty|quarter)"
                   rf"(?:\sminutes)?\s(?P<way>to)\s(?P<h>{_HOUR})\b(?!\s(?!and|on|in|the|that|when)[a-z])", re.I),
        re.compile(rf"\b(?P<w>\d{{1,2}}|{_TO_99})\sminutes?\s(?P<way>past|after|to|before)\s(?P<h>noon|midday|midnight|{_HOUR})\b", re.I),
        re.compile(r"\b(?P<w>half|quarter|five|ten|twenty)\s(?P<way>past)\s(?P<h>noon|midday|midnight)\b", re.I),
        re.compile(r"(?<![\d.,:])(?P<h>0\d|(?<=\bat )[12]\d|(?<=\bby )[12]\d)(?P<m>[0-5]\d)\s?(?:hours|hrs)\b", re.I),
        re.compile(r"\b(?P<zero>noon|midday|midnight)\b", re.I)),
    "ko": (re.compile(rf"(?<!\d)(?P<h>\d{{1,2}}|{'|'.join(('열한', '열두', '열', *_NATIVE))})\s?시(?!간|점|기|장|설|작|험|행|공|정|도|효)(?:\s?(?P<m>\d{{1,2}})\s?분|\s?(?P<half>반))?"),
           re.compile(r"(?P<zero>정오|자정)")),
    "both": (re.compile(r"(?<![\d:])(?P<h>\d{1,2}):(?P<m>\d\d)(?::\d\d)?(?![\d:])"),),
}
_AT_HOUR = re.compile(r"\b(?:at|by|until|till|before|after|around|from)\s$", re.I)
_N = rf"(?:{_FIG}|an?|{'|'.join((*_ONES, *_TENS))})"
_LENGTHS = {
    "en": tuple((big, small, re.compile(p, re.I)) for big, small, p in (
        ("year", "month", rf"\b(?P<a>{_N})\syears?,?\s(?:and\s)?(?P<b>{_N})\smonths?\b"),
        ("hour", "minute", rf"\b(?P<a>{_N})\s(?:hours?|hrs?),?\s(?:and\s)?(?P<b>{_N})\smin(?:ute)?s?\b"),
        ("minute", "second", rf"\b(?P<a>{_N})\smin(?:ute)?s?,?\s(?:and\s)?(?P<b>{_N})\ssec(?:ond)?s?\b"),
        *((u, "", rf"\b(?P<a>{_N})\sand\sa\shalf\s{u}s?\b|\b(?P<c>an?|one)\s{u}\sand\sa\shalf\b|\b(?P<half>half)\s(?:an?\s)?{u}\b") for u in ("year", "month", "week", "day", "hour")))),
    "ko": tuple((big, small, re.compile(p)) for big, small, p in (
        ("year", "month", r"(?<!\d)(?P<a>\d{1,2})\s?년\s?(?P<b>\d{1,2})\s?개월"), ("hour", "minute", rf"(?<!\d)(?P<a>\d{{1,2}}|{_NATIVE_FORM})\s?시간\s?(?P<b>\d{{1,2}})\s?분"),
        ("minute", "second", r"(?<!\d)(?P<a>\d{1,2})\s?분\s?(?P<b>\d{1,2})\s?초"),
        ("year", "", rf"(?P<a>\d{{1,2}}|{_NATIVE_FORM}|일)\s?년\s?반|(?P<half>반)\s?년"), ("month", "", rf"(?P<a>\d{{1,2}}|{_NATIVE_FORM})\s?(?:개월|달)\s?반|(?P<half>반)\s?달"),
        ("hour", "", rf"(?P<a>\d{{1,2}}|{_NATIVE_FORM})\s?시간\s?반|(?P<half>반)\s?시간"))),
}
_EN_SPANS = {"fortnight": (14, "day"), "decade": (10, "year")}
_EN_RATES = (("hourly", 1, "hour"), ("daily", 1, "day"), ("weekly", 1, "week"), ("monthly", 1, "month"),
             ("quarterly", 3, "month"), ("yearly|annual(?:ly)?|per annum", 1, "year"), ("half[\\s-]yearly|semi[\\s-]?annual(?:ly)?", 6, "month"),
             ("(?:bi|every other )week(?:ly)?", 2, "week"), ("every other day", 2, "day"), ("every other month", 2, "month"))
_KO_RATES = (("매일|날마다|일당", 1, "day"), ("매주|주마다", 1, "week"), ("매월|매달|달마다|월세", 1, "month"), ("매년|해마다|연간|(?<![가-힣])연(?=\\s?\\d)", 1, "year"),
             ("분기", 3, "month"), ("반기", 6, "month"), ("격주", 2, "week"), ("격일", 2, "day"), ("격월", 2, "month"))
_HALF_BIG = re.compile(rf"\b(?:(?P<part>half|quarter)\s(?:of\s)?an?|(?P<a>\d+|{_TO_99})\sand\sa\shalf)\s(?P<big>{'|'.join(_BIG)}|dozen)\b", re.I)
_AND_HALF = re.compile(rf"\b(\d+|{_TO_99})\sand\sa\shalf\b", re.I)
_HALF_OF = re.compile(r"\bhalf[\s-](?:an?\s)?(?=(?:kilo|lit(?:re|er)|met(?:re|er)|mile|ton|gram|pound)[a-z]*\b)", re.I)
_OUT_OF = re.compile(rf"\b(\d+|{_TO_99})\s(?:out\sof|in)(?:\severy)?\s(\d+|{_TO_99})\b", re.I)
_AND_HALF_KO = re.compile(rf"(?<![\d.가-힣])(\d+|{_NATIVE_FORM})\s?(배|개|장|잔|알|정|병|판|권|칸|바퀴|일|주)\s?반(?=[을를이의은는로가]?(?![가-힣]))")
_PARTS = {"half": 2, "halves": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5, "sixth": 6, "eighth": 8, "tenth": 10}
_DECADE = re.compile(r"(?<![\d.,])((?:\d\d)?\d0)(?:'?s\b|\s?년대)")
_SLASHED = re.compile(r"(?<![\d/.])(\d{1,2})/(\d{1,2})(?![\d/])")
_FRACTION = {
    "en": re.compile(rf"\b(?P<a>one|two|three|four|a)[\s-](?P<b>{'|'.join(_PARTS)})s?\b(?!\s(?:time|party|floor|person|day))", re.I),
    "ko": re.compile(rf"(?P<b>(?<!\d)\d+|(?<![일이삼사오육칠팔구십백])[이삼사오육칠팔구십백]+)\s?분의\s?(?P<a>{_FIG}|[일이삼사오육칠팔구])"),
}
# "5 to 7 million", "500~700만": the first number shares the size of the second.
_SHARED = {"en": re.compile(rf"\s?(?:-|~|to|and|or)\s?(?:{_FIG})[\s-]?(hundred|thousand|million|billion|trillion)\b", re.I),
           "ko": re.compile(rf"\s?(?:-|~|에서|내지|또는|과|와|,)\s?(?:{_FIG})\s?([십백천만억조])")}
_NAMED_DAY = re.compile(r"(?<![\d.·])(\d{1,2})·(\d{1,2})(?![\d.·])")  # "8·15"
_ID = re.compile(  # telephone, file and tracking numbers; "2018-2020" is two years
    r"(?<![A-Za-z0-9.,-])(?!(?:19|20)\d\d-(?:19|20)\d\d(?!\d))(?:\+?\(?\d+\)?(?:[-\s]\d+){2,}|\d{2,}-\d{4,}|\d{4,}-\d{2,})(?![A-Za-z0-9-])|(?<!\d)\d+(?:\.\d+){2,}")


def _simple(word: str) -> Decimal:
    """A small number in figures or one word."""
    word = word.casefold()
    if word[0].isdigit():
        return _figure(word)
    if word in ("a", "an"):
        return Decimal(1)
    if word in _ONES or word in _TENS:
        return Decimal(_ONES.get(word, _TENS.get(word, 0)))
    if re.search(r"[\s-]", word):
        return Decimal(_words_value(re.split(r"[\s-]", word)))
    for tens, n in _NATIVE_TENS.items():
        if word.startswith(tens):
            return Decimal(n + _NATIVE.get(word[len(tens):], 0))
    return Decimal(_NATIVE.get(word, _SINO.get(word, 0)))


def _clock(m: re.Match) -> Decimal:
    """Minutes on a clock of twelve hours: "15:30" and "3:30" are the same."""
    g = m.groupdict()
    if g.get("zero"):
        return Decimal(0)
    minutes = 0 if g["h"].casefold() in ("noon", "midday", "midnight") else _simple(g["h"]) % 12 * 60
    if g.get("way"):
        word = " ".join(re.split(r"[\s-]", g["w"].casefold()))
        apart = {"quarter": 15, "half": 30, "twenty five": 25}.get(word) or _simple(word)
        minutes += apart if g["way"].casefold() in ("past", "after") else -apart
    return (minutes + (30 if g.get("half") else int(g.get("m") or 0)) + 720) % 720


def plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_DASHES)


def read(text: str, korean: bool) -> tuple[list[Number], str]:
    """The numbers of ``text`` (as given by ``plain``) in its order, and the text without them."""
    taken, out = bytearray(len(text)), []
    lang = "ko" if korean else "en"

    def add(start, end, *meanings, sure=True, figures=True, written=None):
        taken[start:end] = b"x" * (end - start)
        out.append(Number(start, written or text[start:end].strip(), tuple(meanings), sure, figures))

    def free(pattern):
        return (m for m in pattern.finditer(text) if not any(taken[m.start():m.end()]))

    for pattern in (*_DATES["both"], *_DATES[lang]):
        for m in free(pattern):
            g = m.groupdict()
            if g.get("mon") and "d" not in g and "y" not in g and g["mon"] in ("May", "Mar") and not re.search(
                    r"\b(?:in|of|by|since|until|early|late|mid|and|from|to|last|next|this)[\s-]$", text[max(0, m.start() - 8):m.start()], re.I):
                continue  # "May I ask"
            month = _MONTHS[g["mon"][:3].casefold()] if g.get("mon") else g.get("m")
            for value, unit, name in ((g.get("y"), YEAR_NO, "y"), (month, MONTH_NO, ""), (g.get("d"), DAY_NO, "d")):
                if value:
                    year = unit == YEAR_NO and len(value) == 2
                    add(m.start(), m.end(), (Decimal(value) + (2000 if year else 0), unit), sure=bool(name) and not year,
                        written=m[name] if name else None)
    for m in free(_ANY_ORDER):
        a, b, y = m.groups()
        add(m.start(), m.end(), (Decimal(y), YEAR_NO), written=y)
        for part in (a, b):
            add(m.start(), m.end(), (Decimal(part), DAY_NO), (Decimal(part), MONTH_NO), sure=False, written=part)
    for pattern in (*_CLOCKS[lang], *_CLOCKS["both"]):
        for m in free(pattern):
            add(m.start(), m.end(), (_clock(m), CLOCK), figures=bool(re.search(r"\d", m[0])))
    for m in free(_NAMED_DAY):
        for part in m.groups():
            add(m.start(), m.end(), (Decimal(part), ""), sure=False, written=part)
    for m in free(_ID):
        add(m.start(), m.end(), (Decimal(re.sub(r"\D", "", m[0])), "id"))
    for big, small, pattern in _LENGTHS[lang]:
        for m in free(pattern):
            g = m.groupdict()
            value = _simple(g.get("a") or g.get("c") or "0") if not g.get("half") else Decimal(0)
            value += _simple(g["b"]) * HOURS[small] / HOURS[big] if small else Decimal("0.5")
            add(m.start(), m.end(), (value, big), figures=bool(re.search(r"\d", m[0])))
    if korean:
        _read_fractions(text, free, add, korean)
        _read_korean(text, free, add)
    else:
        _read_english(text, free, add)
    for m in free(_SLASHED):  # "2/3" is a share, or a day and month
        first, second = Decimal(m[1]), Decimal(m[2])
        if first and second and first <= 31 and second <= 31:
            add(m.start(), m.start(), (first / second * 100, "percent"), sure=False, written=m[0])
            for part in (first, second):
                add(m.start(), m.end(), (part, ""), (part, DAY_NO), (part, MONTH_NO), sure=False, written=str(part))
    for m in free(_DECADE):  # "80년대", "the 1980s"
        ten = Decimal(m[1][-2:])
        add(m.start(), m.end(), *((century + ten, YEAR_NO) for century in ((1900, 2000) if len(m[1]) == 2 else (int(m[1][:2]) * 100,))), sure=len(m[1]) == 4)
    for m in free(_FIGURES):
        value, unit = _figure(m[0]), unit_of(text, m.start(), m.end(), korean)
        meanings = with_unit(value, unit)
        if not unit and _AT_HOUR.search(text[max(0, m.start() - 8):m.start()]) and value < 24:
            meanings += (((int(value) % 12) * 60 + (value % 1) * 100, CLOCK),)
        if not unit and re.fullmatch(r"(?:19|20)\d\d", m[0]):
            meanings = ((value, YEAR_NO),)
        if shared := _SHARED[lang].match(text, m.end()):
            meanings += ((value * (_KOREAN_BIG[shared[1]] if korean else _BIG[shared[1].casefold()]), ""),)
        add(m.start(), m.end(), *meanings)
    rest = "".join(" " if used else c for c, used in zip(text, taken, strict=True))
    return sorted(out, key=lambda n: n.start), rest


def _read_fractions(text: str, free, add, korean: bool) -> None:
    for m in free(_FRACTION["ko" if korean else "en"]):
        whole = Decimal(_PARTS[m["b"].casefold()]) if not korean else _korean_value(m["b"])
        if whole:
            add(m.start(), m.end(), (_simple(m["a"]) / whole * 100, "percent"), figures=bool(re.search(r"\d", m[0])), sure=korean)


def _read_english(text: str, free, add) -> None:
    for m in free(_BIG_FIGURES):
        times = _BIG[m[2].casefold()] if m[2] else _SHORT_BIG[(m[3] or m[4]).casefold()]
        unit = unit_of(text, m.start(), m.end(), False)
        if m[4] and unit not in ("dollar", "won", "euro", "pound", "yen"):
            continue  # "30 m" is a length
        add(m.start(), m.end(), (_figure(m[1]) * times, unit))
    for m in free(re.compile(r"\b(?:" + "|".join(_EN_SPANS) + r")\b", re.I)):
        value, unit = _EN_SPANS[m[0].casefold()]
        add(m.start(), m.end(), (Decimal(value), unit), sure=False, figures=False)
    for m in free(re.compile(r"\b(?P<one>an?|per|each|every)\s(?P<u>year|month|week|day|hour|minute)\b", re.I)):
        add(m.start("one"), m.end(), (Decimal(1), m["u"].casefold()), sure=False, figures=False)
    for m in free(_NTH):  # "twenty-first"
        add(m.start(), m.end(), (Decimal(_TENS[m[1].casefold()] + _ORDINALS[m[2].casefold()]), ""), sure=False, figures=False)
    for word, value, unit in _EN_RATES:
        for m in free(re.compile(rf"\b(?:{word})\b", re.I)):
            add(m.start(), m.start(), (Decimal(value), unit), sure=False, figures=False, written=m[0])  # still a vague word too
    for m in free(_HALF_BIG):  # "half a million", "one and a half billion"
        value = {"half": Decimal("0.5"), "quarter": Decimal("0.25")}.get((m["part"] or "").casefold()) or _simple(m["a"]) + Decimal("0.5")
        times = 12 if m["big"].casefold() == "dozen" else _BIG[m["big"].casefold()]
        add(m.start(), m.end(), (value * times, unit_of(text, m.start(), m.end(), False)), figures=False)
    _read_fractions(text, free, add, False)
    for m in free(_HALF_OF):
        add(m.start(), m.end(), (Decimal("0.5"), unit_of(text, m.start(), m.end(), False)), figures=False)
    for m in free(_AND_HALF):
        add(m.start(), m.end(), (_simple(m[1]) + Decimal("0.5"), unit_of(text, m.start(), m.end(), False)), figures=False)
    for m in free(_OUT_OF):
        if whole := _simple(m[2]):  # also a share; the two numbers are still read by themselves
            add(m.start(), m.start(), (_simple(m[1]) / whole * 100, "percent"), sure=False, written=m[0])
    for m in free(_WORDS):
        words = [w for w in re.split(r"[\s-]+", m[0].casefold()) if w not in ("and", "a", "an")]
        loose = len(words) > 1 and all(w in _ONES for w in words)  # "nineteen ninety", "one two"
        value = Decimal(_words_value(words))
        add(m.start(), m.end(), (value, unit_of(text, m.start(), m.end(), False)), sure=value > 1 and not loose, figures=False)
    for m in free(re.compile(r"\b(?:" + "|".join(_ORDINALS) + r"|once|twice|both|couple|pair|double)\b", re.I)):
        add(m.start(), m.end(), (Decimal(_ORDINALS.get(m[0].casefold(), 1 if m[0].casefold() == "once" else 2)), ""), sure=False, figures=False)


def _read_korean(text: str, free, add) -> None:
    for m in free(re.compile("|".join(sorted(_SPANS, key=len, reverse=True)))):
        add(m.start(), m.end(), (Decimal(_SPANS[m[0]]), "day"), sure=False, figures=False)
    for word, value, unit in _KO_RATES:
        for m in free(re.compile(word)):
            add(m.start(), m.start(), (Decimal(value), unit), sure=False, figures=False, written=m[0])  # still a vague word too
    for m in free(_AND_HALF_KO):
        add(m.start(), m.end(), (_simple(m[1]) + Decimal("0.5"), {"일": "day", "주": "week", "배": "times"}.get(m[2], "")), figures=m[1].isdigit())
    for m in free(_ABOUT):
        add(m.start(), m.end(), (Decimal(0), ""), sure=False, figures=False)
    for m in free(re.compile(r"(?:제\s?)?(?<![\d.])(\d+(?:\.\d+)?)\s?조(?=\s?(?:제|\(|에|의|를|은|는|에서|,|\.|$))")):  # an article, not a trillion
        add(m.start(), m.end(), (Decimal(m[1]), "article"), written=m[1])
    for m in free(re.compile(r"(?<=인\s)(?:\d|[일이삼사오])\s?조(?![가-힣]?원)")):  # "2인 1조", a team
        add(m.start(), m.end(), (_simple(m[0][0]), ""), sure=False)
    for m in free(_TENTHS):
        add(m.start(), m.end(), (_simple(m[1]) * 10 + (_simple(m[2]) if m[2] else 0), "percent"), figures=bool(re.search(r"\d", m[0])))
    for m in free(_KOREAN):
        written = m[0].rstrip()
        end, figures = m.start() + len(written), bool(re.search(r"\d", written))
        if not re.search(r"[십백천만억조]", written) or written.endswith("여"):
            continue
        value, unit = _korean_value(written), unit_of(text, m.start(), end, True)
        if value is None or (not figures and (not unit and not re.match(r"\s?(?:명|개|건|주|부|대|장|톤|평)", text[end:end + 4]))):
            continue
        # "오만 원" is a number; a single "십" or "만" may be a word of its own.
        add(m.start(), end, *with_unit(value, unit), sure=figures or len(re.sub(r"\s", "", written)) > 1, figures=figures)
    for m in free(re.compile(r"(?<![가-힣])[일이삼사오육칠팔구](?=(?:\s?개월|\s?년|\s?주일?|\s?층|\s?회|\s?차|\s?명|일(?![가-힣]))(?![가-힣]{3}))")):
        add(m.start(), m.end(), *with_unit(Decimal(_SINO[m[0]]), unit_of(text, m.start(), m.end(), True)), sure=False, figures=False)
    for m in free(_NATIVE_WORD):
        value = _simple(m[1])
        add(m.start(), m.end(), (value, unit_of(text, m.start(), m.end(), True)), figures=False,
            sure=value > 1 and not re.match(r"\s?(?:번째|차|배)", text[m.end():m.end() + 4]))
