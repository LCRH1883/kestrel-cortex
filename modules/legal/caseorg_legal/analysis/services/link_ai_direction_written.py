"""The local model compares a fact and a passage in a few written lines before it answers.

Reading off one letter alone, the model now and then gives a direction to a passage that settles nothing: about another
person, a first step, a plan. Made to write down what each side says and what is different, it notices. This takes a few
seconds, so it only runs in the worker and only for passages that would otherwise get a direction.
"""

from collections.abc import Callable
from datetime import date

from . import link_ai_direction_question as question
from .link_ai_direction_comparisons import FIRST, SECOND

UNTIL = "Answer:"
SYSTEM = question.SYSTEM.replace("When in doubt, answer N. Answer with one letter.", """Compare them part by part before you answer. Write four short lines:
Fact: who, what, which one, when.
Passage: what the writer states as done or not done, and who, which one, when.
Gap: what is different, missing, not yet done, guessed or heard from others, or "none".
Answer: S, C or N. If the gap leaves the fact open, answer N.""")


def messages(fact: str, passage: str, *, writer: str, document: str = "", on: date | None = None,
             layout: int = 0) -> list[dict]:
    chat = [{"role": "system", "content": SYSTEM}]
    for known, by, kind, day, text, wanted, told, gap, answer in (FIRST, SECOND)[layout]:
        chat += [{"role": "user", "content": question.pair(layout, known, text, by, kind, date.fromisoformat(day))},
                 {"role": "assistant", "content": f"Fact: {wanted}\nPassage: {told}\nGap: {gap}\n{UNTIL} {answer}"}]
    return [*chat, {"role": "user", "content": question.pair(layout, fact, passage, writer, document, on)}]


def gap(text: str) -> str | None:
    """What the model wrote as the difference. "none" when it saw none, None when it did not keep to the form."""
    found = question.decision_lines(text, "Gap")
    return found[0].rstrip(".").casefold() if found else None


def agrees(direction: str, fact: str, passage: str, *, write: Callable, gaps: int = 0, **context) -> bool:
    """True when both written comparisons reach the same direction, and no more than ``gaps`` of them name a gap."""
    letter = next(letter for letter, name in question.ANSWERS.items() if name == direction)
    for layout in question.LAYOUTS:
        text, likely = write(messages(fact, passage, layout=layout, **context), tuple(question.ANSWERS), until=UNTIL)
        difference = gap(text)
        if not difference or not question.valid_scores(likely, question.ANSWERS):
            return False
        gaps -= difference != "none"
        if question.sureness(likely, letter) <= 0 or gaps < 0:
            return False
    return True
