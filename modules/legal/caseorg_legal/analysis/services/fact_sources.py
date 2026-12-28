"""Read one source window for local fact extraction and recheck it on return."""

import re
from collections.abc import Collection
from dataclasses import dataclass

from django.db.models import Q
from django.db.models.functions import Substr
from openpyxl.utils import get_column_letter

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run
from caseorg_core.citations.spreadsheets import cell_ranges
from caseorg_core.documents import scope as document_scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.reading import SHEET_KINDS as SPREADSHEET_KINDS
from caseorg_core.documents.reading import is_spreadsheet
from caseorg_core.extraction.vendor_formats import ODS_MEDIA, ODT_MEDIA, RTF_MEDIA
from caseorg_core.review import policy

from . import fact_fields, fact_grounding as grounding, sheet_interpretation
from .common import AnalysisError

Kind = DocumentVersion.Kind
SPREADSHEET_OTHER_MEDIA = (ODS_MEDIA,)
TEXT_OTHER_MEDIA = (ODT_MEDIA, RTF_MEDIA)
_LITERAL_ODS_TYPES = ("string", "float", "currency", "percentage", "date", "time", "boolean")
SOURCE_KINDS = (Kind.PDF, Kind.DOCX, Kind.HTML, Kind.MARKDOWN, Kind.EMAIL, Kind.CHAT, *SPREADSHEET_KINDS)


def _is_ods(version: DocumentVersion) -> bool:
    return version.kind == Kind.OTHER and version.blob.media_type in SPREADSHEET_OTHER_MEDIA


@dataclass(frozen=True)
class FactSource:
    proceeding_id: int
    version_id: int
    run_id: int
    window: grounding.SourceWindow
    next_start: int | None
    context: tuple[tuple[str, str | None], ...] = ()
    kind: str = ""


def _unavailable() -> AnalysisError:
    return AnalysisError("Source not found or not permitted for local fact extraction.", 404, "source_unavailable")


def changed() -> AnalysisError:
    return AnalysisError("The source reading changed. Start fact extraction again.", 409, "source_changed")


def reading(user, proceeding: Proceeding, *, version_id: int | None = None, label: str = "",
            number: int | None = None, expected_run_id: int | None = None):
    if not getattr(user, "is_active", False) or not getattr(user, "is_authenticated", False):
        raise _unavailable()
    versions = document_scope.all_visible_versions(proceeding).select_related("evidence_item", "blob").filter(
        Q(kind__in=SOURCE_KINDS) | Q(kind=Kind.OTHER, blob__media_type__in=(*SPREADSHEET_OTHER_MEDIA, *TEXT_OTHER_MEDIA)),
    )
    selection = {"pk": version_id} if version_id is not None else {"evidence_item__label": label, "number": number}
    version = versions.filter(**selection).first()
    if version is None or not ai_scope.is_version_allowed(user, version, proceeding, policy.LOCAL_AI):
        raise _unavailable()

    run = current_run(version)
    if expected_run_id is not None and (run is None or run.pk != expected_run_id):
        raise changed()
    if run is None:
        raise AnalysisError("No ready reading for this source.", 409, "source_not_ready")
    return version, run


def source_blocks(version, run, proceeding):
    blocks = run.blocks.filter(Q(page__isnull=False) | ~Q(block_key="")).exclude(text="")
    # Word pages are display copies, including revision marks. Only cite the source sections.
    if version.kind == Kind.DOCX:
        blocks = blocks.filter(page__isnull=True).exclude(block_type__in=("footnote", "endnote", "comment"))
    if version.kind in (Kind.HTML, Kind.MARKDOWN):
        blocks = blocks.exclude(block_type__in=("quote", "preformatted"))
    if version.kind == Kind.HTML:
        # Earlier HTML readings did not mark descendants of blockquote as quotes.
        blocks = blocks.exclude(block_key__regex=r"/blockquote(/|\[|#|$)")
    if is_spreadsheet(version):
        blocks = blocks.filter(block_type="sheet_row", page__isnull=True).exclude(block_key="")
    if version.kind == Kind.CHAT:
        blocks = blocks.filter(block_type="chat_message")
        excluded = ai_scope.out_of_case_scope_query(proceeding)
        if excluded is not None:
            blocks = blocks.exclude(pk__in=excluded)
    return blocks.exclude(pk__in=policy.blocked_blocks(version, run, policy.LOCAL_AI))


def _context(blocks, target):
    """Only contiguous, permitted predecessors in the same reading, never across a gap."""
    if target is None:
        return ()
    order, sender = target
    previous = []
    neighbors = (blocks.filter(order__gte=order - 2, order__lt=order).order_by("-order")
                 .annotate(body=Substr("text", 1, 401)).values_list("order", "chat_message__sender", "body"))
    for seq, name, text in neighbors:
        if seq != order - len(previous) - 1 or not name or len(text) > 400:
            break
        previous.append((name, text))
    return (*reversed(previous), (sender, None)) if sender else ()


_SHORT_TITLE = re.compile(r"(?:[A-Z][a-z]+(?: (?:[A-Za-z]+|&)){1,5}|[가-힣]+(?: [가-힣]+){1,5})")
_QUALIFICATION = re.compile(
    r"\b(?:if|unless|when|pending|subject|not|never|without|after|before|denied|said|example|hypothetical|alleged|disputed|draft|unconfirmed)\b"
    r"|(?:면|다면|경우|아니|않|없|말했다|예시|가정)", re.I,
)


def _paragraph_end(fragment: str) -> int | None:
    """Split at a complete OCR paragraph, retaining introductions and qualifications."""
    start = 0
    headings = True
    for gap in re.finditer(r"\n\n(?=\S)", fragment):
        paragraph = fragment[start:gap.start()]
        if paragraph.endswith((".", "!", "?", "。", "！", "？")):
            return gap.start()
        # A short heading can otherwise get misread as the actor. Require a
        # standalone, unqualified declaration immediately below it.
        headings = (headings and gap.start() <= 120 and not _QUALIFICATION.search(paragraph)
                    and (_SHORT_TITLE.fullmatch(paragraph) or re.fullmatch(r"[A-Z][a-z]{2,16}|[가-힣]{2,8}", paragraph)))
        if headings:
            following = fragment[gap.end():].partition("\n\n")[0]
            if fact_fields.literal_event(following):
                return gap.start()
        start = gap.end()
    return None


def _sheet_window(version, block, start):
    """Expose one published literal cell; row delimiters and neighbors stay outside the prompt."""
    if not cell_ranges(block, 0, len(block.text)):
        raise changed()
    geometry = block.geometry
    attributes = geometry.get("attributes")
    if not isinstance(attributes, dict):
        raise changed()
    eligible = []
    for column, (left, right) in enumerate(geometry["cells"], 1):
        if right - left > grounding.WINDOW_CHARS:
            continue
        text = block.text[left:right]
        if not text.strip() or text.lstrip().startswith("="):
            continue
        if version.kind == Kind.XLSX or _is_ods(version):
            attr = attributes.get(get_column_letter(column))
            allowed_types = _LITERAL_ODS_TYPES if _is_ods(version) else ("s", "inlineStr", "str", "n", "d", "b")
            if (not isinstance(attr, dict) or attr.get("hidden")
                    or attr.get("type") not in allowed_types
                    or "cache_state" in attr or "cached" in attr):
                continue
        eligible.append((left, text))
    candidates = [(left, text) for left, text in eligible if left >= start]
    if start and (not candidates or candidates[0][0] != start):
        raise changed()
    left, text = candidates[0] if candidates else (0, "")
    next_start = candidates[1][0] if len(candidates) > 1 else None
    return grounding.SourceWindow(block.pk, left, text), next_start


def _sheet_context(permitted, block, window: grounding.SourceWindow) -> tuple[tuple[str, str | None], ...]:
    """Build read-only header + sibling row context for a non-header spreadsheet data cell."""
    if not window.text:
        return ()
    geometry = block.geometry
    col_index = next(
        (idx for idx, (left, right) in enumerate(geometry["cells"], 1) if left == window.start and right > left),
        None,
    )
    if col_index is None:
        return ()
    sheet = geometry["sheet"]
    target_row = geometry["row"]
    sheet_blocks = permitted.filter(block_key__startswith=f"s{sheet}:")
    region_start_order = block.order
    prev_row = target_row
    for order, key in (
        sheet_blocks.filter(order__lt=block.order)
        .order_by("-order")
        .values_list("order", "block_key")
        .iterator(chunk_size=256)
    ):
        _, _, row_part = key.partition(":r")
        if not row_part.isdigit():
            break
        cur_row = int(row_part)
        if prev_row - cur_row > 1:
            break
        region_start_order = order
        prev_row = cur_row
    head = []
    last_row = None
    for candidate in (
        sheet_blocks.filter(order__gte=region_start_order)
        .order_by("order")
        .only("pk", "order", "text", "geometry", "block_key", "block_type", "heading_path")[:8]
    ):
        row_num = candidate.geometry.get("row") if isinstance(candidate.geometry, dict) else None
        if type(row_num) is not int:
            break
        if last_row is not None and row_num - last_row > 1:
            break
        head.append(candidate)
        last_row = row_num
    regions = sheet_interpretation.interpret_sheet(head)
    if not regions:
        return ()
    region = regions[0]
    headers = region["column_headers"]
    header_rows = region["header_rows"]
    if not headers or not header_rows or target_row <= header_rows[-1]:
        return ()
    interpreted = sheet_interpretation.interpret_sheet_block(block, headers)
    return sheet_interpretation.cell_context_tuples(interpreted, col_index)


def read_window(user, proceeding: Proceeding, *, version_id: int, block_id: int,
                start: int = 0, expected_run_id: int | None = None) -> FactSource:
    """Read one citable block window; never combine text from separate blocks."""
    if type(start) is not int or not 0 <= start < 2**31 - 1:
        raise AnalysisError("Invalid source window offset.")
    version, run = reading(user, proceeding, version_id=version_id, expected_run_id=expected_run_id)
    permitted = source_blocks(version, run, proceeding)
    blocks = permitted.filter(pk=block_id)
    if is_spreadsheet(version):
        block = blocks.only("text", "geometry", "block_key", "block_type", "order", "heading_path").first()
        if block is None:
            raise _unavailable()
        window, next_start = _sheet_window(version, block, start)
        context = _sheet_context(permitted, block, window)
        source_kind = ODS_MEDIA if _is_ods(version) else version.kind
        return FactSource(proceeding.pk, version.pk, run.pk, window, next_start, context, kind=source_kind)
    # Fetch only the requested window plus one character to detect whether another window remains.
    row = (blocks.annotate(fragment=Substr("text", start + 1, grounding.WINDOW_CHARS + 1))
           .values_list("fragment", "origin").first())
    if row is None:
        raise _unavailable()
    fragment, origin = row
    if not fragment:
        raise AnalysisError("No source text at this offset.", 400, "empty_source")
    next_start = start + grounding.WINDOW_STEP if len(fragment) > grounding.WINDOW_CHARS else None
    if version.kind == Kind.PDF and origin == "ocr":
        end = _paragraph_end(fragment)
        if end is not None:
            fragment, next_start = fragment[:end], start + end + 2
    context = ()
    if version.kind == Kind.CHAT and start == 0:
        target = blocks.values_list("order", "chat_message__sender").first()
        context = _context(permitted, target)
    return FactSource(proceeding.pk, version.pk, run.pk,
                      grounding.SourceWindow(block_id, start, fragment[:grounding.WINDOW_CHARS]), next_start, context)


def validate_reply(user, proceeding: Proceeding, source: FactSource, output: object, *,
                   example_passages: Collection[str] = ()) -> tuple[grounding.GroundedClaim, ...]:
    """Recheck the reading, permission and words after inference, before trusting any offsets."""
    if proceeding.pk != source.proceeding_id:
        raise _unavailable()
    window = source.window
    fresh = read_window(user, proceeding, version_id=source.version_id, block_id=window.block_id,
                        start=window.start, expected_run_id=source.run_id)
    if fresh != source:
        raise changed()
    spreadsheet = fresh.kind in (*SPREADSHEET_KINDS, *SPREADSHEET_OTHER_MEDIA)
    return grounding.validate_output(fresh.window, output, example_passages=example_passages, exact_spans=spreadsheet)


def message_date(anchor) -> dict | None:
    """Read message metadata only after the caller has authorized the anchor."""
    if anchor.version.kind == Kind.EMAIL:
        from caseorg_core.correspondence.models import EmailMessage

        row = EmailMessage.objects.filter(native_version=anchor.version,
                                          correspondence__evidence_item_id=anchor.version.evidence_item_id,
                                          parse_status__in=("parsed", "partial")).values(
            "correspondence__sent_at_raw", "correspondence__sent_at",
        ).first()
        if row and row["correspondence__sent_at_raw"]:
            sent = row["correspondence__sent_at"]
            return {"written": row["correspondence__sent_at_raw"],
                    "utc": sent.isoformat() if sent else None, "timezone_status": None}
    if anchor.version.kind == Kind.CHAT:
        from caseorg_core.chats.models import ChatMessage

        row = ChatMessage.objects.filter(run_id=anchor.run_id, block_id=anchor.segments[0]["block_id"]).values(
            "sent_raw", "sent_at", "tz_status", "sender",
        ).first()
        if row and row["sent_raw"]:
            sent = row["sent_at"] if row["tz_status"] == ChatMessage.TzStatus.OK else None
            return {"written": row["sent_raw"], "sender": row["sender"], "utc": sent.isoformat() if sent else None,
                    "timezone_status": row["tz_status"]}
    return None
