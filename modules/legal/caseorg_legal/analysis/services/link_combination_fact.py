"""What a selected fact says, split into the parts that passages must show between them."""

import re
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property

from caseorg_core.extraction.pdf import normalize_for_search

from . import link_combination_values as values
from .link_combination_words import (
    ASKED, CONCEPTS, COUNTS, GENERIC, KO_EMPTY, KO_ENDING, KO_PARTICLE, KO_VERB, NEGATED, SAID_AS_NOT, SURNAMES,
)

_SENTENCE = re.compile(r"(?<=[.!?。])\s+|\n+")
_WORD = re.compile(r"[a-z][a-z'-]+|[가-힣]+|\d+월|\d+")
# What a person did with a request, a claim or a message. The answer shows it, so it is not a word to look for.
_NO_ACT = re.compile(r"\b(?:refused|declined|rejected|turned down|denied|objected|opposed|disputed|said no)\b"
                     r"|거부|거절|부인(?:했|하)|반대했|않겠다고|못 ?하겠다고|안 된다고|어렵다고|없다고 (?:했|말|답)|사양했")
_YES_ACT = re.compile(
    r"\b(?:agreed|accepted|approved|allowed|let|permitted|consented|authori[sz]ed|confirmed|admitted|acknowledged|conceded|promised|undertook|settled on|committed"
    r"|apologi[sz]ed|gave (?:.{2,40} )?(?:permission|consent|approval)|said yes)\b"
    r"|동의|승낙|허락|허용|승인|수락|인정|시인|약속|합의|받아들|밝혔|확인해 ?(?:주었|줬)|(?:다고|라고) 확인|기로 (?:했|하였|약속|합의)|겠다고 (?:했|말|답|하였)|사과했|사과하였|(?:에|로) 정했")
_KNEW = re.compile(r"\b(?:knew|knowing|was aware|were aware|had notice)\b|알았다|알고 있었다|알고도|알면서")
_TOLD = re.compile(r"\b(?:(?:had been|was|were|been) (?:told|warned|informed|notified|advised))\b|통보받|안내받|경고받|(?:통보|안내|경고)를 받")
_SPOKE = re.compile(r"\b(?:(?<!been )(?<!was )(?:told|warned|informed|notified)|reported|complained|asked|requested|reminded|demanded)\b|알렸|알린|보고했|신고했|요청했|요구했|부탁했|항의했|독촉했|말했")
_SPEECH = re.compile("|".join(f"(?:{p.pattern})" for p in (_NO_ACT, _YES_ACT, _KNEW, _TOLD, _SPOKE)))
_NUMBERS = {word: n for n, word in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)}
_GAP = re.compile(r"\b(?P<n>\d+|a|one|two|three|four|five|six|seven) (?P<u>day|week)s?(?= (?:before|after)\b|$)"
                  r"|(?P<k>하루|이틀|사흘|나흘|일주일|(?<!\d)\d+일)(?= (?:뒤|후|전)|만에|$)", re.IGNORECASE)
_ENDINGS = r"[가-힣]*"


@dataclass(frozen=True)
class Turn:
    """One message, or one passage of a document, that the user may read."""

    thread: str
    order: int
    author: str
    on: date | None
    text: str
    source: object = field(default=None, compare=False, hash=False)
    reply_to: tuple | None = None  # ids this message answers; None when the source does not say
    ids: tuple = ()

    @cached_property
    def lowered(self) -> str:
        return normalize_for_search(self.text)


@dataclass(frozen=True)
class Need:
    kind: str  # concept, word, amount, identifier
    label: str
    value: object
    event: bool = False  # it happened or did not, so a denial does not count as saying it
    negated: bool = False

    @property
    def weight(self) -> float:
        """An action can be told in many ways, so its own word counts less than the name of a thing."""
        return 0.5 if self.kind == "word" and self.event else 1.0


def _negated(text: str, start: int, end: int) -> bool:
    """True for a "not" just before an English word or around a Korean verb."""
    before, after = text[max(0, start - 28):start], text[start:end + 5]
    before = re.split(r"[,;:]|\bbut\b", before)[-1]
    return bool(NEGATED.search(before) if re.search("[a-z]", text[start:end])
                else re.search(r"지 ?(?:않|못)|지는 않", after) or re.search(r"(?<![가-힣])(?:안|못) $", before))


def _find(need: Need, sentence: str):
    return (need.value or CONCEPTS[need.label][1]).finditer(sentence)


def hits(need: Need, turn: Turn) -> list[str]:
    """The sentences of a passage that say this part."""
    text = turn.lowered
    if need.kind == "amount":
        return [text] if values.says_amount(need.value, turn.text) else []
    if need.kind == "identifier":
        return [text] if need.value in values.identifiers(turn.text) else []
    # A Korean topic particle can look like a verb ending. An exact author
    # match still finds the thread, without applying a short stem to a name.
    if need.kind == "word" and re.fullmatch(r"[가-힣]{2,}", need.label):
        if need.label == turn.author.strip():
            return [text]
        if not need.event:
            return [text] if need.value.search(text) else []
    if need.kind == "word" and not need.event:
        return [text] if need.value.search(text) or need.value.search(normalize_for_search(turn.author)) else []
    found = []
    for sentence in _SENTENCE.split(text):
        for match in _find(need, sentence):
            if need.label in SAID_AS_NOT or _negated(sentence, *match.span()) == need.negated:
                found.append(sentence)
                break
        else:
            if need.label in ASKED and ASKED[need.label].search(sentence):
                found.append(sentence)
    return found


@dataclass(frozen=True)
class Fact:
    text: str
    people: tuple[str, ...]  # as the fact writes them
    needs: tuple[Need, ...]


_IRREGULAR = [set(words.split()) for words in (
    "give gave given giving", "take took taken taking", "write wrote written writing", "leave left leaving", "lose lost losing",
    "find found finding", "teach taught teaching", "build built building", "drive drove driven driving", "fall fell fallen falling",
    "throw threw thrown throwing", "wear wore worn wearing", "see saw seen seeing", "speak spoke spoken speaking",
    "choose chose chosen choosing", "begin began begun beginning", "lend lent lending", "spend spent spending", "win won winning",
    "steal stole stolen stealing", "hide hid hidden hiding", "tear tore torn tearing", "burn burnt burned burning")]


def _word_pattern(word: str):
    if re.search("[가-힣]", word):
        if len(word) == 1:  # A one-syllable noun is only itself with a particle or a space after it.
            return re.compile(rf"(?<![가-힣]){word}(?:[은는이가을를의에도로]|에서|까지)?(?![가-힣])")
        return re.compile(re.escape(word[:2]))
    family = next((words for words in _IRREGULAR if word in words), None)
    if family:
        return re.compile(rf"(?<!\w)(?:{'|'.join(sorted(family))})(?!\w)")
    short = re.sub(r"(?:ation|ment|ing|ed|es|s|e|y)$", "", word)
    stem = short if len(short) >= 4 else re.sub(r"(?:ed|s)$", "", word)
    stem = re.sub(r"([bdgmnprt])\1$", r"\1", stem) if len(stem) >= 5 else stem
    return re.compile(rf"(?<!\w){re.escape(stem)}\w{{0,6}}(?!\w)" if len(stem) >= 4 else rf"(?<!\w){re.escape(stem)}(?:s|ed|ing)?(?!\w)")


def _without(left: str, people) -> str:
    for name in sorted(people, key=len, reverse=True):
        left = re.sub(re.escape(normalize_for_search(name))
                      + r"(?:'s?)?(?:에게서|에게|한테|으로|에서|은|는|이|가|을|를|의|와|과)?(?![가-힣])", " ", left)
    return left


def _word_need(word: str, negated: bool) -> Need | None:
    if word in _NUMBERS:
        return Need("word", word, re.compile(rf"(?<!\w)(?:{word}|{_NUMBERS[word]})(?![\d.,]*\d)"))
    if word.isdigit():
        return Need("word", word, re.compile(rf"(?<!\d){word}(?!\d)"))
    if not re.search("[가-힣]", word):
        plain = re.sub(r"(?:'s|')$", "", word)
        if {word, plain} & GENERIC or len(plain) < 2:
            return None
        verb = bool(re.search(r"[a-z]{3}ed$", plain) or any(plain in words for words in _IRREGULAR))
        return Need("word", plain, _word_pattern(plain), verb, verb and negated)
    if re.fullmatch(r"\d+월", word):
        return Need("word", word, re.compile(rf"(?<!\d){word}"))
    plain = values.bare(word)
    if len(word) == 2 and word[1] in "을를은는이가":
        plain = word[0]
    if {word, plain, KO_PARTICLE.sub("", word)} & GENERIC or KO_EMPTY.match(word) or len(word) == 1:
        return None
    verb = bool(KO_VERB.search(word))
    if not verb:
        plain = KO_ENDING.sub("", plain) or plain
    if not verb and len(plain) == 3 and plain[0] in SURNAMES:
        return Need("word", plain, re.compile(plain))  # Perhaps a name, so all of it.
    return Need("word", plain, _word_pattern(plain), verb, verb and negated)


def _needs(text: str, people) -> tuple[Need, ...]:
    refs = values.identifiers(text)
    text = _GAP.sub(" ", text)
    left = _without(values.without_dates(text), people)
    money = values.amounts(text)
    needs = [Need("identifier", ref, ref) for ref in sorted(refs)] + [Need("amount", f"{v:,}", v) for v in sorted(money)]
    for ref in refs:
        left = re.sub(re.escape(ref.casefold()), " ", left)
    left = re.sub(rf"(?:{_SPEECH.pattern}){_ENDINGS}", " ", left)
    # "원을 냈다" below takes the 원 of an amount, so its number is remembered first.
    sums = [left[start:end].removesuffix("원").rstrip() for start, end, worth in values.korean_amounts(left) if worth]
    sums = [written for written in sums if re.search(r"[천백십]", written)]  # The line after COUNTS takes the others.
    for name, (written, _, _, event) in CONCEPTS.items():
        match = written.search(left)
        if match:
            needs.append(Need("concept", name, None, event, _negated(left, *match.span())))
            left = left[:match.start()] + " " + left[match.end():]
    for written in sums:
        left = re.sub(rf"(?<![\d.,]){re.escape(written)}(?![\d.,])(?: ?원\S*)?", " ", left)
    for written in COUNTS:
        left = left.replace(written, " ")
    left = re.sub(r"[$€£₩]?\d[\d,]*(?:\.\d+)?(?:억|만)? ?(?:\d[\d,]*만 ?)?원?\S*", lambda m: " " if values.amounts(m[0]) else m[0], left)
    for match in _WORD.finditer(left):
        need = _word_need(match[0], _negated(left, *match.span()))
        if need:
            needs.append(need)
    return tuple({(need.kind, need.label): need for need in needs}.values())


def _people(text: str, lowered: str) -> tuple[str, ...]:
    places = " ".join(values.identifiers(text)).casefold()
    named = {re.sub(r"^The ", "", name) for name in values.people(text) if not re.search("[가-힣]", name)}
    named = {name for name in named if " " in name and name.casefold() not in places}
    named = {name for name in named if not any(name != other and name in other for other in named)}
    return tuple(sorted(named, key=lambda name: lowered.index(normalize_for_search(name))))


def search_fact(text: str) -> Fact | None:
    """The parts of a fact to look for, with its people. None for a question or a very long text."""
    text = text.strip()
    if not 1 <= len(text) <= 300 or any(mark in text for mark in "?？\n"):
        return None
    lowered = normalize_for_search(text).rstrip(" .。")
    people = tuple(sorted({*_people(text, lowered), *(name for name in values.people(text) if name not in values.NOT_NAMES)}))
    named = [Need("word", name, re.compile(rf"(?<!\w){re.escape(normalize_for_search(name))}")) for name in people]
    needs = (*_needs(lowered, people), *named)
    return Fact(text, people, tuple({(need.kind, need.label): need for need in needs}.values())) if needs else None
