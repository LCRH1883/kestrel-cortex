"""Pin a catalog visit and resolve it against the same local WACZ bytes used for replay."""

from .documents.scope import SourceUnavailable
from .original_models import Acquisition, SourceAnchor
from .wacz_format import MAX_ARCHIVE, WaczError, read_wacz
from .wacz_render import selected_response


def is_archive_source(source):
    return (source.kind == Acquisition.Kind.WACZ
            or (source.kind == Acquisition.Kind.FILE and source.filename.lower().endswith(".wacz")))


def _capture_fields(archive, page):
    response, _, _ = selected_response(archive, page)
    return {"archive_url": page.url, "archive_captured_at": page.captured_at,
            "archive_response_at": response.captured_at if response is not None else None}


def capture_catalog(stream):
    try:
        archive = read_wacz(stream.read(MAX_ARCHIVE + 1))
    except WaczError as exc:
        raise SourceUnavailable("The preserved archive catalog could not be verified.") from exc
    # Keep only locators when checking multiple anchors, never the expanded archive payloads.
    return {page.number: _capture_fields(archive, page) for page in archive.pages}


def check_capture(anchor, fields):
    if (not fields or anchor.quote or not is_archive_source(anchor.acquisition)
            or any(getattr(anchor, name) != value for name, value in fields.items())):
        raise SourceUnavailable("The saved archive capture could not be verified against its preserved page.")


def pin_capture(source, archive, page):
    """Reuse one anchor per visit while the caller holds the investigation lock and verified archive."""
    fields = _capture_fields(archive, page)
    anchor, _ = SourceAnchor.objects.get_or_create(acquisition=source, kind="wacz", page=page.number, defaults=fields)
    check_capture(anchor, fields)
    return anchor
