"""Deterministic, explicitly selected searches against permitted current readings."""

import re

from django.db import transaction
from django.db.models import Exists, OuterRef, Q

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.chats.models import ChatMessage, ChatSource
from caseorg_core.chats.services.case_scope import out_messages
from caseorg_core.citations.services import (
    AnchorError,
    Segment,
    anchor_locator,
    chat_seqs,
    create_text_anchor,
    current_run_ids,
    locator_label,
)
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review import policy
from caseorg_core.search.matching import phrase_filter, phrase_spans
from caseorg_core.search.service import DASH_CLASS, chat_url, literal_pattern, reader_url
from caseorg_legal.arguments.evidence_link_proposals import passage_key
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.proposal_handlers import propose_evidence_use
from caseorg_legal.arguments.services import scoped_uses

from . import (
    link_combination, link_copy_selection, link_cursor, link_email_statement, link_ledger_direction,
    link_multipassage, link_ranked_matching, link_semantic_matching, link_text_matching,
)
from .common import AnalysisError
from .link_literal_direction import ASSERTION_RULE, RECEIPT_RULE, classify_literal, instruction_content, receipt_direction
from .link_target_features import REFERENCE, references as _references
from .link_targets import read_claim_targets
from .origins import compare_passages
from .link_copy_selection import readings

VAGUE_REPLY = re.compile(
    r"\b(?:it|that|this)\s+(?:came through|arrived|went through|was received|cleared)\b", re.I,
)
BLOCK_LIMIT = 500
RESULT_LIMIT = 50
PASSAGE_LIMIT = 1000
REFERENCE_LIMIT = 12
_ANNOTATION_BLOCKS = ("footnote", "endnote", "comment")
COPY_AMBIGUITY = " More than one evidence copy is eligible. Choose the appropriate copy before linking."


def _exact_pattern(value):
    pattern = literal_pattern(value)
    return re.compile(rf"(?<!\w)(?<!{DASH_CLASS})(?:{pattern.pattern})(?!\w|{DASH_CLASS})", re.I)


def _query(target, proposition_local_id, identifier, phrase):
    if (identifier is not None and (not isinstance(identifier, str) or len(identifier) > 60
                                    or not REFERENCE.fullmatch(identifier.strip()))):
        raise AnalysisError("Enter a complete reference such as R-1709.", code="invalid_identifier")
    if phrase is not None and (not isinstance(phrase, str) or not 2 <= len(phrase.strip()) <= 160):
        raise AnalysisError("Enter a phrase between 2 and 160 characters.", code="invalid_phrase")
    if identifier is not None:
        identifiers = _references(identifier)
    elif proposition_local_id:
        identifiers = target["propositions"][0]["matching"].references
    else:
        parts = [fact["text"] for fact in target["propositions"]]
        parts.extend([target["title"], *(paragraph["text"] for paragraph in target["paragraphs"])])
        identifiers = set().union(*map(_references, parts))
    if len(identifiers) > REFERENCE_LIMIT:
        raise AnalysisError("Select a proposition or enter one reference.", code="too_many_identifiers")
    return sorted(identifiers), phrase.strip() if phrase is not None else None


def _copies(user, proceeding, version):
    return tuple(copy.pk for copy in link_copy_selection.eligible_copies(user, proceeding, version))

def _blocks(proceeding, run, destination=policy.UI):
    blocks = run.blocks.filter(Q(page__isnull=False) | ~Q(block_key="")).exclude(text="")
    if run.version.kind == DocumentVersion.Kind.CHAT:
        blocks = blocks.filter(block_type="chat_message")
        excluded = out_messages(proceeding, version_ids=[run.version_id])
        if excluded is not None:
            blocks = blocks.exclude(pk__in=excluded.values("block_id"))
    return blocks.exclude(pk__in=policy.blocked_blocks(run.version, run, destination))


def _selection(block, start, end):
    if block.block_type not in {"chat_message", "sheet_row"}:
        left = block.text.rfind("\n", 0, start) + 1
        right = block.text.find("\n", end)
        start, end = left, len(block.text) if right == -1 else right
    else:
        start, end = 0, len(block.text)
    if end - start > PASSAGE_LIMIT:
        return None
    return start, end


def _matches(block, patterns, phrase_pattern, identifiers):
    """Rank literal references above phrases, and never match a different object's row."""
    seen = set()
    for mode, pattern in [*(("identifier", p) for p in patterns), ("phrase", phrase_pattern)]:
        if pattern is None:
            continue
        spans = (phrase_spans(block.text, pattern) if mode == "phrase"
                 else (match.span() for match in pattern.finditer(block.text)))
        for bounds in spans:
            span = _selection(block, *bounds)
            if span is None or span in seen:
                continue
            refs = _references(block.text[slice(*span)])
            if mode == "phrase" and identifiers and refs and not refs.intersection(identifiers):
                continue
            seen.add(span)
            yield span, mode, refs


def _ambiguous_replies(blocks, block, identifiers):
    """Find a vague nearby reply without crossing a gap in permitted messages."""
    neighbors = dict(blocks.filter(order__gte=max(0, block.order - 2), order__lte=block.order + 3)
                     .values_list("order", "text"))
    nearby = set()
    for order in range(block.order, block.order - 3, -1):
        if order not in neighbors:
            break
        nearby.update(_references(neighbors[order]))
    for order in range(block.order + 1, block.order + 4):
        text = neighbors.get(order)
        if text is None:
            break
        refs = _references(text)
        if refs.intersection(identifiers):
            break  # The most recent eligible reference can surface a later reply.
        if not refs and len(text) <= PASSAGE_LIMIT and VAGUE_REPLY.search(text):
            if nearby.intersection(identifiers):
                return blocks.filter(order=order).first(), sorted(nearby)[:REFERENCE_LIMIT]
        nearby.update(refs)
    return None, []


def _earlier_twin(user, proceeding, version, block, available_by):
    """The lowest-labelled other item holding the same bytes and this passage, or "" when this item is first.

    Identical bytes received separately stay separate items, but only one of them carries the review proposal.
    Choosing by label, which every synchronized copy shares, lets independent searches converge on one proposal."""
    label = version.evidence_item.label
    twins = link_copy_selection.eligible_versions(proceeding, available_by).filter(
        blob_id=version.blob_id, evidence_item__area="",
    ).exclude(pk=version.pk)
    twins = policy.readable_versions(user, proceeding, twins, policy.UI)
    earlier = {pk: other for pk, other in twins.values_list("pk", "evidence_item__label") if other < label}
    runs = current_run_ids(list(earlier))
    for version_id, other in sorted(earlier.items(), key=lambda pair: pair[1]):
        run = ExtractionRun.objects.filter(pk=runs.get(version_id)).select_related("version").first()
        if run and _blocks(proceeding, run).filter(page=block.page, block_key=block.block_key, text=block.text).exists():
            return other
    return ""


def _group_twins(candidates):
    """Offer the same passage of the same bytes once, listing the other items that received it."""
    groups = {}
    for candidate in candidates:
        groups.setdefault(candidate.pop("_twin"), []).append(candidate)
    out = []
    for group in groups.values():
        first = min(group, key=lambda row: (row["proposal_id"] is None, row["label"]))
        others = sorted({row["label"] for row in group} - {first["label"]})
        if others:
            first["also_received_as"] = others
        out.append(first)
    return out


def _publish_candidate(user, proceeding, run, block, span, mode, refs, target, proposition, alternatives,
                       *, publish_only, available_by=None, phrase=None, extra_blocks=None, extra_segments=None,
                       extra_reason=None):
    version = run.version
    all_blocks = extra_blocks if extra_blocks else [block]
    annotated = any(b.block_type in _ANNOTATION_BLOCKS for b in all_blocks)
    if publish_only and annotated:
        return None
    eligible = link_copy_selection.eligible_copies(user, proceeding, version, available_by)
    copies = tuple(copy.pk for copy in eligible)
    if not copies or (publish_only and len(copies) != 1) or current_run_ids([version.pk]).get(version.pk) != run.pk:
        return None
    permitted_qs = _blocks(proceeding, run)
    if extra_blocks:
        if permitted_qs.filter(pk__in=[b.pk for b in extra_blocks]).count() != len(extra_blocks):
            return None
    elif not permitted_qs.filter(pk=block.pk, text=block.text).exists():
        return None
    start, end = span
    email_context = False
    email_complete = False
    if version.kind == DocumentVersion.Kind.EMAIL and not extra_blocks:
        line = block.text[start:end]
        body = link_email_statement.body_with(version, run, line)
        if body is None:
            return None
        email_context = not body
        email_complete = bool(body) and link_email_statement.is_statement(body, line)
    segments_to_use = extra_segments if extra_segments else [
        Segment(page=block.page, start=start, end=end, block=None if block.page else block.block_key),
    ]
    try:
        anchor = create_text_anchor(version=version, segments=segments_to_use, user=user, run=run, reuse=True)
    except AnchorError:
        return None
    item = version.evidence_item
    vague_chat = block.block_type == "chat_message" and not refs and VAGUE_REPLY.search(anchor.quote)
    status = "ambiguous" if mode == "neighbor" or vague_chat or len(refs) > 1 or len(copies) != 1 else "related"
    reason = {
        "text": "Matching statement found. Verify the original wording and author.",
        "identifier": "Exact reference in the passage. Verify what the source says about the selected fact.",
        "phrase": "Exact phrase in the passage. Verify whether it concerns the selected fact.",
        "neighbor": "Nearby chat references are possible antecedents. The message does not identify its object.",
        "semantic": "Related wording in the local meaning index. Verify whether it concerns this fact.",
        "lexical": "Matching document wording and related terms. Verify whether this passage addresses the selected fact.",
        "hybrid": "Matching wording and meaning. Verify whether this passage addresses the selected fact.",
        "multi_passage": "Related wording spans multiple adjacent passages. Verify how the passages connect in context.",
    }[mode]
    reason = extra_reason or reason
    if vague_chat and mode != "neighbor":
        reason = "The message does not identify its object. Review the surrounding conversation."
    if mode != "neighbor" and len(refs) > 1:
        reason = "Multiple references share this passage. Verify which reference the statement concerns."
    if block.block_type == "chat_message" and "?" in anchor.quote and not extra_reason:
        reason += " The question records an inquiry."
    if len(copies) != 1:
        reason += COPY_AMBIGUITY
    if email_context:
        status = "ambiguous"
        reason = "This may be quoted, repeated or outside the email body. Check the original author and wording."
    ocr_uncertain = any(
        line.get("uncertain") and (
            extra_blocks is not None or (line["start"] < end and line["end"] > start)
        )
        for blk in all_blocks
        for line in blk.geometry.get("pdf_review", {}).get("lines", [])
    )
    fact_refs = _references(proposition["text"]) if proposition else set()
    if ocr_uncertain:
        status, proposition = "ambiguous", None
        reason = "OCR is uncertain in this passage. Check the reference, amount and date on the original page."
    elif fact_refs and refs and fact_refs.isdisjoint(refs):
        status, proposition = "ambiguous", None
        reason = "This passage has a different reference from the selected fact."
    elif mode == "phrase" and not refs and re.fullmatch(r"(?:[A-Z]{3})?[\d\W]+(?:[A-Z]{3}|원)?", phrase, re.I):
        status, proposition = "ambiguous", None
        reason = "An amount or date alone cannot identify this transaction. Check a reference or counterparty."
    elif mode == "phrase" and fact_refs and not refs:
        status, proposition = "ambiguous", None
        reason = "The phrase matches but the passage does not identify the selected reference."
    if item.area and available_by is None:
        reason += " Create an evidence copy before linking this passage."
    if annotated:
        proposition = None
        reason = "This is a note or comment. Verify its author and relationship to the original text."
    if available_by is not None:
        # A later human decision, including its mere existence, is outside this question.
        proposition = None
        reason = reason.removesuffix(COPY_AMBIGUITY)
    classification = {"direction": "context", "doubt": "missing_context"}
    if extra_blocks:
        directive = instruction_content(anchor.quote)
    else:
        left = block.text.rfind("\n", 0, start) + 1
        right = block.text.find("\n", end)
        directive = instruction_content(block.text[left:None if right == -1 else right])
    if directive:
        status, proposition = "ambiguous", None
        classification = {"direction": directive, "doubt": "missing_context"}
        reason = "This passage contains a directive. Inspect the original context before linking."
    elif status == "ambiguous":
        classification = {"direction": "ambiguous", "doubt": "missing_context"}
    if proposition is None and fact_refs and refs and fact_refs.isdisjoint(refs):
        classification = {"direction": "unrelated", "doubt": "different_reference"}
    elif mode == "phrase" and not refs and phrase and re.fullmatch(r"(?:[A-Z]{3})?[\d\W]+(?:[A-Z]{3}|원)?", phrase, re.I):
        classification = {"direction": "insufficient", "doubt": "missing_context"}
    ledger = None
    if (proposition and status == "related" and block.block_type == "sheet_row"
            and not item.area and len(copies) == 1):
        ledger = link_ledger_direction.assess_credit(proposition["matching"].credit, anchor, block)
        if ledger is not None and (
            link_copy_selection.selection_basis(proceeding, target, proposition, anchor) is not None
            or scoped_uses(proceeding, proposition_id=proposition["id"]).filter(
                anchor__version_id=anchor.version_id, anchor__run_id=anchor.run_id, anchor__segments=anchor.segments,
            ).exists()
        ):
            # Keep earlier row-only decisions for unchanged inputs.
            ledger = None
        if ledger is not None:
            _, segments = ledger
            try:
                anchor = create_text_anchor(version=version, segments=segments, user=user, run=run, reuse=True)
            except AnchorError:
                ledger = None
    role = EvidenceUse.Direction.CONTEXT
    rule = {
        "text": link_text_matching.RULE,
        "semantic": "selected-claim-meaning-context-v1",
        "lexical": "selected-claim-ranked-text-v1",
        "hybrid": "selected-claim-hybrid-context-v1",
        "multi_passage": "selected-claim-multi-passage-v1",
    }.get(mode, "selected-claim-literal-v1")
    if proposition and status == "related":
        sender = None
        assess = block.block_type != "sheet_row" and mode not in {"semantic", "hybrid", "multi_passage"}
        if assess and version.kind == DocumentVersion.Kind.CHAT:
            message = ChatMessage.objects.filter(
                run=run, block=block, kind=ChatMessage.Kind.TEXT, edited=False,
            ).values("sender", "body_text").first()
            sender = message["sender"] if message and message["body_text"] == anchor.quote else None
            assess = bool(sender) and block.block_type == "chat_message"
        elif assess and version.kind == DocumentVersion.Kind.EMAIL:
            assess = email_complete
        elif assess and mode != "text":
            # Never assign polarity from a fragment of a longer statement, including lexical matches.
            assess = (start, end) in link_text_matching.passages(
                block.text, (normalize_for_search(anchor.quote).removesuffix(".").removesuffix("。").rstrip(),),
            )
        if ledger:
            role, _ = ledger
            rule = link_ledger_direction.RULE
            classification = {"direction": role, "doubt": "account"}
            reason = "The ledger reports first credit for the named account and transfer. Verify the account and local timestamp."
        elif assess:
            assessment = classify_literal(proposition["text"], anchor.quote, sender=sender, prepared=proposition["matching"].assertion)
            classification = {"direction": assessment.direction, "doubt": assessment.doubt}
            if assessment.direction == "context" and assessment.doubt == "attribution":
                reason = "The passage records a reported position. Check the speaker and distinguish it from the underlying event."
            if assessment.direction in (EvidenceUse.Direction.SUPPORTS, EvidenceUse.Direction.CONTRADICTS):
                role = assessment.direction
                rule = ASSERTION_RULE
                if sender and receipt_direction(proposition["text"], anchor.quote, sender):
                    rule = RECEIPT_RULE
                reason = (
                    ("The passage makes the same assertion. " if role == EvidenceUse.Direction.SUPPORTS
                     else "The passage explicitly states the opposite. ")
                    + "Verify the speaker and surrounding context before accepting."
                )
    proposal = None
    copy_options = []
    acquisition_id = copies[0] if len(copies) == 1 else None
    if proposition and not item.area and not email_context and mode != "neighbor" and not vague_chat and len(refs) <= 1:
        basis = link_copy_selection.selection_basis(proceeding, target, proposition, anchor)
        if basis is not None and basis.acquisition_id in copies:
            acquisition_id, proposal = basis.acquisition_id, basis.proposal
            status = "related"
            if len(copies) > 1:
                reason = reason.removesuffix(COPY_AMBIGUITY)
            if basis.rule in (RECEIPT_RULE, ASSERTION_RULE, link_ledger_direction.RULE):
                reason = proposal.rationale
        elif basis is None and len(copies) > 1:
            copy_options = link_copy_selection.options(user, proceeding, target, proposition, anchor, eligible)
        elif basis is not None:
            acquisition_id = None
            status = "ambiguous"
            reason = "A proposal cannot be prepared for this passage with the available copies."
    twin = ""
    if proposition and status == "related" and not item.area and proposal is None:
        twin = _earlier_twin(user, proceeding, version, block, available_by)
    if twin:
        reason += f" The same file was also received as {twin}, which carries the review."
    elif proposition and status == "related" and not item.area and proposal is None:
        try:
            proposal = propose_evidence_use(
                user, proceeding, proposition_id=proposition["id"], anchor_id=anchor.pk,
                acquisition_id=copies[0], role=role, title="Review evidence for this fact",
                note=reason, rationale=reason, claim_local_id=target["local_id"],
                claim_target_digest=target["digest"], rule=rule,
            )
        except ProposalError as exc:
            if exc.status in (403, 404):
                return None
            if exc.status != 409:
                raise AnalysisError("Evidence review could not be prepared.", exc.status, "proposal_unavailable") from exc

    locator = anchor_locator(anchor)
    seqs = chat_seqs(anchor) if version.kind == DocumentVersion.Kind.CHAT else None
    if seqs:
        locator.update(kind="chat", seq_from=seqs[0], seq_to=seqs[1], generation=run.generation)
        url = chat_url(proceeding.code, item.label, version.number, seqs[0], run.generation)
    else:
        url = reader_url(proceeding.code, item.label, version.number, anchor.page_start) + f"&anchor={anchor.pk}"
    return {
        "direction": proposal.payload.get("role") if proposal else None,
        "classification": classification,
        "match_method": mode if mode in {"lexical", "semantic", "hybrid", "multi_passage"} else "literal",
        "status": status, "reason": reason, "quote": anchor.quote,
        "label": item.label, "version": version.number, "anchor_id": anchor.pk,
        "locator": locator, "locator_label": locator_label(version, anchor, locator),
        "reader_url": url, "match": mode, "alternatives": alternatives,
        "proposal_id": proposal.pk if proposal else None, "proposal_status": proposal.status if proposal else None,
        "acquisition_id": acquisition_id, "can_make_evidence_copy": bool(item.area and len(copies) == 1 and available_by is None),
        **({"copy_options": copy_options} if copy_options else {}),
        **({"received_on": min(copy.received_on for copy in eligible).isoformat()} if available_by else {}),
        "_copies": copies, "_twin": passage_key(anchor),
        "_extra_blocks": [segments[0].block] if ledger else [],
        "_extra_block_ids": [b.pk for b in extra_blocks] if extra_blocks else [],
    }


def _chat_scope_key(proceeding, version_ids):
    windows = proceeding.chat_scopes.filter(enabled=True, removed_at__isnull=True).order_by("pk").values_list(
        "mode", "start", "end",
    )
    offsets = ChatSource.objects.filter(version_id__in=version_ids).order_by("version_id").values_list(
        "version_id", "clock_offset_seconds",
    )
    return [(mode, str(start), str(end)) for mode, start, end in windows], list(offsets)


def _entries(blocks, block, patterns, phrase_pattern, identifiers, background, cues, adverse=()):
    if cues:
        for span in link_text_matching.passages(block.text, cues):
            yield block, span, "text", _references(block.text[slice(*span)]), []
        return
    precise = list(link_text_matching.passages(block.text, adverse)) if adverse else []
    for span in precise:
        yield block, span, "text", _references(block.text[slice(*span)]), []
    for span, mode, refs in _matches(block, patterns, phrase_pattern, identifiers):
        if not any(span[0] <= exact[0] and exact[1] <= span[1] for exact in precise):
            yield block, span, mode, refs, []
        if not background and refs.intersection(identifiers) and block.block_type == "chat_message":
            reply, alternatives = _ambiguous_replies(blocks, block, identifiers)
            if reply:
                yield reply, (0, len(reply.text)), "neighbor", set(), alternatives


def _authorized_candidate(user, proceeding, candidate, run, block, source, identifiers, copies):
    if candidate.pop("_copies") != copies:
        return False
    permitted = _blocks(proceeding, run)
    if not permitted.filter(pk=source.pk, text=source.text).exists():
        return False
    if candidate["match"] in {"semantic", "hybrid"} and (
        not ai_scope.decide_version(user, run.version, proceeding, destination=policy.LOCAL_AI).allowed
        or not _blocks(proceeding, run, policy.LOCAL_AI).filter(pk=source.pk).exists()
    ):
        return False
    extra = candidate.pop("_extra_blocks", [])
    if extra and permitted.filter(block_key__in=extra).count() != len(extra):
        return False
    extra_ids = candidate.pop("_extra_block_ids", [])
    if extra_ids and permitted.filter(pk__in=extra_ids).count() != len(extra_ids):
        return False
    if candidate["match"] == "neighbor":
        reply, alternatives = _ambiguous_replies(permitted, block, identifiers)
        return bool(reply and reply.pk == source.pk and alternatives == candidate["alternatives"])
    return True


def _local_ai_blocks(user, proceeding, permitted_blocks):
    """The same passages, less those that local AI may not read."""
    def blocks(run):
        found = permitted_blocks(run)
        if not ai_scope.decide_version(user, run.version, proceeding, destination=policy.LOCAL_AI).allowed:
            return found.none()
        return found.filter(pk__in=_blocks(proceeding, run, policy.LOCAL_AI).values("pk"))

    return blocks


def _origins(target, proposition):
    """Labels of the pleadings that make the claim, which cannot be evidence for it."""
    rows = [*target["paragraphs"], (proposition or {}).get("paragraph") or {}]
    return {row.get("evidence_label") for row in rows} - {None}


def groups_for(user, proceeding, *, claim_local_id, proposition_local_id, prepared=None):
    """The passages the model may read together for one fact, checked afresh. For the worker."""
    target = read_claim_targets(proceeding, for_matching=True, claim_local_id=claim_local_id,
                                proposition_local_id=proposition_local_id)
    if target is None:
        return link_combination.Groups("")
    proposition = target["propositions"][0]
    current, _ = readings(user, proceeding, None, None)
    return link_combination.find_groups(
        link_semantic_matching.permitted_target(user, proceeding, proposition), current, None, _origins(target, proposition),
        permitted_blocks=_local_ai_blocks(user, proceeding, lambda run: _blocks(proceeding, run)),
        scope=(user.pk, proceeding.pk, claim_local_id, proposition_local_id), prepared=prepared,
    )


def find_evidence(user, proceeding, *, claim_local_id, proposition_local_id=None, identifier=None,
                  phrase=None, cursor=None, reading_run_id=None, target_digest=None, after_block=None,
                  publication_guard=None, available_by=None):
    """Find literal evidence, with proposals only when an existing proposition was selected."""
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        raise AnalysisError("Target unavailable.", 404, "target_unavailable")
    selector = {"claim_local_id": claim_local_id, "proposition_local_id": proposition_local_id}
    target = read_claim_targets(proceeding, for_matching=True, **selector)
    if target is None:
        if cursor is not None:
            raise link_cursor.changed()
        raise AnalysisError("Target unavailable.", 404, "target_unavailable")
    if target_digest is not None and target["digest"] != target_digest:
        raise AnalysisError("The selected target changed.", 409, "target_changed")
    proposition = target["propositions"][0] if proposition_local_id else None
    identifiers, phrase = _query(target, proposition_local_id, identifier, phrase)
    statement_cues = (link_text_matching.needles(proposition["text"], prepared=proposition["matching"].assertion)
                      if proposition and not phrase else ())
    cues = statement_cues if not identifiers else ()
    adverse = statement_cues if identifiers and not identifier else ()
    origins = _origins(target, proposition)
    patterns = [_exact_pattern(value) for value in identifiers]
    phrase_pattern = literal_pattern(normalize_for_search(phrase)) if phrase else None
    current, copies = readings(user, proceeding, reading_run_id, available_by)
    chat_scope = _chat_scope_key(proceeding, copies) if publication_guard is None else None
    context = link_cursor.context_key(
        user.pk, proceeding.pk, selector, target["digest"], identifiers, phrase,
        cues, adverse, sorted(current.items()), sorted(copies.items()), chat_scope, str(available_by),
    )
    seek = link_cursor.read(cursor, context) if cursor else None
    position = seek
    coverage = {
        "eligible_versions": len(copies), "searchable_versions": len(current),
        "not_searchable": len(copies) - len(current), "scanned_blocks": 0, "truncated": False,
    }
    needles = [*identifiers, *([normalize_for_search(phrase)] if phrase else []), *cues]
    candidates, sources, seen, combined, together = [], [], set(), [], []
    reading_together = fact_not_read = False
    background = publication_guard is not None

    def scoped_blocks(run):
        blocks = _blocks(proceeding, run)
        return blocks.exclude(block_type__in=_ANNOTATION_BLOCKS) if background else blocks

    block_limit = 16 if background else BLOCK_LIMIT
    if needles:
        query = link_text_matching.query(cues) if cues else Q()
        for needle in (() if cues else needles):
            query |= phrase_filter("search_text", needle)
        runs = ExtractionRun.objects.filter(pk__in=current.values()).select_related("version__evidence_item")
        # Omit irrelevant readings in SQL. Chat windows and fixed email pages
        # have separate scope and representation checks below.
        if not background:
            special = (DocumentVersion.Kind.EMAIL, DocumentVersion.Kind.CHAT)
            matches = SourceBlock.objects.filter(run_id=OuterRef("pk")).exclude(
                run__version__kind__in=special,
            ).filter(query)
            runs = runs.filter(Q(version__kind__in=special) | Exists(matches))
        if seek:
            runs = runs.filter(version_id__gte=seek[0])
        for run in runs.order_by("version_id"):
            if (cues and run.version.evidence_item.label in origins) or not _copies(user, proceeding, run.version):
                continue
            blocks = scoped_blocks(run)
            # Email search_text lives on MIME sections, while only the fixed reading
            # has citable page coordinates. Match there, then check the decoded body.
            if run.version.kind == DocumentVersion.Kind.EMAIL:
                page_query = Q()
                for needle in needles:
                    page_query |= Q(text__icontains=needle)
                search_blocks = blocks.filter(page__isnull=False).filter(page_query)
            else:
                search_blocks = blocks.filter(query)
            if after_block is not None:
                search_blocks = search_blocks.filter(order__gt=after_block)
            if seek and seek[0] == run.version_id:
                lookup = "order__gte" if seek[2] is not None else "order__gt"
                search_blocks = search_blocks.filter(**{lookup: seek[1]})
            for block in search_blocks.order_by("order").iterator(chunk_size=50):
                if coverage["scanned_blocks"] >= block_limit or (not background and len(candidates) >= RESULT_LIMIT):
                    coverage["truncated"] = True
                    break
                coverage["scanned_blocks"] += 1
                entries = _entries(blocks, block, patterns, phrase_pattern, identifiers, background, cues, adverse)
                for index, (source, selection, method, references, alternatives) in enumerate(entries):
                    if seek and seek[:2] == (run.version_id, block.order) and index <= seek[2]:
                        continue
                    key = (source.pk, selection)
                    if key in seen:
                        continue
                    if not background and len(candidates) >= RESULT_LIMIT:
                        coverage["truncated"] = True
                        break
                    position = (run.version_id, block.order, index)
                    seen.add(key)
                    if background and (len(references) > 1 or run.version.evidence_item.area):
                        continue
                    with transaction.atomic():
                        if publication_guard is not None:
                            publication_guard()
                        candidate = _publish_candidate(
                            user, proceeding, run, source, selection, method, references, target, proposition,
                            alternatives, publish_only=background, available_by=available_by, phrase=phrase,
                        )
                    if candidate:
                        candidates.append(candidate)
                        sources.append((run, block, source))
                if coverage["truncated"]:
                    break
                position = (run.version_id, block.order, None)
            if coverage["truncated"]:
                break
    if proposition and not available_by and not coverage["truncated"] and not phrase and not identifier:
        lexical = link_ranked_matching.lexical(
            proposition, current, reading_run_id, origins,
            permitted_blocks=scoped_blocks, max_length=PASSAGE_LIMIT,
        )
        windows = link_semantic_matching.candidates(
            user, proceeding, proposition, current, origins, reading_run_id,
            _ANNOTATION_BLOCKS if background else (),
        )
        shortlist = link_ranked_matching.fuse(lexical, windows)
        by_id = SourceBlock.objects.filter(pk__in=[hit["key"] for hit in shortlist]).select_related(
            "run__version__evidence_item",
        ).in_bulk()
        seen_blocks = {source.pk for _, _, source in sources}
        for hit in shortlist:
            if not background and len(candidates) >= RESULT_LIMIT:
                break
            block = by_id.get(hit["key"])
            if not block or block.pk in seen_blocks or (background and block.block_type in _ANNOTATION_BLOCKS):
                continue
            span = hit.get("span") or (0, len(block.text))
            # Never cite a passage longer than PASSAGE_LIMIT or text stale since ranking.
            if span[1] - span[0] > PASSAGE_LIMIT or block.text != hit["text"]:
                continue
            excerpt = block.text[slice(*span)]
            references = _references(excerpt)
            if len(references) > 1 or (identifiers and references and not set(identifiers).intersection(references)):
                continue
            mode = "hybrid" if len(hit["match"]) > 1 else hit["match"][0]
            with transaction.atomic():
                if publication_guard is not None:
                    publication_guard()
                if mode in {"semantic", "hybrid"} and (
                    not link_semantic_matching.permitted_target(user, proceeding, proposition)
                    or not ai_scope.decide_version(user, block.run.version, proceeding, destination=policy.LOCAL_AI).allowed
                    or not _blocks(proceeding, block.run, policy.LOCAL_AI).filter(pk=block.pk, text=block.text).exists()
                ):
                    continue
                candidate = _publish_candidate(
                    user, proceeding, block.run, block, span, mode, references,
                    target, proposition, [], publish_only=background,
                )
            if candidate:
                candidates.append(candidate)
                sources.append((block.run, block, block))
                seen_blocks.add(block.pk)
        ai_reads = link_combination.enabled(proposition["text"])
        fact = link_semantic_matching.permitted_target(user, proceeding, proposition) if ai_reads else None
        fact_not_read = ai_reads and fact is None
        groups = link_combination.find_groups(
            fact, current, reading_run_id, origins,
            permitted_blocks=_local_ai_blocks(user, proceeding, scoped_blocks),
            scope=None if background else (user.pk, proceeding.pk, claim_local_id, proposition_local_id),
        )
        combined = link_combination.combinations(groups)
        # Automatic matching visits every fact and reading, so it uses only what the model has read for a person.
        reading_together = not background and link_combination.ask_worker(
            user, proceeding, groups, claim_local_id=claim_local_id, proposition_local_id=proposition_local_id)
        multi_hits = [hit for row in combined if link_combination.same_reading(row)
                      and (hit := link_combination.as_hit(row))]
        multi_hits += link_multipassage.find_adjacent_passages(
            proposition, current, reading_run_id, origins,
            permitted_blocks=scoped_blocks, max_length=PASSAGE_LIMIT,
            seen_block_ids={*seen_blocks, *(block.pk for hit in multi_hits for block in hit["blocks"])},
        )
        for hit in multi_hits:
            if not background and len(candidates) >= RESULT_LIMIT:
                break
            hit_blocks = hit["blocks"]
            if background and any(b.block_type in _ANNOTATION_BLOCKS for b in hit_blocks):
                continue
            references = _references(hit["combined_text"])
            if len(references) > 1 or (identifiers and references and not set(identifiers).intersection(references)):
                continue
            first = hit_blocks[0]
            with transaction.atomic():
                if publication_guard is not None:
                    publication_guard()
                candidate = _publish_candidate(
                    user, proceeding, hit["run"], first, (0, len(first.text)), "multi_passage", references,
                    target, proposition, [], publish_only=background,
                    extra_blocks=hit_blocks, extra_segments=hit["segments"], extra_reason=hit.get("reason"),
                )
                if candidate and hit.get("combination") and not background:
                    candidate["passages"] = link_combination.passages(user, proceeding, hit["combination"])
            if candidate:
                candidates.append(candidate)
                sources.append((hit["run"], first, first))
    if not background:
        final_target = read_claim_targets(proceeding, **selector)
        if final_target is None or final_target["digest"] != target["digest"]:
            raise link_cursor.changed()
        live_runs, live_copies = readings(user, proceeding, reading_run_id, available_by)
        if live_runs != current or live_copies != copies or _chat_scope_key(proceeding, live_copies) != chat_scope:
            raise link_cursor.changed()
        visible = []
        versions = {}
        for candidate, (run, block, source) in zip(candidates, sources, strict=True):
            if _authorized_candidate(user, proceeding, candidate, run, block, source, identifiers, live_copies[run.version_id]):
                visible.append(candidate)
                versions[candidate["label"]] = (
                    run.version.evidence_item_id, run.version.blob_id, run.version.evidence_item.copied_from_id,
                )
        candidates = _group_twins(visible)
        if combined and link_semantic_matching.permitted_target(user, proceeding, proposition) == fact:
            together = link_combination.across_documents(
                user, proceeding, combined, live_runs, _local_ai_blocks(user, proceeding, scoped_blocks),
            )
    next_position = position if coverage["truncated"] else None
    return {
        **selector, "text_match": bool(cues), "identifiers": identifiers, "phrase": phrase, "coverage": coverage,
        "candidates": candidates if not background else [],
        **({"combinations": together} if together else {}),
        **({"reading_together": True} if reading_together else {}),
        **({"fact_not_read": True} if fact_not_read else {}),
        "comparison": (compare_passages(proceeding, candidates, versions)
                       if proposition_local_id and not background and available_by is None else None),
        **({"next_block": next_position[1] if next_position else None} if background else
           {"next_cursor": link_cursor.write(context, next_position) if next_position else None}),
    }
