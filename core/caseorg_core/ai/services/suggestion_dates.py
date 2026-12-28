"""Whether the words of a file give a certain date: the reading behind the date checks of ``suggestion_checks``.

``compare`` never guesses. A warning must be right, so everything the app cannot work out makes the answer ``UNSURE``:
"tomorrow", "the last day of February", a day written in words, a scan with "2O24" in it, or a year that may or may
not belong to the day. The check then counts as not run. It never means that the date is there.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from . import date_wording
from .date_wording import Wording, Written
from .mention_candidates import MONTHS

GIVEN, UNSURE, NO_YEAR, TWO_WAYS, ABSENT = "given", "unsure", "no_year", "two_ways", "absent"

_ORDINALS = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
             "fifteenth sixteenth seventeenth eighteenth nineteenth twentieth").split()
_ORDINALS = (*_ORDINALS, *(f"twenty {word}" for word in _ORDINALS[:9]), "thirtieth", "thirty first")
_THREE = re.compile(r"(?=(?<!\d)(\d{1,4})\D{1,3}(\d{1,2})\D{1,3}(\d{1,4})(?!\d))")

# ---- words that name a day or a year without giving it

_WEEKDAY = (r"\b(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?s?\b|[월화수목금토일]요일|\([월화수목금토일]\)")
_ABOUT_A_DAY = re.compile(
    rf"{_WEEKDAY}|\b(?:to-?day|to-?night|to-?morrow|tmrw?|tomm?orrow|yesterday|overnight|weekend|fortnight|"
    r"(?:same|next|following|previous|very|other|that|this|preceding) (?:day|date|morning|afternoon|evening|night|week)|"
    r"(?:last|past) (?:night|week)|(?:the )?(?:day|night|week|morning) (?:after|before|of|prior)|(?:wk|week) of|"
    r"midnight|(?:date|day) (?:hereof|above|of this)|(?:above|first)[ -](?:written|mentioned) date|immediately)\b"
    r"|오늘|내일|모레|글피|어제|어저께|그제|그저께|당일|금일|명일|작일|익일|전날|전일|다음\s?날|이튿날|그날|같은\s?날|동일자?|"
    r"주말|이번\s?주|다음\s?주|지난\s?주|차주|금주|전주|상기\s?일자|위\s?날짜|자정|\bD\s?[-+]\s?\d", re.I)
_PART_OF_MONTH = re.compile(
    r"(?<!twenty[ -])(?<!thirty[ -])\b(?:end|close|beginning|start|middle|mid|early|late|last|final|first|second|third|fourth|penultimate|"
    r"(?:last|first|final|business|working) (?:business |working )?day)\b[\s-]*(?:of\b|in\b|part\b|half\b|week\b|day\b|"
    r"business\b|working\b|mon|tue|wed|thu|fri|sat|sun|month|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|…)|"
    r"\b(?:month|year)[ -]?end\b|\beom\b|\bmid-|말일|월말|월초|연말|연초|초순|중순|하순|상순|그믐|보름|초하루|첫날|마지막\s?날|"
    r"[월…]\s*(?:초|말|중)(?![가-힣]*[일년])|(?:첫|둘|셋|넷)째\s?주|마지막\s?주", re.I)
_ANOTHER_CALENDAR = re.compile(
    r"\b(?:easter|christmas|xmas|boxing day|new year'?s?|thanksgiving|hallowe'?en|valentine'?s?|good friday|"
    r"(?:labou?r|canada|victoria|family|remembrance|civic|independence|memorial|veterans|mother'?s|father'?s) (?:holi)?day|"
    r"holidays?|anniversary|birthday|lunar|solstice|ramadan|eid|passover|hanukkah|diwali)\b"
    r"|음력|설날|구정|신정|추석|한가위|크리스마스|성탄절|광복절|개천절|한글날|현충일|어린이날|어버이날|삼일절|단오|생일|기념일|단기|令和|平成", re.I)
_YEAR_WORDS = re.compile(
    r"\b(?:last|next|this|same|that|previous|following|past|prior|current|preceding|coming|each|every) (?:calendar )?year|"
    r"\byears? (?:ago|earlier|later|before|after)\b|\b(?:last|next|this|this past|past|coming) (?:spring|summer|fall|"
    r"autumn|winter|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|…)|\bannual|\bof the year"
    r"|올해|금년|내년|명년|작년|지난해|전년|재작년|후년|내후년|이듬해|다음\s?해|같은\s?해|그\s?해|동년|당해|익년|매년|해마다|[년연]\s?[전후뒤]", re.I)
_YEAR_IN_WORDS = re.compile(
    r"\b(?:two thousand|nineteen (?:hundred|[a-z]+ty)|twenty[ -](?:ten|eleven|twelve|[a-z]+teen|twenty|thirty))\b"
    r"|(?:이천|천구백)[가-힣\s]{0,8}년|[이일][공영구][가-힣]{2}\s?년", re.I)
_DAY_IN_KOREAN_WORDS = re.compile(r"[일이삼사오육유칠팔구시십]{1,3}\s?월\s*[일이삼사오육칠팔구십]{1,4}\s?일")
_NUMBERS = {word: n for n, word in enumerate(
    "a one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split())} | {
    "a": 1, "an": 1, "fifteen": 15, "twenty": 20, "thirty": 30, "sixty": 60, "ninety": 90,
    "하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "열흘": 10, "일주일": 7, "보름": 15}
_LENGTH = re.compile(
    r"(?:\b(?P<n>\d{1,3}|[a-z]+)(?:\s?\(\d+\))?[\s-]+(?:(?:clear|full|calendar|business|working|more)\s+)?"
    r"(?P<u>day|week|month|year)s?\b)|(?P<k>\d{1,3})\s?(?P<ku>일|주일?|개월|달|년)(?=\s?(?:간|이내|내|안|후|뒤|전|동안|만|째|지나|이상|경과))"
    r"|(?P<kw>하루|이틀|사흘|나흘|닷새|열흘|일주일|보름)", re.I)
_DAYS_IN = {"day": 1, "일": 1, "week": 7, "주": 7, "주일": 7, "month": 30.5, "개월": 30.5, "달": 30.5, "year": 365.25, "년": 365.25}
_UNTIL = re.compile(r"^(?:st|nd|rd|th|일|[\s.,]|\([^)]{1,5}\))*(?:-|~|to\b|until|till|through|thru|and ending|부터|에서)|부터|까지", re.I)

_SHORT_END = re.compile(r"\.?\s*(?:\([^)]{1,3}\))?\s*(?:-|~|부터)\s*(?:(?P<m>\d{1,2})\s?(?:[./]|월)\s?)?(?P<d>\d{1,2})(?!\d|[./-]\d)")

# ---- figures

_CLOCK = re.compile(r"\d{1,2}\s?(?::|h)\s?\d{2}(?::\d{2})?|\d{1,2}\s?[ap]\.?m\b\.?|\d{1,2}\s?시(?:\s?\d{1,2}\s?분)?", re.I)
_MONEY = re.compile(r"[$€£₩]\s?\d[\d,.]*|\d[\d,.]*\s?(?:원|달러|만|천|dollars|%)", re.I)
# A year on its own. One inside a number of a file, an amount or a date of figures is none.
_YEAR = re.compile(r"(?<![\w.,/#$€£₩'-])(?P<y>(?:19|20)\d\d)(?=\s?년|(?![\w/-]|[.,]\d))")
_A_NUMBER_OF = re.compile(
    r"(?:\b(?:no|nos|num|number|file|invoice|inv|order|po|ref|reference|claim|policy|account|acct|cheque|chq|ticket|unit|"
    r"suite|room|rm|apt|ext|extension|box|lot|id|serial|model|form|bill|receipt|registry|page|item|section|s)\b[\s.:#]*|"
    r"번호\s*:?\s*|제\s?|#\s?)$", re.I)
_YEAR_OF = re.compile(r"(?:\b(?:in|during|for|of|year|since|by|until|from|to|late|early|mid)|\n)[\s-]*$", re.I)
_MODEL_YEAR = re.compile(r"^\s?년\s?(?:식|형|산|제조|출고|모델)")
_SHORT_YEAR = re.compile(r"'\d\d(?!\d)|(?<!\d)\d\d\s?년(?!\s?(?:간|동안|전|후|뒤|차|째|이상|넘))")
_SCAN_FAULT = re.compile(
    r"(?<![A-Za-z0-9])(?=[0-9OolI|]*\d)(?=[0-9OolI|]*[OolI|])[0-9OolI|]{2,4}(?![A-Za-z0-9])"  # 2O24, l8
    r"|(?<![A-Za-z0-9])[12Zz][0Oo][0-9OolISsBZz]{2}(?![A-Za-z0-9])(?<!\d{4})"  # 202S
    r"|(?<!\d)(?:19|20) \d\d(?!\d)(?=\s*(?:년|[.,;)]|$))|(?<!\d)(?:19|20)\d \d(?!\d)"  # 20 24
    r"|(?<!\d)(?:19|20)\d?[?*_]+")
_FIGURES_APART = re.compile(r"(?<![\w.,/-])\d(?:\s{1,3}\d)+(?!\w)")
_DATE_BESIDE = re.compile(r"\s*(?:[년월일]|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))", re.I)
_LETTERS_APART = re.compile(r"(?<![^\W\d_])[^\W\d_](?:\s{1,3}[^\W\d_](?![^\W\d_])){2,}")
_MONTHS_APART = tuple(name for name in MONTHS if len(name) > 2)
_MONTH_FAULT = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z]*[01])[A-Za-z01]{3,9}(?![A-Za-z0-9])")
_KOREAN_SHORT = r"(?<![\w./-])(?<!\d )(?<!\d[./] )0?{m}\s?(?P<s>[/.])\s?0?{d}(?!\d|\s?[./]\s?\d)(?P<after>.{{0,6}})"
_LIKE_A_DAY = re.compile(r"^\.?\s?(?:\([월화수목금토일]\)|에|까지|부터|자|경|~|오전|오후|새벽|아침|저녁|밤|낮)|^\.")


def language(text: str) -> str:
    """The language a passage counts as: "ko" or "en"."""
    return "ko" if re.search("[가-힣]", text) else "en"


def _md(day: date) -> tuple[int, int]:
    return day.month, day.day


def _full(written: Written) -> date | None:
    """The day, when it was read in one way and with its year."""
    (year, month, day), *more = written.readings
    return date(year, month, day) if year and not more else None


def _spaced_out(text: str) -> bool:
    """"2 2  J u l y  2 0 2 1": letters or figures set apart, so that a date in them is not seen or only half read."""
    for m in _FIGURES_APART.finditer(text):
        if len(re.findall(r"\d", m[0])) > 2 or _DATE_BESIDE.match(text, m.end()) or re.search(
                r"(?:[년월]|[^\W\d_]{3}\.?)\s*$", text[max(0, m.start() - 6):m.start()]):
            return True
    return any(name in re.sub(r"\s", "", m[0]).casefold() for m in _LETTERS_APART.finditer(text) for name in _MONTHS_APART)


def _scan_fault(text: str) -> bool:
    """Letters among the figures, or figures in the name of a month: the computer misread this page."""
    if _SCAN_FAULT.search(text):
        return True
    return any(word[0].casefold().replace("0", "o").replace("1", one) in MONTHS
               for word in _MONTH_FAULT.finditer(text) for one in "li")


# ------------------------------------------------------------------ a day without its year


def _of_the_day(wanted: date, text: str, wording: Wording) -> str:
    """The words give the day and month. Do they give the year?"""
    candidates = [w.years for w in wording.days if w.readings[0][0] is not None]
    dated = {year for year, _ in wording.months}
    for choices in candidates:
        if len(choices) == 1:
            dated.update(choices)
    others, meant = set(), set()
    for m in _YEAR.finditer(wording.rest):
        before, after = wording.rest[max(0, m.start() - 30):m.start()], wording.rest[m.end():m.end() + 8]
        if _A_NUMBER_OF.search(before) or _MODEL_YEAR.search(after):
            continue
        (meant if re.match(r"\s?년", after) or not before.strip() or _YEAR_OF.search(before) else others).add(int(m["y"]))
    if _SHORT_YEAR.search(wording.rest) or _YEAR_IN_WORDS.search(text) or _scan_fault(text):
        return UNSURE
    if (candidates or dated or meant or others) and _YEAR_WORDS.search(text):
        return UNSURE  # "next year" counts from a date that may be this one
    if dated | meant == {wanted.year} and all(wanted.year in choices for choices in candidates):
        return GIVEN
    # "Letter of 20 December 2024: we reply by 10 January." The year follows from the letter; it is not simply missing.
    if candidates or dated or wanted.year in meant | others:
        return UNSURE
    # The year of something else ("the 2019 car", "the building opened in 2016"), unless it may be the year of the day.
    if any(abs(year - wanted.year) < 2 for year in meant | others) or _belongs(wording, meant, others):
        return UNSURE
    return NO_YEAR


def _belongs(wording: Wording, meant: set[int], others: set[int]) -> bool:
    """A year stands beside a day, heads a line, or was meant as a year in a sentence that also has a day."""
    if not meant | others:
        return False
    written = "|".join(map(str, meant | others))
    day = rf"(?:\W|{_WEEKDAY})*"
    if re.search(rf"…{day}\b(?:{written})\b(?!\s?년)|\b(?:{written})\b{day}…|"
                 rf"(?:^|\n)\W*(?:\w+\s+){{0,3}}(?:{written})\s*(?:년\s*(?:\w+\s*)?)?(?:[.:|\n-]|$)", wording.rest, re.I):
        return True
    written = "|".join(map(str, meant)) or "$^"
    return any("…" in part and re.search(written, part) for part in re.split(r"(?:(?<=[^\W\d]{3})|(?<=…))\.\s|\n", wording.rest))


# ------------------------------------------------------------------ is it really not there?


def _near(wanted: date, wording: Wording, days: int) -> bool:
    """A written day is this close, or there is none to count from."""
    full = []
    for w in wording.days:
        for year, month, day in w.readings:
            try:
                full.append(date(year or wanted.year, month, day))
            except ValueError:
                return True
    return not full or any(abs(wanted - f) <= timedelta(days) for f in full)


def _may_be_counted(wanted: date, text: str, wording: Wording) -> bool:
    """"Within 30 days of March 1, 2024" can be this day."""
    apart = {abs((wanted - f).days) for f in map(_full, wording.days) if f}
    all_full = bool(apart) and all(map(_full, wording.days))
    for m in _LENGTH.finditer(text):
        word = (m["n"] or m["k"] or m["kw"]).casefold()
        n = int(word) if word.isdigit() else _NUMBERS.get(word)
        if n is None:
            if word in ("few", "several", "some", "many", "following", "couple", "of"):
                n = 14
            else:
                continue
        span = n * _DAYS_IN[(m["u"] or m["ku"] or "day").casefold()]
        # A week more: counting can leave out weekends or start a day later.
        if not all_full or any(span * 0.9 - 1 <= days <= span * 1.4 + 4 for days in apart):
            return True
    return False


def _in_a_range(wanted: date, text: str, wording: Wording) -> bool:
    """"June 3, 2024 to June 7, 2024", "2024. 6. 3. ~ 6. 7.", "6월 3일~7일": the days between are not written."""
    for w in wording.days:
        if m := _SHORT_END.match(text, w.end):
            for year, month, day in w.readings:
                last = (int(m["m"] or month), int(m["d"]))
                if (year or wanted.year) == wanted.year and (month, day) <= _md(wanted) <= last:
                    return True
    for first, last in zip(wording.days, wording.days[1:], strict=False):
        if last.start - first.end > 40 or not (
                _UNTIL.search(text[first.end:last.start])
                or text[max(0, first.start - 12):first.start].casefold().rstrip().endswith("between")):
            continue
        # Pair compatible centuries before comparing a range. Two dates in
        # '24 do not span a hundred years, but Dec '99 can precede Jan '00.
        pairs = [(a, b) for a in first.years or {wanted.year} for b in last.years or {wanted.year}]
        gap = min(abs(a - b) for a, b in pairs)
        for start, end in pairs:
            if abs(start - end) != gap:
                continue
            a = (start, *first.readings[0][1:])
            b = (end, *last.readings[-1][1:])
            if a <= (wanted.year, *_md(wanted)) <= b or a > b:
                return True
    return False


def _perhaps_there(wanted: date, text: str, wording: Wording) -> bool:
    """The day may be there in words or figures the app cannot read. Looks only at what was not read."""
    rest = _MONEY.sub(" ", _CLOCK.sub(" ", wording.rest))
    if wording.impossible or _scan_fault(text) or _ANOTHER_CALENDAR.search(text):
        return True
    if _DAY_IN_KOREAN_WORDS.search(rest) or _YEAR_IN_WORDS.search(rest):
        return True
    if f"{wanted:%Y%m%d}" in rest or re.search(rf"(?<!\d){wanted:%y%m%d}(?!\d)", rest):
        return True
    months = {month for w in wording.days for _, month, _ in w.readings} | {month for _, month in wording.months}
    # "the 5th", "5일": a day whose month stands elsewhere, or nowhere.
    if re.search(rf"(?<!\d)0?{wanted.day}(?:st|nd|rd|th|er|\s?일)(?![a-z])", rest, re.I):
        return True
    named = wanted.month in months or re.search(rf"\b{wanted:%b}|(?<!\d)0?{wanted.month}\s?월", rest, re.I)
    if named and re.search(rf"(?<![\d.,/-])0?{wanted.day}(?![\d%]|[,.]\d)|[-/]0?{wanted.day}(?!\d)", rest):
        return True
    words = " ".join(re.findall(r"[a-z…]+", rest.casefold()))
    spelled = rf"(?<!twenty )(?<!thirty )\b{_ORDINALS[wanted.day - 1]}"
    month = f"{wanted:%B}".casefold()
    if re.search(rf"{spelled} (?:day )?(?:of )?(?:{month}|…|the month|(?:this|next|last|each|every|that) month)"
                 rf"|\b{month} (?:the )?{spelled}\b", words):
        return True
    if re.search(rf"\b(?:on|by|until|before|after) the {spelled}\b", words):
        return True
    # "4 giugno 2024", "Y: 2024 M: 06 D: 04": the day close to the year, with something between that was not read.
    if re.search(rf"(?<!\d)0?{wanted.day}(?!\d)[^\d…]{{1,14}}{wanted.year}(?!\d)|"
                 rf"(?<!\d){wanted.year}(?!\d)[^…]{{1,14}}(?<!\d)0?{wanted.day}(?!\d)", rest):
        return True
    years = {wanted.year, wanted.year % 100}
    if any(sorted(map(int, part)) == sorted((year, *_md(wanted))) for part in _THREE.findall(rest) for year in years):
        return True
    if any(sorted(map(int, part)) == sorted(_md(wanted))
           for part in re.findall(r"(?<!\d)(\d{1,2})\s?[/.]\s?(\d{1,2})(?!\d)", rest)):
        return True
    part = _PART_OF_MONTH.search(text)
    if part and (not (wording.days or wording.months) or wanted.month in months or re.search(r"month|월말|월초|말일", text, re.I)):
        return True
    # A weekday beside a written day belongs to it. Any other one is a day of its own.
    if _ABOUT_A_DAY.search(re.sub(rf"(?:{_WEEKDAY})[\s,.]*(?:the\s+)?…|…[\s,.]*(?:{_WEEKDAY})", " ", rest, flags=re.I)) and _near(wanted, wording, 14):
        return True
    if _YEAR_WORDS.search(text) and any(_md(wanted) == (m, d) for w in wording.days for _, m, d in w.readings):
        return True
    return _may_be_counted(wanted, text, wording) or _in_a_range(wanted, text, wording)


# ------------------------------------------------------------------ the answer


def compare(wanted: date, text: str) -> tuple[str, dict]:
    """What the words say about ``wanted``, with the values for the sentence."""
    original, text = text, date_wording.plain(text)
    korean = language(text) == "ko"
    wording = date_wording.read(text, wanted, korean)
    # Check the proposed day against compatible readings only. A short year can
    # match that day without establishing the century for any other date.
    this = (wanted.year, *_md(wanted))
    matching = [(w, [r for r in w.readings if r[0] == wanted.year]) for w in wording.days if this in w.readings]
    if any(w.sure and len(options) == 1 for w, options in matching):
        return GIVEN, {}
    if _spaced_out(text):
        return UNSURE, {}
    if matching:
        one, options = matching[0]
        if not one.sure or len(options) != 2 or _order_known(one, wanted.year, text, wording):
            return UNSURE, {}
        first, second = (date(*reading).isoformat() for reading in options)
        return TWO_WAYS, {"written": original[one.start:one.end], "first": first, "second": second}
    if not 1900 <= wanted.year <= 2099 and any(
        len(w.years) > 1 and any(y % 100 == wanted.year % 100 and (m, d) == _md(wanted)
                                for y, m, d in w.readings) for w in wording.days
    ):
        return UNSURE, {}
    if any(not w.sure and _md(wanted) == (m, d) for w in wording.days for _, m, d in w.readings):
        return UNSURE, {}
    without_year = [w for w in wording.days if (None, *_md(wanted)) in w.readings]
    if without_year:
        if all(_more_figures(text[w.end:w.end + 20]) for w in without_year):
            return UNSURE, {}
        return _of_the_day(wanted, text, wording), {}
    if korean:
        short = [m for m in re.finditer(_KOREAN_SHORT.format(m=wanted.month, d=wanted.day), wording.rest)]
        if short:
            says = _of_the_day(wanted, text, wording)
            clear = any(_LIKE_A_DAY.search(m["after"]) for m in short)
            return (says if says != NO_YEAR or clear else UNSURE), {}
    # Another year in figures the app reads in one way only when Korean: elsewhere "24-03-05" may start with the year.
    if any(w.figures and (len(w.readings) > 1 or not korean) and _year_first(wanted, text[w.start:w.end])
           for w in wording.days):
        return UNSURE, {}
    return (UNSURE if _perhaps_there(wanted, text, wording) else ABSENT), {}


def _more_figures(after: str) -> bool:
    """"Mar 17, 23" or "Mar 17 23": perhaps a year."""
    return bool(re.match(r"(?:st|nd|rd|th)?[\s,]*\d\d(?![\d:]|\s?(?:[ap]\.?m|h\b|시))", after, re.I))


def _year_first(wanted: date, written: str) -> bool:
    return re.findall(r"\d+", written)[0] == f"{wanted:%y}" and list(map(int, re.findall(r"\d+", written))) == [
        wanted.year % 100, wanted.month, wanted.day]


def _order_known(one: Written, year: int, text: str, wording: Wording) -> bool:
    """Something else shows which way round it is: the text says so, another date can be read one way only, a weekday
    stands beside it, or one of its readings is also written out, with or without its year."""
    if date_wording.stated_order(text) or any(w.order for w in wording.days):
        return True
    if any(m.start() < one.end + 12 and one.start - 12 < m.end() for m in re.finditer(_WEEKDAY, text, re.I)):
        return True
    for w in wording.days:
        if w is one or (w.years and year not in w.years):
            continue
        days = {r[1:] for r in w.readings}
        if len(days) == 1 and any(r[1:] in days for r in one.readings):
            return True
    return False
