"""A pinpoint and the newest copy of its decision: does it still point there, and what a person can do when not.

Worked out on reading; nothing is stored about it. "Keep the old one" is the ordinary decision of Review citations,
so both places agree.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import carry as passage_carry
from caseorg_core.citations import ocr_review, review_usage
from caseorg_core.citations.anchor_match import Reading, compare
from caseorg_core.citations.services import AnchorError, Segment, create_text_anchor, current_run

from .carry import PARA, covering, numbers_of, open_to_all, same_number
from .cite import READ_AGAIN, quote_state, segments_of
from .decision_text import PIN_NUMBER, got_by_app, open_copy, reading_of
from .models import Authority, AuthorityPinpoint
from .paragraphs import READ
from .services import AuthorityError

CURRENT, OLDER, DIFFERS, BY_HAND = "current", "older_copy", "number_differs", "by_hand"
SAME_WORDS, SAME_NUMBER, SEVERAL, MISSING = "same_words", "same_number", "several", "missing"


def with_copy_states(detail: dict, authority: Authority, proceeding: Proceeding, user) -> dict:
    """Add ``copy_state`` to each pinpoint of ``services.authority_detail``. For the screen only, never for AI."""
    for row in detail["pinpoints"]:
        row["copy_state"] = "" if row["source_hidden"] else BY_HAND
    shown = {row["source"]["anchor_id"] for row in detail["pinpoints"] if row["source"]}
    item, versions = open_copy(authority, proceeding, user)
    # Whether "Check for a newer text" has something to compare with (research.decision_copy).
    detail["copy_fetched"] = bool(item) and item.proceeding_id in (None, proceeding.id) and got_by_app(proceeding, versions[0])
    if not shown:
        return detail
    run = current_run(versions[0]) if versions else None
    pins = {p.id: p for p in authority.pinpoints.filter(anchor_id__in=shown).select_related("anchor__version")}
    older = {p.anchor_id for p in pins.values() if versions and p.anchor.version.number < versions[0].number}
    settled = review_usage.settled_on(proceeding, older) if run else set()
    movable: dict[int, bool] = {}
    for row in detail["pinpoints"]:
        pin = pins.get(row["id"])
        if pin is None:
            continue
        row["copy_state"] = CURRENT
        if run is None:
            continue  # the new text is not ready: there is nothing to compare with yet
        if pin.anchor_id in older:
            old = pin.anchor.version
            if old.id not in movable:
                movable[old.id] = open_to_all(old, versions[0])
            row["copy_state"] = OLDER
            row["copy_version"] = versions[0].number
            row["copy_ask"] = movable[old.id] and (pin.anchor_id, versions[0].id) not in settled
        elif pin.kind == PARA and pin.anchor.run_id == run.id:
            numbers = numbers_of(covering(run, pin.anchor.segments))
            if numbers and not same_number(pin, numbers):
                row["copy_state"] = DIFFERS
    return detail


# ------------------------------------------------------------------ comparing


def _both(pin: AuthorityPinpoint, proceeding: Proceeding, user):
    _, versions = open_copy(pin.authority, proceeding, user)
    old = next((v for v in versions if pin.anchor and v.id == pin.anchor.version_id), None)
    if old is None:
        raise AuthorityError("This pinpoint has no passage you can open here.", 404)
    run = current_run(versions[0])
    if run is None or old.number >= versions[0].number:
        raise AuthorityError("This pinpoint already points to the newest copy.", 409)
    return old, versions[0], run


def _find(pin: AuthorityPinpoint, run) -> tuple[str, list[Segment], tuple[str, str] | None, str]:
    """(how it was found, where, its certain numbers, its words) in the newest copy."""
    match = compare(pin.anchor, Reading(run), lambda: Reading(pin.anchor.run))
    reading, _, blocks = reading_of(run)
    if match.follows:
        where = [{"page": s.page, "block_key": s.block, "start": s.start, "end": s.end} for s in match.segments]
        by_place = {b.page if b.page is not None else b.block_key: b.text for b in reversed(blocks.values())}
        text = "\n".join(by_place[s.page if s.page is not None else s.block][s.start:s.end] for s in match.segments)
        return SAME_WORDS, match.segments, numbers_of(covering(run, where)), text
    if pin.kind == PARA:
        at = {p.number: i for i, p in enumerate(reading.paragraphs) if p.state == READ}
        first, last = at.get(pin.start), at.get(pin.end or pin.start)
        if first is not None and last is not None and first <= last:
            spans = [s for p in reading.paragraphs[first:last + 1] for s in p.parts]
            segments = segments_of(spans, blocks)
            if segments:
                text = "\n".join(blocks[s.block].text[s.start:s.end] for s in spans)
                # Words that stand in several places are still the same words when the number is the same.
                same = "".join(text.split()) == "".join(pin.anchor.quote.split())
                return SAME_WORDS if same else SAME_NUMBER, segments, (pin.start, "" if pin.end == pin.start else pin.end), text
    return SEVERAL if match.candidates else MISSING, [], None, ""


def comparison(pin: AuthorityPinpoint, proceeding: Proceeding, user) -> dict:
    """Both passages, for a person to look at."""
    old, new, run = _both(pin, proceeding, user)
    found, segments, numbers, text = _find(pin, run)
    return {
        "pinpoint_id": pin.id, "anchor_id": pin.anchor_id, "run_id": run.id, "found": found,
        "can_move": bool(segments) and open_to_all(old, new),
        "old": {"label": old.evidence_item.label, "version": old.number, "page": pin.anchor.page_start, "text": pin.anchor.quote},
        "new": {"label": new.evidence_item.label, "version": new.number, "page": segments[0].page if segments else None,
                "text": text, "start": numbers[0] if numbers else "", "end": numbers[1] if numbers else ""},
        "quote_check": quote_state(pin.quote, text) if pin.quote and text else None,
    }


@transaction.atomic
def use_new(pin_id: int, proceeding: Proceeding, user, *, anchor_id: int, run_id: int, start: str = "", end: str = "") -> Authority:
    """Point the pinpoint at the newest copy, with the number printed there (typed by the person when it is unsure)."""
    pin = _locked(pin_id, anchor_id)
    old, new, run = _both(pin, proceeding, user)
    if run.id != run_id:
        raise AuthorityError(READ_AGAIN, 409)
    if not open_to_all(old, new):
        raise AuthorityError("Another case that uses this pinpoint cannot open the new copy, so it stays.", 409)
    found, segments, numbers, _ = _find(pin, run)
    if not segments:
        raise AuthorityError("This passage was not found in the new copy. Cite the right paragraph there instead.", 409)
    if pin.kind == PARA:
        if numbers is None:
            numbers = (start.strip(), "" if end.strip() == start.strip() else end.strip())
            if not all(PIN_NUMBER.fullmatch(n) for n in numbers if n) or not numbers[0]:
                raise AuthorityError("The app is not sure of the number in the new copy. Look at it and type the number.", 409)
        pin.start, pin.end = numbers
    try:
        before, pin.anchor = pin.anchor, create_text_anchor(version=new, segments=segments, user=user, run=run, reuse=True)
    except AnchorError as exc:
        raise AuthorityError(str(exc), exc.status) from exc
    if found != SAME_WORDS:
        pin.verified_on = None  # the words the person checked are not the words it points to now
    pin.save(update_fields=["anchor", "start", "end", "verified_on"])
    if not review_usage.mutable_by_anchor(proceeding, {before.id}):
        # Nothing here uses the old passage any more, so it need not be asked about again.
        audit.record(user, actions.CITATION_OCR_REVIEWED, target=before, proceeding=proceeding, detail={
            "anchor_id": before.id, "old_run_id": before.run_id, "target_run_id": run.id, "action": "reanchor",
            "target_version_id": new.id, "new_anchor_id": pin.anchor_id, "moved": {"authority_pinpoints": 1},
            **review_usage.stamps(before, run)})
    return pin.authority


def keep_old(pin_id: int, proceeding: Proceeding, user, *, anchor_id: int, run_id: int) -> Authority:
    """The person looked and leaves the pinpoint on the earlier copy; this case is not asked again for this version."""
    pin = AuthorityPinpoint.objects.select_related("authority__evidence_item", "anchor__version").get(id=pin_id)
    if pin.anchor_id != anchor_id:
        raise AuthorityError("This pinpoint was changed. Reload to see it.", 409)
    _, new, run = _both(pin, proceeding, user)
    if run.id != run_id:
        raise AuthorityError(READ_AGAIN, 409)
    if not pin.anchor.carries.filter(version=new).exists():
        passage_carry.forward(new, user)  # a passage cited before pinpoints were looked up in new copies
        pin.refresh_from_db()
        if pin.anchor_id != anchor_id:
            return pin.authority  # the same words under the same number: it has followed them
    try:
        ocr_review.resolve_citation(proceeding, new, anchor_id, actor=user, action="keep_original", run_id=run.id)
    except AnchorError as exc:
        raise AuthorityError(str(exc), exc.status) from exc
    return pin.authority


def _locked(pin_id: int, anchor_id: int) -> AuthorityPinpoint:
    pin = AuthorityPinpoint.objects.select_for_update(of=("self",)).select_related(
        "authority__evidence_item", "anchor__version", "anchor__run").get(id=pin_id)
    if pin.anchor_id != anchor_id:
        raise AuthorityError("This pinpoint was changed. Reload to see it.", 409)
    return pin
