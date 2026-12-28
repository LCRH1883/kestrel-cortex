"""Carry spreadsheet and section locations by reading UUID and stable keys, never database-local IDs."""

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import UseGrant
from caseorg_core.documents.reading import SECTION_READERS, SHEET_KINDS, reader_kind
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.sync import applier

from .models import Anchor
from .services import MAX_QUOTE_CHARS, MAX_SEGMENTS, verify_anchor
from .spreadsheets import pinned_ranges

CAPABILITY = "sheet-anchors-v1"
READING_CAPABILITY = "reading-anchors-v1"
READINGS = ("ods", *SECTION_READERS)


def _visible(version, policy):
    # Standalone anchors have no case of their own. The linked notes and tasks are scoped separately.
    ids = set(UseGrant.objects.filter(
        status=UseGrant.Status.APPROVED, acquisition__evidence_item_id=version.evidence_item_id,
        acquisition__blob_id=version.blob_id,
    ).values_list("proceeding_id", flat=True))
    if policy is not None:
        ids = {key for key, allowed in policy.cases_in_scope(ids).items() if allowed}
    return any(scope.all_visible_versions(case).filter(pk=version.pk).exists()
               for case in Proceeding.objects.filter(pk__in=ids))


def _local_segments(anchor, *, exporting, section):
    """Resolve only within the exact decoded run. No lookup against the latest generation or by quote."""
    segments = anchor.segments
    if (anchor.kind != Anchor.Kind.TEXT or not anchor.run_id or anchor.run.version_id != anchor.version_id
            or anchor.run.status != ExtractionRun.Status.READY or anchor.rendition_id != anchor.run.rendition_id
            or anchor.page_start is not None or anchor.page_end is not None
            or not isinstance(anchor.quote, str) or not 0 < len(anchor.quote) <= MAX_QUOTE_CHARS
            or not anchor.quote_sha256 or not isinstance(segments, list) or not 0 < len(segments) <= MAX_SEGMENTS):
        return None
    keys = []
    for segment in segments:
        if (not isinstance(segment, dict) or segment.get("page") is not None or segment.get("rects")
                or not isinstance(segment.get("block_key"), str) or not 0 < len(segment["block_key"]) <= 200
                or type(segment.get("start")) is not int or type(segment.get("end")) is not int):
            return None
        keys.append(segment["block_key"])
    # (run, non-empty block_key) is unique. A missing, duplicated or reordered key invalidates the passage.
    blocks = list(SourceBlock.objects.filter(run_id=anchor.run_id, block_key__in=keys).order_by("order"))
    if [b.block_key for b in blocks] != keys:
        return None
    if exporting and any(s.get("block_id") != b.pk for s, b in zip(segments, blocks)):
        return None
    if not exporting:
        anchor.segments = [{**s, "block_id": b.pk} for s, b in zip(segments, blocks)]
    by_id = {b.pk: b for b in blocks}
    if section:
        if any(b.page is not None or b.block_type not in ("paragraph", "heading", "table") for b in blocks):
            return None
    elif not pinned_ranges(anchor, by_id):
        return None
    if verify_anchor(anchor, blocks=by_id)["status"] != "resolved":
        return None
    return anchor.segments


def prepare(anchor, policy, change):
    kind = reader_kind(anchor.version)
    if kind not in (*SHEET_KINDS, *READINGS):
        return True
    if not _visible(anchor.version, policy):
        return False
    segments = _local_segments(anchor, exporting=True, section=kind in SECTION_READERS)
    if segments is None:
        return False
    if kind in READINGS:
        change["reading_anchor"] = kind
    else:
        change["sheet_anchor"] = True
    change["fields"]["segments"] = [{**s, "block_id": None} for s in segments]
    return True


def receive(values, change, policy):
    # Older producers may have supplied an integer. Resolve the same key within the exact run instead.
    tagged = "sheet_anchor" in change or "reading_anchor" in change
    if values.get("kind") != Anchor.Kind.TEXT and not tagged:
        return False
    anchor = Anchor(**values)
    kind = reader_kind(anchor.version) if anchor.version_id else None
    if "sheet_anchor" in change and (kind not in SHEET_KINDS or change["sheet_anchor"] is not True):
        raise applier.Alarm(["sheet_anchor"])
    if "reading_anchor" in change and (kind not in READINGS or change["reading_anchor"] != kind):
        raise applier.Alarm(["reading_anchor"])
    if kind not in (*SHEET_KINDS, *READINGS):
        return False
    if not _visible(anchor.version, policy):
        raise applier.Skip("This reading is unavailable in the selected cases.")
    segments = _local_segments(anchor, exporting=False, section=kind in SECTION_READERS)
    if segments is None:
        raise applier.Alarm(["segments"])
    values["segments"] = segments
    return False
