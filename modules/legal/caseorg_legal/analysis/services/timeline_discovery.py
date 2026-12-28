"""Discover reviewable dates in the current, permitted reading of a source."""

import re
from hashlib import sha256
from itertools import chain, islice
from uuid import UUID

from django.db import transaction
from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.services import visible_events
from caseorg_core.chats.models import ChatMessage
from caseorg_core.citations.services import Segment, create_text_anchor, current_run_ids, verify_anchor
from caseorg_core.correspondence.models import EmailMessage
from caseorg_core.documents.models import Acquisition, DocumentVersion, UseGrant
from caseorg_core.documents.scope import all_visible_versions, approved_grants
from caseorg_core.platform.document_intelligence import Feature, enabled
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from ..models import GraphSuggestion
from . import (
    link_copy_selection,
    timeline_language,
    timeline_layout_source,
    timeline_missed,
    timeline_notes,
    timeline_relative,
    timeline_sheets,
    timeline_states,
)
from .common import AnalysisError
from .evidence_matching import _blocks, _references
from .timeline_dates import (
    PASSAGE_LIMIT,
    clauses as _clauses,
    dates_in,
    iso_date as _iso_date,
    qualify as _qualify,
    split_sentences as _split_sentences,
)
from .timeline_more_dates import written as _dates_in
from .timeline_passages import (
    MENTION,
    NON_OCCURRENCE,
    PROMISE,
    RELATIVE,
    STATED,
    Earlier,
    dated_line,
    document_date_header,
    next_clause,
    passages as _passages,
    relative_line,
)

RULE = "source-reported-date-v1"
BLOCK_LIMIT = 25
CANDIDATE_LIMIT = 25


def _event_words(passage):
    passage = passage.removeprefix("Source mentions a date: ")
    dates = _dates_in(passage)
    if len(dates) == 1:
        start, end, _ = dates[0]
        prefix = re.sub(r"\b(?:on|in|about|around|before|after|since|during)\s*$", "", passage[:start], flags=re.I)
        passage = prefix + " " + re.sub(r"^\s*(?:일자로|일자|경에|경|에)(?![가-힣])", "", passage[end:])
    elif not dates:
        passage = timeline_relative.strip_wording(passage)
    return " ".join(re.findall(r"\w+", passage.casefold()))


def event_candidates(events, passage):
    """Find exact action wording among permitted event records."""
    key = _event_words(passage)
    return [event for event in events if _event_words(event.description) == key] if len(key.split()) >= 3 else []


def possible_event_candidates(events, passage):
    """Suggest related reviewed events without treating a shared identifier as proof."""
    exact = event_candidates(events, passage)
    references = _references(passage)
    if exact or len(references) != 1 or NON_OCCURRENCE.search(passage):
        return exact
    tokens = set(_event_words(passage).split()) - {"a", "an", "the", "was", "were", "and", "of", "to"}
    matches = []
    for event in events:
        if _references(event.description) != references or NON_OCCURRENCE.search(event.description):
            continue
        other = set(_event_words(event.description).split()) - {"a", "an", "the", "was", "were", "and", "of", "to"}
        shared = len(tokens & other)
        # A reference plus most action wording is a review lead, not an automatic attachment.
        if shared >= 3 and shared / len(tokens | other) >= .65:
            matches.append((shared / len(tokens | other), event))
    return [event for _, event in sorted(matches, key=lambda pair: (-pair[0], pair[1].pk))]


def _order_pair(events, passage):
    order = timeline_language.ORDER.fullmatch(passage) or timeline_language.KO_ORDER.fullmatch(passage)
    if not order or NON_OCCURRENCE.search(passage) or _dates_in(passage):
        return None
    if timeline_language.DEICTIC.search(passage) or timeline_language.ANAPHORIC.search(passage):
        return None
    first, second = (event_candidates(events, order[side]) for side in ("first", "second"))
    if len(first) == len(second) == 1 and first[0].pk != second[0].pk:
        op = order["operator"].lower()
        return (first[0], second[0]) if op in ("before", "이전에", "전에") else (second[0], first[0])
    return None


def _extra_candidates(events, block, text, email_body, reported, anchor, earlier):
    """Order statements and relative dates. ``anchor``: (page, block key, start, end, date) of the document's own date."""
    previous = None
    written_on = (reported[2] if reported else anchor[4] if anchor else {}).get("date_start")
    message = reported[:2] if reported and email_body is not None else anchor[:4] if anchor and not reported else None
    page, key = block.page, None if block.page is not None else block.block_key
    for start, end, line in timeline_notes.joined(_clauses(text), text):
        if email_body is not None and line not in email_body:
            previous = None
            continue
        if pair := _order_pair(events, line):
            first, second = (uuid_for(event) for event in pair)
            if first and second:
                yield start, end, {"from_event": f"event:{first}", "to_event": f"event:{second}",
                                   "relation_type": "precedes"}, f"Source reports order: {line}"
        if _dates_in(line):
            previous, dated = None, list(dated_line(line, written_on))
            rows = [value for value, label in dated if (label.startswith(f"{MENTION}:") or timeline_missed.split(label))
                    and value["precision"] == "day" and not value.get("date_qualifier")]
            for value in rows:
                earlier.add(value["date_start"], line, (page, key, start, end), block.pk)
            if len(rows) == 1:
                previous = (start, end, rows[0]["date_start"])
            if any(not label.startswith(f"{STATED}:") for _, label in dated):
                if previous and len(dated) == 1:
                    for value, description in next_clause(line, previous[2]):
                        earlier.relative.add(value["date_start"])
                        yield start, end, {**value, "_context": (page, key, start, end)}, description
                continue
            # "I emailed you yesterday about the October 3 trip": the written date is not the event's.
            basis = None
        else:
            dated, basis = None, previous
        for value, description, context in relative_line(
            line, previous=basis, earlier=earlier, block=block.pk, written_on=written_on,
        ):
            if dated is not None and not description.startswith(f"{RELATIVE}:") and not timeline_states.kind_of(description):
                continue
            context = message if context == "message" else context
            if value["precision"] == "day" and not value.get("date_end"):
                earlier.relative.add(value["date_start"])
            yield start, end, {**value, **({"_context": context} if context else {})}, description
        previous = None


def _message_date(proceeding, reading, email):
    """The sent date on the first pages of an email, for the pages that do not repeat it."""
    for block in _searchable(proceeding, reading).order_by("order")[:2]:
        if (found := _metadata(block, email)) and found[2]["precision"] == "day":
            return block.page, None, *found[:3]
    return None


def _metadata(block, email):
    text = block.text.strip()
    if not text:
        return None
    if block.page is not None and email:
        written = email.sent_at_raw
        if written and len(written) <= 200 and written in block.text and email.sent_at_reported:
            parsed = _iso_date(email.sent_at_reported, written, known_offset=email.tz_offset_minutes is not None)
            if parsed:
                start = block.text.index(written)
                return start, start + len(written), parsed, "Email sender reports sending the message"
    if block.block_type == "chat_message":
        message = getattr(block, "chat_message", None)
        if message and message.tz_status == ChatMessage.TzStatus.OK and message.sent_local and message.sent_raw:
            parsed = _iso_date(message.sent_local, message.sent_raw, known_offset=False)
            if parsed:
                start = len(block.text) - len(block.text.lstrip())
                return start, min(start + len(text), start + PASSAGE_LIMIT), parsed, "Chat export records a message"
    return None


def _eligible(user, proceeding, reading, *, lock=False, current=True):
    version = reading.version
    if proceeding.trashed_at or version.evidence_item.area or not enabled(Feature.EVIDENCE_LINKING):
        return None
    latest = link_copy_selection.eligible_versions(proceeding).filter(evidence_item_id=version.evidence_item_id)
    if current and latest.values_list("pk", flat=True).first() != version.pk:
        return None
    if current and current_run_ids([version.pk]).get(version.pk) != reading.pk:
        return None
    copies = link_copy_selection.eligible_copies(user, proceeding, version)
    if len(copies) != 1:
        return None
    copy, = copies
    if lock and not approved_grants(proceeding).filter(
        acquisition=copy, purpose=UseGrant.Purpose.LITIGATION,
    ).select_for_update(of=("self",)).first():
        return None
    return copy


def _searchable(proceeding, reading):
    if reading.version.kind == DocumentVersion.Kind.EMAIL:
        return _blocks(proceeding, reading).filter(page__isnull=False)
    if timeline_sheets.is_spreadsheet(reading.version):
        return _blocks(proceeding, reading).filter(block_type="sheet_row", page__isnull=True).exclude(
            block_key="",
        ).exclude(search_text="")
    return _blocks(proceeding, reading).exclude(block_type__in=("sheet_row", "quote", "signature", "footnote", "endnote", "comment")).exclude(
        search_text="",
    )


def available(suggestion, user, *, lock=False):
    """Recheck the cited reading and its litigation access before showing or accepting the proposal."""
    if suggestion.rule != RULE:
        return True
    citations = list(suggestion.citations.order_by("order").select_related("anchor__run__version__evidence_item")[:3])
    role = "context" if suggestion.kind == GraphSuggestion.Kind.PROPOSITION else "describes"
    if not 1 <= len(citations) <= 2 or citations[0].role != role or citations[0].anchor_id is None:
        return False
    try:
        acquisition_id = pk_for_uuid(Acquisition, UUID(suggestion.idempotency_key.split(":")[1]))
    except (ValueError, IndexError):
        return False
    anchor = citations[0].anchor
    if not anchor.run_id or len(anchor.segments) != 1 or anchor.version_id != anchor.run.version_id:
        return False
    from . import suggestions

    refs = {
        GraphSuggestion.Kind.DATE_ASSERTION: ("event",),
        GraphSuggestion.Kind.EVENT_RELATION: ("from_event", "to_event"),
    }.get(suggestion.kind, ())
    if refs:
        resolver = suggestions.Resolver(suggestion.proceeding, user)
        endpoints = [resolver.resolve(suggestion.payload.get(ref), ("event",)) for ref in refs]
        if not all(endpoints):
            return False
        if suggestion.kind == GraphSuggestion.Kind.EVENT_RELATION:
            events = tuple(endpoint.obj for endpoint in endpoints)
            if suggestion.payload.get("relation_type") != "precedes":
                return False
            if suggestion.status in suggestions.OPEN and _order_pair(events, anchor.quote) != events:
                return False
    copy = _eligible(user, suggestion.proceeding, anchor.run, lock=lock, current=suggestion.status in suggestions.OPEN)
    if copy is None or copy.pk != acquisition_id:
        return False
    for citation in citations:
        source = citation.anchor
        if (source is None or source.run_id != anchor.run_id or source.version_id != anchor.version_id
                or len(source.segments) != 1 or verify_anchor(source)["status"] != "resolved"):
            return False
        segment = source.segments[0]
        locator = ({"block_key": segment.get("block_key")} if source.version.kind == DocumentVersion.Kind.CHAT
                   else {"pk": segment.get("block_id")})
        block = _searchable(suggestion.proceeding, anchor.run).filter(**locator).first()
        if block is None:
            return False
        if block.block_type == "sheet_row" and not timeline_sheets.anchor_permitted(
            block, segment.get("start"), segment.get("end"),
        ):
            return False
    return len(citations) == 1 or citations[1].role == "context"


def discover(user, proceeding, reading, *, after_block=None, publication_guard=None):
    """Scan one bounded page of blocks and return the next block cursor, if any."""
    from . import suggestions

    copy = _eligible(user, proceeding, reading)
    if not copy:
        return None
    version = reading.version
    identity = uuid_for(copy)
    if identity is None:
        return None
    blocks = list(_searchable(proceeding, reading).filter(pk__gt=after_block or 0).select_related(
        "chat_message",
    ).order_by("pk")[:BLOCK_LIMIT + 1])
    if not blocks:
        return None
    spreadsheet = timeline_sheets.is_spreadsheet(version)
    email = None
    email_body = None
    doc_anchor = layout = None
    joined = {}
    if version.kind == DocumentVersion.Kind.EMAIL:
        origin = version.evidence_item
        sources = all_visible_versions(proceeding).filter(
            evidence_item=origin.copied_from_id, number=origin.copied_from_version, blob=version.blob,
        )
        source = EmailMessage.objects.filter(
            Q(native_version=version) | Q(native_version__in=sources),
        ).select_related("correspondence").first()
        if source:
            email = source.correspondence
        bodies = reading.blocks.filter(block_type="body").exclude(
            pk__in=policy.blocked_blocks(version, reading, policy.UI),
        )
        email_body = {
            piece for text in bodies.values_list("text", flat=True).iterator()
            for line in text.splitlines()
            for parts in [[part for _, _, part in _split_sentences(line.strip()) if 0 < len(part) <= PASSAGE_LIMIT]]
            for piece in (*parts, *(part for _, _, part in timeline_notes.joined(_clauses(line.strip()), line.strip())))
        }
    elif not spreadsheet and version.kind != DocumentVersion.Kind.CHAT:
        for head_block in _searchable(proceeding, reading).order_by("order")[:4]:
            if doc_anchor := document_date_header(head_block):
                break
        layout, joined = timeline_layout_source.read(reading, _searchable(proceeding, reading), blocks[:BLOCK_LIMIT])
    if email:
        doc_anchor = _message_date(proceeding, reading, email)
    earlier = Earlier(complete=after_block is None)
    with transaction.atomic():
        if publication_guard:
            publication_guard()
        Proceeding.objects.select_for_update(no_key=True).get(pk=proceeding.pk)
        locked_copy = _eligible(user, proceeding, reading, lock=True)
        if not locked_copy or locked_copy.pk != copy.pk:
            raise AnalysisError("Reading access changed.", 409, "reading_changed")
        events = list(visible_events(proceeding).order_by("-pk")[:250])
        searchable_qs = _searchable(proceeding, reading)
        permitted = set(searchable_qs.filter(pk__in=[b.pk for b in blocks]).values_list("pk", flat=True))
        permitted_blocks = [b for b in blocks[:BLOCK_LIMIT] if b.pk in permitted]
        sheet_regions = (
            timeline_sheets.region_context(searchable_qs, permitted_blocks, dates_in=dates_in, qualify=_qualify)
            if spreadsheet else {}
        )
        sheet_merges = (
            timeline_sheets.merged_date_origins(searchable_qs, permitted_blocks, sheet_regions)
            if spreadsheet else {}
        )
        for block in blocks[:BLOCK_LIMIT]:
            if block.pk not in permitted:
                continue
            if spreadsheet:
                region = sheet_regions.get(block.pk)
                row_num = (block.geometry or {}).get("row") if isinstance(block.geometry, dict) else None
                if not region or type(row_num) is not int or row_num < region[0]:
                    continue
                candidates = timeline_sheets.row_candidates(
                    block, region[1], dates_in=dates_in, qualify=_qualify,
                    non_occurrence=NON_OCCURRENCE, promise=PROMISE,
                    merged_origins=sheet_merges.get(block.pk),
                )
            else:
                reported = _metadata(block, email)
                candidates = [reported] if reported else []
                if block.block_type != "header":
                    context = doc_anchor[:4] if doc_anchor and not reported else reported[:2] if reported and email else None
                    own_date = reported or (doc_anchor and doc_anchor[2:])
                    text = joined.get(block.pk, block.text)
                    dated = _passages(text, own_date[2]["date_start"] if own_date else None, context)
                    if email_body is not None:
                        dated = (entry for entry in dated if block.text[entry[0]:entry[1]] in email_body)
                    extra = _extra_candidates(events, block, text, email_body, reported, doc_anchor, earlier)
                    if layout:
                        dated, extra = layout.merge(block.pk, chain(dated, extra)), ()
                    candidates.extend(islice(dated, max(0, CANDIDATE_LIMIT - len(candidates))))
                    candidates.extend(islice(extra, max(0, CANDIDATE_LIMIT - len(candidates))))
            for start, end, written, description in candidates:
                segment = Segment(page=block.page, block=None if block.page is not None else block.block_key,
                                  start=start, end=end)
                caption = block.text[start:end]
                locator = block.page if block.page is not None else block.block_key
                key = sha256(repr((version.blob.sha256, locator, start, caption, written, description)).encode()).hexdigest()
                full_key = f"{RULE}:{identity}:{reading.generation}:{key}"
                candidates_for_source = GraphSuggestion.objects.filter(
                    proceeding=proceeding, rule=RULE, idempotency_key__endswith=f":{key}",
                )
                if any(other.idempotency_key == full_key or available(other, user) for other in candidates_for_source):
                    continue
                anchor = create_text_anchor(version=version, run=reading, user=user, reuse=True, segments=[segment])
                kind = GraphSuggestion.Kind.EVENT
                role = "describes"
                context = written.pop("_context", None)
                payload = {"description": description, "date": written}
                if description.startswith("Source reports order:"):
                    kind, payload = GraphSuggestion.Kind.EVENT_RELATION, written
                elif description.startswith(("Source records a denial or condition:", "Source reports a future date:")):
                    prop_text = description if block.block_type == "sheet_row" else " ".join(caption.split())
                    kind, role, payload = GraphSuggestion.Kind.PROPOSITION, "context", {"text": prop_text}
                elif description.startswith(("Source mentions a date:", "Source mentions a date range:")):
                    matched = event_candidates(events, caption)
                    if len(matched) == 1 and (event_id := uuid_for(matched[0])):
                        kind = GraphSuggestion.Kind.DATE_ASSERTION
                        payload = {"event": f"event:{event_id}", "date": written, "date_text": written["date_text"]}
                citations = [{"ref": f"anchor:{anchor.pk}", "role": role}]
                if context:
                    if len(context) == 4:
                        ctx_seg = Segment(page=context[0], block=context[1], start=context[2], end=context[3])
                    else:
                        ctx_seg = Segment(page=segment.page, block=segment.block, start=context[0], end=context[1])
                    stamp = create_text_anchor(version=version, run=reading, user=user, reuse=True, segments=[ctx_seg])
                    citations.append({"ref": f"anchor:{stamp.pk}", "role": "context"})
                questions = []
                if kind == GraphSuggestion.Kind.EVENT and timeline_states.two_readings(written):
                    questions = [timeline_states.question(written)]
                proposal, created = suggestions.propose(proceeding, user, {
                    "kind": kind, "idempotency_key": full_key, "payload": payload,
                    "citations": citations, "unresolved_questions": questions,
                    "rationale": "Check what the source dates and whether this belongs on the chronology.",
                }, origin="rule", rule=RULE)
                if created and not proposal.citations_ok:
                    raise AnalysisError("Reading access changed.", 409, "reading_changed")
    return blocks[BLOCK_LIMIT - 1].pk if len(blocks) > BLOCK_LIMIT else None
