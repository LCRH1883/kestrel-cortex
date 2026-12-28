"""Read and score the synthetic evidence-search set in tests/fixtures/evidence-search. No Django, no database.

README.md in that folder explains the format. The labels say which documents answer a question; they were written with
the passages, before any search was run.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "evidence-search"
LANGUAGES = ("en", "ko")
HIDDEN = ("other-case", "sealed", "revoked", "trashed", "inbox")  # places a search in the case must never look
PLACES = ("case", "privileged", *HIDDEN)
CATEGORIES = ("phrase", "words", "name", "date", "date-other", "number", "misspelled", "paraphrase", "privileged", "none")
TOP = 10  # documents looked at per question: what a person sees without scrolling


class SetError(ValueError):
    """A line in a set file cannot be read."""


@dataclass(frozen=True)
class Document:
    id: str
    lang: str
    place: str
    text: str


@dataclass(frozen=True)
class Question:
    lang: str
    category: str
    text: str
    answers: frozenset[str]


def load(lang: str, folder: Path = ROOT) -> tuple[list[Document], list[Question]]:
    documents: dict[str, tuple[str, list[str]]] = {}
    questions, lines = [], None
    for number, line in enumerate((folder / f"set_{lang}.txt").read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("== "):
            name, _, place = line[3:].partition(" @")
            if name in documents or (place or "case") not in PLACES:
                raise SetError(f"set_{lang}.txt line {number}: repeated document or unknown place")
            lines = []
            documents[name] = (place or "case", lines)
        elif line.startswith("? "):
            lines = None
            parts = [p.strip() for p in line[2:].split("|")]
            if len(parts) != 3 or parts[0] not in CATEGORIES or not parts[1]:
                raise SetError(f"set_{lang}.txt line {number}: a question needs a known kind, words and answers")
            questions.append(Question(lang, parts[0], parts[1], frozenset(filter(None, (a.strip() for a in parts[2].split(","))))))
        elif not line.strip() or line.startswith("#"):
            lines = None
        elif lines is None:
            raise SetError(f"set_{lang}.txt line {number}: text outside a document")
        else:
            lines.append(line)
    found = [Document(name, lang, place, "\n".join(text)) for name, (place, text) in documents.items()]
    known = {d.id: d.place for d in found}
    for q in questions:
        wanted = "privileged" if q.category == "privileged" else "case"
        if any(known.get(a) != wanted for a in q.answers) or bool(q.answers) == (q.category == "none"):
            raise SetError(f"set_{lang}.txt: wrong answers for {q.text!r}")
    return found, questions


def everything(folder: Path = ROOT) -> tuple[list[Document], list[Question]]:
    """Both languages. Every answer is also copied, word for word, into each place a search must not look."""
    documents, questions = [], []
    for lang in LANGUAGES:
        found, asked = load(lang, folder)
        answers = {a for q in asked for a in q.answers}
        documents += found + [Document(f"{d.id}@{place}", lang, place, d.text)
                              for d in found if d.place == "case" and d.id in answers for place in HIDDEN]
        questions += asked
    # A date asked for in one language is also right in the same-numbered document of the other one.
    known = {d.id for d in documents}
    both = {a: {a, *(f"{lang}{a[2:]}" for lang in LANGUAGES)} & known for q in questions for a in q.answers}
    return documents, [replace(q, answers=frozenset().union(*(both[a] for a in q.answers)))
                       if q.category.startswith("date") else q for q in questions]


# ------------------------------------------------------------------ background documents

# Ordinary sentences that share everyday words with the set (roof, invoice, keys, camera), and none of its names,
# numbers or full dates. Years are 2024 and 2025; the set uses 2026.
FILLER = {
    "en": ("The {a} was discussed at the meeting on {d}, and the {b} was left for another day.",
           "Invoice {n} for the {a} was paid from the shared account.", "Please bring the {a} and the {b} to the office.",
           "The caretaker photographed the {a} next to the {b}.", "Nobody objected to the plan for the {a}.",
           "A contractor looked at the {a} on {d} and promised a report about the {b}.",
           "The bank confirmed the payment for the {a}.", "The {b} is stored behind the {a} in the garage."),
    "ko": ("{d} 회의에서 {a} 문제를 이야기했고 {b} 문제는 다음으로 미뤘습니다.", "{a} 비용 청구서 {n}번은 공동 계좌에서 냈습니다.",
           "{a}, {b} 자료를 사무실로 가져오세요.", "관리인이 {a} 옆의 {b} 사진을 찍었습니다.", "{a} 계획에 반대한 사람은 없었습니다.",
           "업체가 {d}에 {a} 상태를 보고 {b} 보고서를 약속했습니다.", "은행이 {a} 비용 입금을 확인했습니다.",
           "차고 안 {a} 뒤에 {b} 상자가 있습니다."),
}
THINGS = {
    "en": ("roof", "fence", "boiler", "pump", "keys", "camera", "scaffold", "carpet", "contract", "driveway", "wall", "gate",
           "piano", "window", "lift", "garden", "mailbox", "heater", "staircase", "parking space", "notice board", "ladder",
           "paint", "drain", "bicycle rack", "lamp", "door", "ceiling", "sink", "cupboard"),
    "ko": ("지붕", "울타리", "보일러", "펌프", "열쇠", "카메라", "비계", "카펫", "계약서", "진입로", "옹벽", "대문", "피아노", "창문",
           "승강기", "정원", "우편함", "난로", "계단", "주차장", "게시판", "사다리", "페인트", "배수구", "자전거 보관대", "전등",
           "현관문", "천장", "싱크대", "찬장"),
}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
RESERVED = {7734, 7743, 5521}
PAGES = 3


def page(rng: random.Random, lang: str, sentences: int = 6) -> str:
    out = []
    for _ in range(sentences):
        a, b = rng.sample(THINGS[lang], 2)
        day, month, year = rng.randint(1, 28), rng.randint(1, 12), rng.choice((2024, 2025))
        number = rng.randint(1000, 9999)
        out.append(rng.choice(FILLER[lang]).format(
            a=a, b=b, n=number if number not in RESERVED else 1000,
            d=f"{day} {MONTHS[month - 1]} {year}" if lang == "en" else f"{year}년 {month}월 {day}일"))
    return " ".join(out)


def pages(key: str, lang: str, passage: str = "") -> list[str]:
    """Three pages, always the same for the same key. A labelled passage stands in the middle of page 2."""
    rng = random.Random(f"search-{key}")
    out = [page(rng, lang) for _ in range(PAGES)]
    if passage:
        out[1] = "\n".join((page(rng, lang, 3), passage, page(rng, lang, 3)))
    return out


# ------------------------------------------------------------------ scoring


@dataclass
class Tally:
    questions: int = 0
    returned: int = 0
    right: int = 0
    expected: int = 0
    found: int = 0
    first: int = 0  # questions whose first document is a right one
    empty: int = 0  # questions that returned nothing
    misses: list[str] = field(default_factory=list)

    @property
    def precision(self):
        return self.right / self.returned if self.returned else None

    @property
    def recall(self):
        return self.found / self.expected if self.expected else None

    def as_dict(self) -> dict:
        return {"questions": self.questions, "precision": self.precision, "recall": self.recall,
                "first_right": self.first, "returned": self.returned, "right": self.right, "expected": self.expected,
                "found": self.found, "empty": self.empty}


def score(rows) -> dict[tuple[str, str], Tally]:
    """``rows`` are (question, document ids in order). Totals per (language, kind); only the first ten documents count."""
    out: dict[tuple[str, str], Tally] = defaultdict(Tally)
    for q, ids in rows:
        top = list(dict.fromkeys(ids))[:TOP]
        right = [i for i in top if i in q.answers]
        t = out[q.lang, q.category]
        t.questions += 1
        t.returned += len(top)
        t.right += len(right)
        t.expected += len(q.answers)
        t.found += len(right)
        t.first += bool(top and top[0] in q.answers)
        t.empty += not top
        if len(right) < len(q.answers) or (not q.answers and top):
            t.misses.append(q.text)
    return dict(out)


def percentile(values: list[float], share: float) -> float:
    """Nearest rank: the smallest measured value that at least ``share`` of the values do not exceed."""
    ordered = sorted(values)
    return ordered[max(0, -(-int(share * 100) * len(ordered) // 100) - 1)]
