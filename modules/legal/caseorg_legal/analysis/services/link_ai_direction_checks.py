"""Checks on names, numbers and scope, where a small model is weakest. They only remove an answer, never give one."""

import re
from decimal import Decimal

from caseorg_core.ai.services import number_wording

from .language_switch import KOREAN

# Numbers ------------------------------------------------------------------------------------------------------------
_REFERENCE = re.compile(r"(?<![A-Za-z0-9-])([A-Z]{1,12})[- ]?(\d{2,}(?:-\d+)*)(?![A-Za-z0-9])")
_CURRENCIES = frozenset({"USD", "CAD", "EUR", "KRW", "GBP", "AUD", "JPY"})
_PLACE = re.compile(
    r"(?i)\b(?P<room>unit|suite|apt|apartment|room|lot)\s?#?(?P<after>\d+[a-z]?)\b"
    r"|\b(?P<street>\d+)\s+(?:[A-Z][a-z]+\s+){1,2}(?:street|st|avenue|ave|road|rd|drive|lane|way|court|crescent)\b"
    r"|(?P<korean>\d+)\s?(?P<kind>호|번지|동|층)(?![가-힣]*차)"
)
# One Korean number, larger units first: "3만 4천", "4천5백만", "1억 2,000만", "3만 5,000", "만 5천".
_COUNT = r"(?:\d[\d,]*(?:\.\d+)?|[일이삼사오육륙칠팔구])"
_BELOW_10000 = rf"(?=[\d일이삼사오육륙칠팔구십백천])(?:{_COUNT}?\s?천)?\s?(?:{_COUNT}?\s?백)?\s?(?:{_COUNT}?\s?십)?\s?{_COUNT}?"
_KOREAN_START = r"(?<![\d.,])(?<![가-힣](?=[가-힣]))(?=[\d일이삼사오육륙칠팔구십백천만])"
_KOREAN_NUMBER = rf"(?:{_BELOW_10000}\s?억\s?)?(?:(?:{_BELOW_10000})?\s?만\s?)?(?:{_BELOW_10000})?"
_EOK = rf"\d[\d,]*(?:\.\d+)?\s?억(?:\s?{_BELOW_10000}\s?만)?(?:\s?\d\s?천)?"  # "3억 2천", without 원
# "22만 원대" is 220,000 up to 229,999. Not "3만 원 대신", "대금", "대출", "대비".
_RANGE = (r"\s?대(?![가-힣]|\s?[십백천만억])|\s?대(?=에|의|로|는|를|였|라|까지|부터|쯤|정도|입니다|예요|이(?:었|다|며|고|에요|지|라)|인(?:데|지)"
          r"|(?:이|가|도|인|면)(?![가-힣]))")
_KOREAN_WON = (
    # The whole range is taken first, so that no part of it is read as an amount.
    rf"(?P<range>(?:{_KOREAN_START}(?:{_KOREAN_NUMBER}(?:\s?여)?\s?원|{_EOK})"
    rf"|₩\s?\d[\d,]*(?:\.\d+)?(?:\s?원)?)(?:{_RANGE}))"
    rf"|{_KOREAN_START}(?P<won>{_KOREAN_NUMBER})(?:\s?여)?\s?원(?!고|칙|본|래|심)"
    rf"|(?<![\d.,])(?P<eok>{_EOK})"
)
_MONEY = re.compile(
    _KOREAN_WON +
    rf"|(?:(?:CAD|USD|EUR|GBP|AUD|[$€£₩])\s?)(?P<sign>\d[\d,]*(?:\.\d+)?)(?![\d,.]*(?:\s?[십백천만억]|{_RANGE}))\s?(?P<k>k\b)?"
    r"|(?P<plain>\d[\d,]*(?:\.\d+)?)\s?(?:dollars|bucks|CAD|USD|EUR|pounds)\b"
    r"|\bthe (?P<bare>\d{2,}(?:,\d{3})*)\b(?!\s?(?:st|nd|rd|th)\b)", re.I,
)
_EOK_AND_THOUSANDS = re.compile(r"억\s?(\d)\s?천$")
_ESTIMATE = re.compile(r"(?<![가-힣])(?:약|대략|대략적으로|대충|최소|최대|적어도|많아야)\s*$")
_BOUND = re.compile(
    r"\s*(?:원\s*)?(?:[을를은는이가]\s*)?(?:이상(?!한|해|하|했)|이하|미만|초과|안팎|내외|가량|남짓|쯤|정도|넘는|넘게|에\s*가까)"
)


def _inexact_won(match: re.Match) -> bool:
    """A bound, estimate or price band supplies no exact value. Limit the qualifier to its own amount."""
    if match["range"]:
        return True
    if not (match["won"] or match["eok"] or match[0].startswith("₩")):
        return False
    text = match.string
    return bool("여" in match[0] or _ESTIMATE.search(text, max(0, match.start() - 20), match.start())
                or _BOUND.match(text, match.end()))


def references(text: str) -> set[str]:
    return {prefix + number for prefix, number in _REFERENCE.findall(text) if prefix not in _CURRENCIES}


def places(text: str) -> set[str]:
    """Units, rooms and house numbers, keeping the kind so that Unit 5 is never compared with 5 Elm Street."""
    return {f"{match['kind'] or (match['room'] or 'street').casefold()}:{match['after'] or match['street'] or match['korean']}"
            for match in _PLACE.finditer(text)}


def amounts(text: str) -> set[Decimal]:
    def number(written):
        return Decimal(written.replace(",", "").rstrip(".") or 0)

    found = set()
    for match in _MONEY.finditer(text):
        if _inexact_won(match):
            continue
        if match["sign"]:
            found.add(number(match["sign"]) * (1000 if match["k"] else 1))
        elif written := (match["won"] or match["eok"]):
            found |= _won(written.strip())
        elif match["bare"] and 1900 <= number(match["bare"]) <= 2100:
            continue
        else:
            found.add(number(match["plain"] or match["bare"]))
    return {value.normalize() for value in found}


def korean_amounts(text: str) -> list[tuple[int, int, set[Decimal]]]:
    """Retain the span of inexact amounts so the general number reader cannot use a fragment."""
    results = []
    for match in _MONEY.finditer(text):
        if _inexact_won(match):
            results.append((*match.span(), set()))
        elif written := match["won"] or match["eok"]:
            results.append((*match.span(), _won(written.strip())))
    return results


def _won(written: str) -> set[Decimal]:
    if not re.search(r"\d", written):  # "백만 원" in words is not compared, as before: often a round sum, "over a million"
        return set()
    if re.fullmatch(r"\d[\d,]*", written):
        return {Decimal(written.replace(",", ""))}
    values = {value for number in number_wording.read(f"{written}원", True)[0] for value, _ in number.meanings}
    if short := _EOK_AND_THOUSANDS.search(written):  # "3억 2천" is mostly said for 3억 2천만: either is accepted
        values |= {value + int(short[1]) * (10_000_000 - 1_000) for value in values}
    return values if len(values) == (2 if short else 1) else set()


# People -------------------------------------------------------------------------------------------------------------
_TITLES = frozenset("mr mrs ms miss mx dr prof cst sgt judge justice the and of".split())
_ENGLISH_SUBJECT = re.compile(r"(?:(?:Dr|Mr|Mrs|Ms|Cst)\.? )?[A-Z][\w'’&-]*(?: (?:of |the |and )?[A-Z][\w'’&-]*)*")
_KOREAN_SUBJECT = re.compile(r"^([가-힣A-Za-z0-9]+(?: [가-힣A-Za-z0-9]+)?)(?:은|는|이|가|께서)(?= )")
_KOREAN_NAMED_LAST = re.compile(r"(?:은|는) ([가-힣]{2,4}?)(?:이다|이었다|였다|입니다)\.?$")
_YOU = re.compile(r"(?i)\byou(?:'ve|'re|'d)?\b|귀하|귀사|귀측|당신|고객님|선생님께서|너는|네가|너가")


def _tokens(name: str) -> set[str]:
    words = {re.sub(r"['’]s?$", "", word.casefold()) for word in re.findall(r"[A-Za-z가-힣'’-]+", name)}
    return {word for word in words if len(word) > 1 and word not in _TITLES}


def subject(fact: str) -> str:
    """The person or company the fact starts with, or nothing when it starts with a role or a thing."""
    if KOREAN.search(fact):
        match = _KOREAN_NAMED_LAST.search(fact) or _KOREAN_SUBJECT.match(fact)
        return match[1] if match else ""
    match = _ENGLISH_SUBJECT.match(fact)
    return "" if match is None or match[0].split()[0] == "The" else match[0]


def _named(name: str, text: str) -> bool:
    if KOREAN.search(name):  # 성낙원 may be written in full or, among people who know each other, as 낙원.
        words = {word for word in name.split() if len(word) > 1}
        return any(word in text for word in words | {word[1:] for word in words if len(word) == 3})
    return any(re.search(rf"\b{re.escape(token)}(?:s|'s|’s)?\b", text.casefold()) for token in _tokens(name))


_CUSTOMER = re.compile(r"(?<![가-힣])([가-힣]{3})\s*(?:고객님|씨|님)")
_PERSON = re.compile(r"(?<![가-힣])([가-힣]{3})(?:이|가|은|는|에게|한테|을|를)(?![가-힣])")
_TIMING = re.compile(r"제때|기한|납부일|마감|늦|연체|넘기|넘긴|맞춰|맞추|까지|지연|정시")


def objection(fact: str, passage: str, writer: str) -> str:
    """Why this passage cannot be about this fact, or an empty string."""
    for reason, read in (("reference", references), ("place", places), ("amount", amounts)):
        wanted, told = read(fact), read(passage)
        if wanted and told and not wanted & told:
            return reason
    if re.search(r"제때|기한\s*내에?|정해진 시간에", fact) and not _TIMING.search(passage):
        return "timing"
    if re.search(r"\bon time\b", fact, re.I) and not re.search(
        r"\b(?:on time|in time|late|early|before|after|deadline|due|overdue|by|promptly|timely)\b", passage, re.I
    ):
        return "timing"
    # A polite salutation can name a different customer even if the shop matches.
    for customer in _CUSTOMER.findall(passage):
        if customer not in fact and any(
            sum(a != b for a, b in zip(customer, person)) == 1 for person in _PERSON.findall(fact)
        ):
            return "person"
    name = subject(fact)
    # Matching a family name alone cannot establish the author of an "I" statement.
    if name and name not in passage and not _YOU.search(passage):
        if re.fullmatch(r"[가-힣]{3}", name) and re.fullmatch(r"[가-힣]{3}", writer):
            if name != writer and name[1:] == writer[1:]:
                return "person"
        if re.match(r"^I(?:\b|['’])", passage) and len(_tokens(name)) == len(_tokens(writer)) == 2:
            if len(_tokens(name) & _tokens(writer)) == 1:
                return "person"
    if name and not _named(name, f"{writer} {passage}") and not _YOU.search(passage):
        return "person"  # Nobody says that the person in the fact had anything to do with it.
    return ""


# A count of usable items can leave others unaccounted for. Only check explicit totals.
_TOTAL = re.compile(
    r"(?<![가-힣])(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|\d+)\s*(?:대|개|척|곳)\s*(?:뿐|밖에|에 불과)"
    r"|\b(?:only|exactly|just)\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)\b", re.I
)
_OPERATING = re.compile(
    r"(?:가동|운행|작동|운영|사용)\s*(?:중|가능)|정상\s*(?:가동|운행|작동)"
    r"|\b(?:in (?:use|service|operation)|working|operational|functioning)\b", re.I
)
_UNIVERSAL = re.compile(
    r"모두|전부|전원|모든|전체|하나도|한\s*(?:권|건|명|대|개|장)도|\b(?:all|every|none|no|each)\b", re.I
)
# Only explicit subcategories. Never infer that a missing term by itself means a mismatch.
_SUBGROUPS = tuple((re.compile(group, re.I), re.compile(part, re.I)) for group, part in (
    (r"(?<![가-힣])(?:책|도서)(?!관)|\bbooks?\b", r"소설|교재|만화책|동화책|\b(?:novels?|textbooks?|comics?)\b"),
    (r"문서|서류|\bdocuments?\b", r"청구서|영수증|송장|\b(?:invoices?|receipts?)\b"),
    (r"직원|사원|\b(?:employees?|staff)\b", r"(?:비?정규직|계약직)\s*(?:직원|사원)?|\b(?:full|part)[ -]time\s+(?:employees?|staff)\b"),
    (r"심사위원|\bjudges?\b", r"심사위원장|\b(?:head|chief) judge\b"),
))


def narrower_scope(fact: str, passage: str) -> bool:
    """Withhold a possible support hint when the passage describes only part of the claimed set."""
    if _TOTAL.search(fact) and not _OPERATING.search(fact) and _OPERATING.search(passage):
        # A separate inventory count can accompany the operating count.
        if not re.search(r"보유 대수|총\s*(?:\d|한|두|세|네)|\bin total\b|\btotal of\b", passage, re.I):
            return True
    if not _UNIVERSAL.search(fact):
        return False
    for group, part in _SUBGROUPS:
        if not group.search(fact) or part.search(fact) or not part.search(passage):
            continue
        remainder = part.sub(" ", passage)
        if not group.search(remainder) or not _UNIVERSAL.search(remainder):
            return True
    return False
