"""Carry ordinary page and section quotations using the existing portable block identities.

The sender's integer block IDs have no meaning here. The quote, run, document,
position and order all have to agree before a local block can be substituted.
"""

from uuid import UUID

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.documents.reading import reader_kind
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy
from caseorg_core.sync import applier
from caseorg_core.sync.identity import pk_for_uuid

from .chat_blocks import without_local_ids
from .models import Anchor
from .services import MAX_QUOTE_CHARS, MAX_SEGMENTS, PINNABLE, verify_anchor

MARKER = "evidence_link_anchor"
Kind = DocumentVersion.Kind
PLAIN = (Kind.PDF, Kind.DOCX, Kind.IMAGE, Kind.EMAIL, Kind.HTML, Kind.MARKDOWN, Kind.OTHER)


def _case(version, actor, export_scope, ids=None):
    if ids is None:
        ids = UseGrant.objects.filter(
            status=UseGrant.Status.APPROVED, acquisition__evidence_item_id=version.evidence_item_id,
            acquisition__blob_id=version.blob_id,
        ).values_list("proceeding_id", flat=True)
    ids = set(ids)
    if export_scope is not None:
        ids = {pk for pk, allowed in export_scope.cases_in_scope(ids).items() if allowed}
    for case in Proceeding.objects.filter(pk__in=ids).order_by("pk"):
        if (scope.all_visible_versions(case).filter(pk=version.pk).exists()
                and policy.decide(actor, case, version=version, destination=policy.UI).allowed):
            return case
    return None


def _shape(anchor):
    parts = anchor.segments
    if (anchor.kind != Anchor.Kind.TEXT or not anchor.run_id or anchor.run.version_id != anchor.version_id
            or anchor.run.status not in PINNABLE or anchor.run.rendition_id != anchor.rendition_id
            or not isinstance(anchor.quote, str) or not 0 < len(anchor.quote) <= MAX_QUOTE_CHARS
            or not anchor.quote_sha256 or not isinstance(parts, list) or not 0 < len(parts) <= MAX_SEGMENTS):
        return False
    sections = anchor.page_start is None
    for part in parts:
        if (not isinstance(part, dict) or type(part.get("start")) is not int or type(part.get("end")) is not int
                or not 0 <= part["start"] < part["end"]):
            return False
        page, key = part.get("page"), part.get("block_key")
        if sections:
            if page is not None or not isinstance(key, str) or not 0 < len(key) <= 200:
                return False
        elif type(page) is not int or not 0 < page <= 2**31 - 1 or key is not None:
            return False
    return parts[0].get("page") == anchor.page_start and parts[-1].get("page") == anchor.page_end


def _valid(anchor, blocks):
    previous = None
    for part in anchor.segments:
        block = blocks.get(part["block_id"])
        if (not block or block.run_id != anchor.run_id or part.get("page") != block.page
                or part.get("block_key") != (block.block_key or None)):
            return False
        position = block.page if block.page is not None else block.order
        if previous is not None and position <= previous:
            return False
        previous = position
    return verify_anchor(anchor, blocks=blocks)["status"] == "resolved"


def prepare(anchor, export_scope, uuids, change, case_ids=None):
    if case_ids is None and reader_kind(anchor.version) not in PLAIN:
        return None  # spreadsheets, OpenDocument, RTF and chat have their own handling
    case = _case(anchor.version, export_scope.user, export_scope, case_ids)
    if case is None or not _shape(anchor):
        return False
    ids = [part.get("block_id") for part in anchor.segments]
    if any(type(pk) is not int or not 0 < pk <= 2**63 - 1 for pk in ids):
        return False
    if not _valid(anchor, anchor.run.blocks.in_bulk(ids)):
        return False
    identity = uuids.get(Proceeding, case.pk)
    blocks = [uuids.get(SourceBlock, pk) for pk in ids]
    if not identity or not all(blocks):
        return False
    change[MARKER] = {"proceeding": identity, "blocks": blocks}
    change["fields"]["segments"] = [{**part, "block_id": None} for part in anchor.segments]
    return True


def _legacy_blocks(anchor):
    """Older peers sent local IDs. Use the unique key or physical page in that same run only."""
    field = "block_key" if anchor.page_start is None else "page"
    locations = [part[field] for part in anchor.segments]
    blocks = {}
    for block in anchor.run.blocks.filter(**{field + "__in": locations}):
        key = getattr(block, field)
        if key in blocks:
            raise applier.Alarm(["segments"])
        blocks[key] = block
    if not all(loc in blocks for loc in locations):
        raise applier.Skip("The cited reading is not available on this copy.")
    return [blocks[loc] for loc in locations]


def _repair(pk, values):
    # A previous peer may have stored the sender's integers. Only the local IDs can
    # be repaired, and only if every immutable field (including the offsets) agrees.
    current = Anchor.objects.filter(pk=pk).values(*values).first()
    if (current and current["segments"] != values["segments"]
            and without_local_ids(current["segments"]) == without_local_ids(values["segments"])
            and all(current[key] == val for key, val in values.items() if key != "segments")):
        Anchor.objects.filter(pk=pk).update(segments=values["segments"])


def receive(pk, values, change, actor, export_scope):
    """Return True when this is a plain reading or the existing portable link format."""
    anchor = Anchor(**values)
    marked = MARKER in change
    if not marked and (anchor.kind != Anchor.Kind.TEXT or not anchor.version_id
                       or reader_kind(anchor.version) not in PLAIN):
        return False
    if not anchor.version_id or not _shape(anchor):
        raise applier.Alarm(["segments"])
    if marked:
        refs = change[MARKER]
        if (any(k in change for k in ("statement_anchor", "mention_anchor", "sheet_anchor", "reading_anchor"))
                or not isinstance(refs, dict) or not isinstance(refs.get("blocks"), list)
                or len(refs["blocks"]) != len(anchor.segments)):
            raise applier.Alarm(["segments"])
        try:
            case_id = pk_for_uuid(Proceeding, UUID(str(refs.get("proceeding"))))
            block_refs = [UUID(str(ref)) for ref in refs["blocks"]]
        except ValueError as exc:
            raise applier.Alarm(["segments"]) from exc
        if not case_id or not _case(anchor.version, actor, export_scope, [case_id]):
            raise applier.Skip("The cited source is unavailable in this case.")
        ids = []
        for uid in block_refs:
            block_id = pk_for_uuid(SourceBlock, uid)
            if block_id is None:
                raise applier.MissingReference("block", SourceBlock, uid)
            ids.append(block_id)
        blocks = anchor.run.blocks.in_bulk(ids)
    else:
        if not _case(anchor.version, actor, export_scope):
            raise applier.Skip("The cited source is unavailable on this copy.")
        ordered = _legacy_blocks(anchor)
        ids = [b.pk for b in ordered]
        blocks = {b.pk: b for b in ordered}
    values["segments"] = [{**s, "block_id": i} for s, i in zip(anchor.segments, ids, strict=True)]
    anchor.segments = values["segments"]
    if not _valid(anchor, blocks):
        raise applier.Alarm(["segments"])
    if pk is not None:
        _repair(pk, values)
    return True
