"""Choose a reader from the stored kind and verified media type, never a filename."""

from django.db.models import Q

from .detect import ODS_MEDIA, ODT_MEDIA, RTF_MEDIA
from .models import DocumentVersion

Kind = DocumentVersion.Kind
SHEET_KINDS = (Kind.XLSX, Kind.CSV)
SECTION_READERS = ("odt", "rtf")
OTHER_READERS = {ODS_MEDIA: "ods", ODT_MEDIA: "odt", RTF_MEDIA: "rtf"}


def reader_kind(version: DocumentVersion) -> str:
    if version.kind == Kind.OTHER:
        return OTHER_READERS.get(version.blob.media_type, Kind.OTHER)
    return version.kind


def is_sheet_format(kind: str, media_type: str) -> bool:
    return kind in SHEET_KINDS or (kind == Kind.OTHER and media_type == ODS_MEDIA)


def is_spreadsheet(version: DocumentVersion) -> bool:
    return is_sheet_format(version.kind, version.blob.media_type if version.kind == Kind.OTHER else "")


def spreadsheet_filter(prefix: str = "") -> Q:
    return Q(**{prefix + "kind__in": SHEET_KINDS}) | Q(**{
        prefix + "kind": Kind.OTHER, prefix + "blob__media_type": ODS_MEDIA,
    })
