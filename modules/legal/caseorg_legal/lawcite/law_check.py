"""Cases and legislation in the citation check of a draft (``caseorg_core.drafts.citation_readers``).

What a link points at and its warnings are those of the table of authorities. Quoted words are compared with:
- a section: its imported text;
- a case: its saved copy, at the paragraphs cited, when this person may open the copy in this case; else the words saved
  with the pinpoint, when a person typed them. Words of a copy that is not open here are never used or shown.
With none of these there is nothing to compare, and the check says so.
"""

from __future__ import annotations

from dataclasses import dataclass

from caseorg_core.citations.quote_compare import ABSENT, Comparison, Words, compare, read
from caseorg_core.citations.services import current_ready_runs
from caseorg_core.documents import scope
from caseorg_core.drafts.citation_readers import OTHER_PLACE, PLACE_UNSURE, Answer, Look, Reference
from caseorg_core.review import policy
from caseorg_legal.authorities.decision_text import pieces_of, readings_of
from caseorg_legal.authorities.models import AuthorityPinpoint
from caseorg_legal.authorities.paragraphs import READ

from . import formatter, links
from . import services as cite

NOTED_ONLY = {cite.W_UNOFFICIAL, cite.W_NO_CITATION}  # true for as long as the source is used; nothing to settle
MAX_COPY_CHARS = 5_000_000


@dataclass
class _Copy:
    """A decision's text by paragraph: the words before each printed number belong to the paragraph before it."""

    words: Words
    numbers: list[str]  # of each part of ``words``; empty where the app is not sure
    scanned: bool

    def place(self, found: Comparison) -> tuple[str, str]:
        """The numbers of the first and last paragraph of what was found."""
        first, last = (self.numbers[self.words.part_of(at)] for at in (found.start, max(found.start, found.end - 1)))
        return first, last

    def cited(self, pin: AuthorityPinpoint) -> list[int] | None:
        """The parts of the paragraphs cited; None when the app is not sure where they are."""
        if pin.kind != AuthorityPinpoint.Kind.PARA or pin.start not in self.numbers:
            return None
        a = self.numbers.index(pin.start)
        if not pin.end or pin.end == pin.start:
            return [a]
        return list(range(a, self.numbers.index(pin.end) + 1)) if pin.end in self.numbers[a:] else None


def read_law(user, proceeding, references: list[Reference]) -> list[Answer | None]:
    refs = [links.classify(r.href) for r in references]
    found = cite.resolve(proceeding, [ref for ref in refs if ref is not None and not ref.toa])
    copies, open_items = _copies(user, proceeding, [
        found.authority(ref) for ref, r in zip(refs, references, strict=True) if ref and r.quotations], found)
    warnings = _Warnings(proceeding, found)
    out: list[Answer | None] = []
    for r, ref in zip(references, refs, strict=True):
        if ref is None or ref.toa:
            out.append(None)
            continue
        target = found.target(ref)
        if target is None:
            out.append(Answer(ref.kind, r.text, opens=False, looks=[Look(None) for _ in r.quotations]))
        elif ref.kind == "case":
            out.append(_case(proceeding, r, target, found.pin(ref), warnings, copies, open_items))
        else:
            out.append(_legislation(proceeding, r, ref, target, warnings))
    return out


# ------------------------------------------------------------------ cases


def _case(proceeding, r: Reference, authority, saved, warnings, copies, open_items) -> Answer:
    pin = saved or cite.linked_paragraph(r.href)
    label = formatter.format_case(**cite._case_fields(authority), form="full")["text"]
    notes = warnings.case(authority, [saved] if saved else [])
    copy = copies.get(authority.evidence_item_id)
    return Answer(
        "case", label, place=formatter.pinpoint_words(pin.kind, pin.start, pin.end) if pin else "",
        open_url=cite.authority_url(proceeding.code, authority.id, saved.id if saved else None)
        + cite.paragraph_param(pin),
        notes=notes, look_at=_look_at(notes),
        item_id=authority.evidence_item_id if authority.evidence_item_id in open_items else None,
        looks=[_look(q, copy, pin) for q in r.quotations],
    )


def _look(quotation: Words, copy: _Copy | None, pin: AuthorityPinpoint | None) -> Look:
    typed = pin.quote if pin is not None and pin.id and pin.anchor_id is None else ""
    if typed and (saved := compare(quotation, typed)).matched:
        return Look(saved)
    if copy is None:
        return Look(None)
    everywhere = compare(quotation, copy.words)
    if pin is None:
        return Look(everywhere, scanned=copy.scanned)
    cited = copy.cited(pin)
    if cited is None:
        settled = everywhere.result == ABSENT or pin.verified_on  # not there at all, or a person looked it up
        return Look(everywhere, "" if settled else PLACE_UNSURE, scanned=copy.scanned)
    here = compare(quotation, [copy.words.part_text(i) for i in cited])
    if here.matched or not everywhere.matched:
        return Look(here if here.start >= 0 else everywhere, scanned=copy.scanned)
    first, last = copy.place(everywhere)
    if not first or not last:  # the words are there, in a paragraph whose number the app is not sure of
        return Look(everywhere, PLACE_UNSURE, scanned=copy.scanned)
    return Look(everywhere, OTHER_PLACE, formatter.pinpoint_words("para", first, last if last != first else ""),
                copy.scanned)


def _copies(user, proceeding, quoted: list, found) -> tuple[dict[int, _Copy], set[int]]:
    """({item id: text of the decision}, items that open here), for this person in this case."""
    wanted = {a.evidence_item_id for a in found.authorities.values()} - {None}
    if not wanted:
        return {}, set()
    newest: dict[int, tuple[int, int]] = {}
    for item, number, version in policy.readable_versions(
            user, proceeding, scope.all_visible_versions(proceeding).filter(evidence_item_id__in=wanted), policy.UI
    ).values_list("evidence_item_id", "number", "pk"):
        newest[item] = max((number, version), newest.get(item, (0, 0)))
    needed = {a.evidence_item_id for a in quoted if a is not None}
    versions = {version: item for item, (_, version) in newest.items() if item in needed}
    runs = dict(current_ready_runs(set(versions)).values_list("pk", "version_id")) if versions else {}
    out, left = {}, MAX_COPY_CHARS
    for run, (reading, ocr, blocks) in readings_of(runs).items():
        left -= sum(len(b.text) for b in blocks.values())
        if left >= 0:
            out[versions[runs[run]]] = _copy(reading, ocr, blocks)
    return out, set(newest)


def _copy(reading, ocr: bool, blocks) -> _Copy:
    pieces = pieces_of(reading, blocks)
    texts = ["\n".join(blocks[s.block].text[s.start:s.end] for s in p.parts) for p in pieces]
    return _Copy(read(texts), [p.number if p.state == READ else "" for p in pieces], ocr)


# ------------------------------------------------------------------ legislation


def _legislation(proceeding, r: Reference, ref, target, warnings) -> Answer:
    section = target if ref.section else None
    inst = section.instrument if section else target
    label = formatter.format_legislation(title=inst.title, citation=inst.citation)["text"]
    notes = warnings.legislation(inst, [section] if section else [])
    text = read(section.text) if section and section.text.strip() and r.quotations else None
    return Answer(
        "legislation", label,
        place=formatter.section_words([section.label], rule=formatter.is_rules(inst.title)) if section else "",
        open_url=cite.section_url(proceeding.code, section.id) if section else cite.instrument_url(
            proceeding.code, inst.id),
        notes=notes, look_at=_look_at(notes),
        looks=[Look(compare(q, text) if text is not None else None) for q in r.quotations],
    )


# ------------------------------------------------------------------ warnings


def _look_at(notes: list[str]) -> bool:
    return any(n not in NOTED_ONLY for n in notes)


class _Warnings:
    """The table's warnings, read once for all the references."""

    def __init__(self, proceeding, found):
        from caseorg_legal.research import treatment

        self.negative = treatment.summaries(list(found.authorities)) if found.authorities else {}
        self.changed = cite.changed_sections(proceeding, list(found.sections.values())) if found.sections else set()

    def case(self, authority, pins) -> list[str]:
        return cite.case_warnings(authority, pins, int((self.negative.get(authority.id) or {}).get("negative_count") or 0))

    def legislation(self, inst, sections) -> list[str]:
        return cite.section_warnings(None, sections, self.changed) + cite.instrument_warnings(inst)
