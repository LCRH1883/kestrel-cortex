"""Remap statement and mention decisions by block UUID and delegate other worksheet citations to core."""

from uuid import UUID

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import chat_sync, sheet_sync, text_sync
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import verify_anchor
from caseorg_core.documents import scope
from caseorg_core.documents.reading import is_spreadsheet
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.sync import applier
from caseorg_core.sync.identity import pk_for_uuid

from ..document_models import TransactionDecision
from ..mention_models import MentionDecision
from . import link_basis_sync
from .mention_scan import KINDS as MENTION_KINDS


def requires_snapshot(fields):
    return False


def _visible(case, version_id, policy):
    # Anchors have no case FK. A shared source may be allowed in a second
    # selected case even when the case where this review was made is excluded.
    if policy is not None and not policy.cases_in_scope({case.pk})[case.pk]:
        return False
    return scope.all_visible_versions(case).filter(pk=version_id).exists()


def verified_block(anchor, *, blocks=None):
    """The caller must authorize this reading before checking its stored text."""
    segments = anchor.segments
    if (anchor.kind != Anchor.Kind.TEXT or not anchor.quote_sha256
            or not isinstance(segments, list) or len(segments) != 1 or not isinstance(segments[0], dict)):
        return None
    segment = segments[0]
    block_id = segment.get("block_id")
    if (type(block_id) is not int or not 0 < block_id <= 2**63 - 1
            or type(segment.get("start")) is not int or type(segment.get("end")) is not int):
        return None
    if (not anchor.run_id or anchor.run.version_id != anchor.version_id
            or anchor.version.kind not in ("csv", "xlsx", "pdf")):
        return None
    if blocks is None:
        blocks = SourceBlock.objects.filter(run_id=anchor.run_id).in_bulk([block_id])
    block = blocks.get(block_id)
    if (block and segment.get("block_key") == (block.block_key or None)
            and segment.get("page") == block.page == anchor.page_start == anchor.page_end
            and verify_anchor(anchor, blocks=blocks)["status"] == "resolved"):
        return block
    return None


def valid_position(anchor, *, blocks=None):
    return verified_block(anchor, blocks=blocks) is not None


def mention_block(anchor, *, blocks=None):
    """The one block a mention decision cites, or None. The caller must authorize this reading first.

    A mention anchor quotes exactly one name or date on one page block (PDF, fixed pages) or one keyed section
    (Markdown, HTML, email), in the reading the scan pinned. Anything else was not made by a mention review.
    """
    segments = anchor.segments
    if (anchor.kind != Anchor.Kind.TEXT or not anchor.quote_sha256
            or not isinstance(segments, list) or len(segments) != 1 or not isinstance(segments[0], dict)):
        return None
    segment = segments[0]
    block_id = segment.get("block_id")
    if (type(block_id) is not int or not 0 < block_id <= 2**63 - 1
            or type(segment.get("start")) is not int or type(segment.get("end")) is not int):
        return None
    if (not anchor.run_id or anchor.run.version_id != anchor.version_id
            or anchor.version.kind not in MENTION_KINDS):
        return None
    if blocks is None:
        blocks = SourceBlock.objects.filter(run_id=anchor.run_id).in_bulk([block_id])
    block = blocks.get(block_id)
    if not block or block.run_id != anchor.run_id:
        return None
    if block.page is not None:
        placed = (segment.get("block_key") is None
                  and segment.get("page") == block.page == anchor.page_start == anchor.page_end)
    else:
        placed = (bool(block.block_key) and segment.get("block_key") == block.block_key
                  and segment.get("page") is None and anchor.page_start is None and anchor.page_end is None)
    if placed and verify_anchor(anchor, blocks=blocks)["status"] == "resolved":
        return block
    return None


def _prepare_mention(anchor, policy, uuids, change):
    """Send a mention anchor with its block's UUID, judged in the case where the review was made."""
    reviews = MentionDecision.objects.filter(anchor=anchor).select_related("proceeding").order_by("pk")
    review = next((r for r in reviews if _visible(r.proceeding, anchor.version_id, policy)), None)
    if not review or mention_block(anchor) is None:
        return False
    segment = anchor.segments[0]
    block = uuids.get(SourceBlock, segment["block_id"])
    case = uuids.get(Proceeding, review.proceeding_id)
    if not block or not case:
        return False
    change["mention_anchor"] = {"block": block, "proceeding": case}
    change["fields"]["segments"] = [{**segment, "block_id": None}]
    return True


def _receive_mention(values, change):
    """Resolve this copy's block for a mention anchor. The position must still be one a mention review makes."""
    refs = change["mention_anchor"]
    segments = values.get("segments")
    if (not isinstance(refs, dict) or not isinstance(segments, list) or len(segments) != 1
            or not isinstance(segments[0], dict)):
        raise applier.Alarm(["segments"])
    try:
        block_id = pk_for_uuid(SourceBlock, UUID(str(refs.get("block"))))
        proceeding_id = pk_for_uuid(Proceeding, UUID(str(refs.get("proceeding"))))
    except ValueError as exc:
        raise applier.Alarm(["segments"]) from exc
    return block_id, proceeding_id


def prepare(anchor, event, policy, uuids, change):
    if anchor.kind != Anchor.Kind.TEXT:
        return True
    review = TransactionDecision.objects.filter(anchor=anchor).select_related("proceeding").first()
    if not review:
        if MentionDecision.objects.filter(anchor=anchor).exists():
            return _prepare_mention(anchor, policy, uuids, change)
        if is_spreadsheet(anchor.version):
            return sheet_sync.prepare(anchor, policy, change)
        prepared = link_basis_sync.prepare_anchor(anchor, policy, uuids, change)
        return sheet_sync.prepare(anchor, policy, change) if prepared is None else prepared
    if not _visible(review.proceeding, anchor.version_id, policy) or not valid_position(anchor):
        return False
    segment = anchor.segments[0]
    block = uuids.get(SourceBlock, segment["block_id"])
    case = uuids.get(Proceeding, review.proceeding_id)
    if not block or not case:
        return False
    change["statement_anchor"] = {"block": block, "proceeding": case}
    # The receiving database resolves its own integer ID from the UUID.
    change["fields"]["segments"] = [{**segment, "block_id": None}]
    return True


def receive(pk, uid, values, change, users, policy):
    if "reading_anchor" in change:
        if any(key in change for key in ("mention_anchor", "statement_anchor", "sheet_anchor", "evidence_link_anchor")):
            raise applier.Alarm(["segments"])
        return sheet_sync.receive(values, change, policy)
    if text_sync.MARKER in change:
        text_sync.receive(pk, values, change, users.actor, policy)
        return False
    if "mention_anchor" in change:
        if "statement_anchor" in change or "sheet_anchor" in change:
            raise applier.Alarm(["segments"])
        block_id, proceeding_id = _receive_mention(values, change)
        case = Proceeding.objects.filter(pk=proceeding_id).first()
        if not case or not _visible(case, values.get("version_id"), policy):
            raise applier.Skip("The mention source is unavailable in this case.")
        values["segments"] = [{**values["segments"][0], "block_id": block_id}]
        if mention_block(Anchor(**values)) is None:
            raise applier.Alarm(["segments"])
        return False
    if "statement_anchor" not in change:
        if "sheet_anchor" not in change and (
            chat_sync.receive(pk, values) or text_sync.receive(pk, values, change, users.actor, policy)
        ):
            return False
        return sheet_sync.receive(values, change, policy)
    if "sheet_anchor" in change:
        raise applier.Alarm(["segments"])
    refs = change["statement_anchor"]
    segments = values.get("segments")
    if (not isinstance(refs, dict) or not isinstance(segments, list) or len(segments) != 1
            or not isinstance(segments[0], dict)):
        raise applier.Alarm(["segments"])
    try:
        block_id = pk_for_uuid(SourceBlock, UUID(str(refs.get("block"))))
        proceeding_id = pk_for_uuid(Proceeding, UUID(str(refs.get("proceeding"))))
    except ValueError as exc:
        raise applier.Alarm(["segments"]) from exc
    case = Proceeding.objects.filter(pk=proceeding_id).first()
    if not case or not _visible(case, values.get("version_id"), policy):
        raise applier.Skip("The statement source is unavailable in this case.")
    values["segments"] = [{**segments[0], "block_id": block_id}]
    if not valid_position(Anchor(**values)):
        raise applier.Alarm(["segments"])
    return False
