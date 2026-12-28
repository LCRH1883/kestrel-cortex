"""Scope case mail and its attachment metadata to the exact versions being displayed."""

from django.db.models import CharField, Count, Exists, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Cast, Concat

from caseorg_core.documents import scope
from caseorg_core.documents.models import FamilyLink

from ..models import AttachmentLetterChoice, Correspondence, MimePart
from .ingest import AREA


def mailbox(proceeding):
    """The messages and letters filed in the case mailbox."""
    return messages(proceeding).filter(evidence_item__area=AREA)


def messages(proceeding):
    """Every visible message, also those kept as evidence.

    Letters use item visibility. Parsed messages require the version that supplied the headers."""
    return Correspondence.objects.filter(
        Q(email__isnull=True, evidence_item__in=scope.visible_items(proceeding))
        | Q(email__native_version__in=scope.all_visible_versions(proceeding),
            email__native_version__evidence_item_id=F("evidence_item_id"))
    )


def child_links(proceeding):
    """The caller scopes the parent. A different version of the child grants no access here."""
    return FamilyLink.objects.filter(
        child_version__evidence_item_id=F("child_item_id"),
        child_version__in=scope.all_visible_versions(proceeding),
    )


def _part_links(proceeding):
    return child_links(proceeding).filter(
        parent_version_id=OuterRef("message__native_version_id"),
        locator=OuterRef("path"),
        child_item_id=OuterRef("child_item_id"),
    )


def linked_parts(proceeding):
    """Apply the same ancestor visibility to filenames, counts and letter results."""
    hidden = MimePart.objects.filter(
        message_id=OuterRef("message_id"), child_item__isnull=False,
    ).exclude(Exists(_part_links(proceeding))).annotate(
        candidate=Cast(OuterRef("path"), CharField()),
    ).filter(candidate__startswith=Concat("path", Value(".")))
    return MimePart.objects.filter(
        Exists(_part_links(proceeding)), child_item__isnull=False,
    ).exclude(Exists(hidden))


def letter_parts(proceeding):
    """Visible attachments explicitly marked or recognized by document filename."""
    choice = AttachmentLetterChoice.objects.filter(proceeding=proceeding, part_id=OuterRef("pk"))
    return linked_parts(proceeding).filter(role=MimePart.Role.ATTACHMENT).annotate(
        manual_letter=Subquery(choice.values("is_letter")[:1]),
    ).filter(
        Q(manual_letter=True) | Q(manual_letter__isnull=True, filename__iregex=r"(^|[^a-z])(letters?|ltr|correspondence)([^a-z].*)?\.(pdf|docx?|rtf|odt|txt|tiff?|png|jpe?g)$")
    )


def attached_letters(proceeding, message_ids):
    links = _part_links(proceeding)
    parts = letter_parts(proceeding).filter(message_id__in=message_ids).annotate(
        label=F("child_item__label"),
        version=Subquery(links.values("child_version__number")[:1]),
        kind=Subquery(links.values("child_version__kind")[:1]),
    ).values("message_id", "path", "filename", "label", "version", "kind")
    grouped = {}
    for part in parts:
        grouped.setdefault(part.pop("message_id"), []).append(part)
    return grouped


def attachment_counts(proceeding, message_ids):
    attachments = linked_parts(proceeding).filter(
        message_id__in=message_ids, role__in=[MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE],
    )
    return dict(attachments.order_by().values_list("message_id").annotate(total=Count("pk")))


def parts(proceeding, msg):
    """Omit descendants of a hidden MIME container even if they have no file of their own."""
    parts = list(msg.parts.select_related("child_item", "parent").order_by("order"))
    visible = set(linked_parts(proceeding).filter(message=msg).values_list("pk", flat=True))
    hidden = {p.path for p in parts if p.child_item_id and p.pk not in visible}
    return [p for p in parts if not any(p.path == path or p.path.startswith(path + ".") for path in hidden)]
