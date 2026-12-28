"""Sources a draft may name that core does not know, such as cases and legislation: a module registers a reader.

A reader gets every link of the draft that is not a file of the case, at once, with the quotations beside each, and says
what each one is. ``None``: not a citation (an ordinary web link, an entry of a table of authorities). It must check for
itself what this person may open in this case, and read in bulk: a fixed number of queries whatever the number of links.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from caseorg_core.citations.quote_compare import Comparison, Words

OTHER_PLACE, PLACE_UNSURE = "other_page", "place_unsure"


@dataclass
class Reference:
    href: str
    text: str
    quotations: list[Words]


@dataclass
class Look:
    """What was found of one quotation. ``found`` is None when there is no text to compare it with."""

    found: Comparison | None
    problem: str = ""  # OTHER_PLACE: the words stand at ``place``, not where cited; PLACE_UNSURE: they are in the source
    place: str = ""
    scanned: bool = False


@dataclass
class Answer:
    kind: str
    label: str
    place: str = ""
    open_url: str | None = None
    opens: bool = True  # False: nothing of that number opens from this case
    notes: list[str] = field(default_factory=list)  # shown as they are
    look_at: bool = False  # one of the notes needs a person: "to check"
    item_id: int | None = None  # the case file that holds a copy of this source, only when this person may open it here
    looks: list[Look] = field(default_factory=list)  # one for each quotation asked about, in the same order


Reader = Callable[[object, object, list[Reference]], "list[Answer | None]"]
_READERS: dict[str, Reader] = {}


def register(name: str, reader: Reader) -> None:
    _READERS[name] = reader


def read(user, proceeding, references: list[Reference]) -> list[Answer | None]:
    out: list[Answer | None] = [None] * len(references)
    for reader in _READERS.values():
        if references:
            for i, answer in enumerate(reader(user, proceeding, references)):
                out[i] = out[i] or answer
    return out
