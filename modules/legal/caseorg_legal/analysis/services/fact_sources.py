"""Read one source window for local fact extraction and recheck it on return."""

from collections.abc import Collection
from dataclasses import dataclass

from django.db.models import Q
from django.db.models.functions import Substr

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope as document_scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from . import fact_grounding as grounding
from .common import AnalysisError

Kind = DocumentVersion.Kind
SOURCE_KINDS = (Kind.PDF, Kind.DOCX, Kind.HTML, Kind.MARKDOWN, Kind.EMAIL, Kind.CHAT)


@dataclass(frozen=True)
class FactSource:
    proceeding_id: int
    version_id: int
    run_id: int
    window: grounding.SourceWindow
    next_start: int | None


def _unavailable() -> AnalysisError:
    return AnalysisError("Source not found or not permitted for local fact extraction.", 404, "source_unavailable")


def changed() -> AnalysisError:
    return AnalysisError("The source reading changed. Start fact extraction again.", 409, "source_changed")


def reading(user, proceeding: Proceeding, *, version_id: int | None = None, label: str = "",
            number: int | None = None, expected_run_id: int | None = None):
    if not getattr(user, "is_active", False) or not getattr(user, "is_authenticated", False):
        raise _unavailable()
    versions = document_scope.all_visible_versions(proceeding).select_related("evidence_item").filter(
        kind__in=SOURCE_KINDS,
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


def source_blocks(version, run):
    blocks = run.blocks.filter(Q(page__isnull=False) | ~Q(block_key="")).exclude(text="")
    if version.kind == Kind.CHAT:
        blocks = blocks.filter(block_type="chat_message")
    return blocks.exclude(pk__in=policy.blocked_blocks(version, run, policy.LOCAL_AI))


def read_window(user, proceeding: Proceeding, *, version_id: int, block_id: int,
                start: int = 0, expected_run_id: int | None = None) -> FactSource:
    """Read one citable block window; never combine text from separate blocks."""
    if type(start) is not int or not 0 <= start < 2**31 - 1:
        raise AnalysisError("Invalid source window offset.")
    version, run = reading(user, proceeding, version_id=version_id, expected_run_id=expected_run_id)
    blocks = source_blocks(version, run).filter(pk=block_id)
    # Fetch only the requested window plus one character to detect whether another window remains.
    fragment = (blocks.annotate(fragment=Substr("text", start + 1, grounding.WINDOW_CHARS + 1))
                .values_list("fragment", flat=True).first())
    if fragment is None:
        raise _unavailable()
    if not fragment:
        raise AnalysisError("No source text at this offset.", 400, "empty_source")
    next_start = start + grounding.WINDOW_STEP if len(fragment) > grounding.WINDOW_CHARS else None
    return FactSource(proceeding.pk, version.pk, run.pk,
                      grounding.SourceWindow(block_id, start, fragment[:grounding.WINDOW_CHARS]), next_start)


def validate_reply(user, proceeding: Proceeding, source: FactSource, output: object, *,
                   example_passages: Collection[str] = ()) -> tuple[grounding.GroundedClaim, ...]:
    """Recheck the reading, permission and words after inference, before trusting any offsets."""
    if proceeding.pk != source.proceeding_id:
        raise _unavailable()
    window = source.window
    fresh = read_window(user, proceeding, version_id=source.version_id, block_id=window.block_id,
                        start=window.start, expected_run_id=source.run_id)
    if fresh.window != window:
        raise changed()
    return grounding.validate_output(fresh.window, output, example_passages=example_passages)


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
            "sent_raw", "sent_at", "tz_status",
        ).first()
        if row and row["sent_raw"]:
            sent = row["sent_at"] if row["tz_status"] == ChatMessage.TzStatus.OK else None
            return {"written": row["sent_raw"], "utc": sent.isoformat() if sent else None,
                    "timezone_status": row["tz_status"]}
    return None
