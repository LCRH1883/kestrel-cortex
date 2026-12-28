"""Case-scoped selectors shared by mailbox and global search."""

import re

from django.db.models import Exists, OuterRef, Q

from caseorg_core.documents import scope
from caseorg_core.review.models import ItemTag

from ..parsers.eml import normalize_id
from . import visibility

OPERATORS = ("thread", "messageid", "tag", "production", "binder", "bates")
_version_selectors = {}


def register_version_selector(name, selector):
    """Register a product's selector returning exact matched version IDs."""
    _version_selectors[name] = selector


def validate(name, value):
    if name == "thread" and not re.fullmatch(r"[1-9][0-9]{0,17}", value):
        return "thread: requires a recorded conversation number."
    if name == "messageid" and (len(value.strip("<>")) > 900 or
                                not re.fullmatch(r"(?:<[^<>\s]+>|[^<>\s]+)", value)):
        return "messageid: requires one exact message-header identifier."
    if name == "production" and value.casefold() == "approved":
        return "Use production:frozen for finalized editions, production:draft or production:sent."
    if name in {"production", "binder", "bates"} and name not in _version_selectors:
        return f"{name}: is unavailable here."
    return ""


def apply(proceeding, filters, mailbox):
    """Intersect filters on the scoped mailbox or the scoped evidence versions."""
    qs = visibility.mailbox(proceeding) if mailbox else scope.all_visible_versions(proceeding)
    for name, value in filters:
        if name in {"thread", "messageid"}:
            if not mailbox:
                return qs.none()
            field = "email__conversation_id" if name == "thread" else "email__message_id"
            qs = qs.filter(**{field: int(value) if name == "thread" else normalize_id(value)})
        elif name == "tag":
            tags = ItemTag.objects.filter(item_id=OuterRef("evidence_item_id"), tag__name__iexact=value).filter(
                Q(proceeding=proceeding) | Q(proceeding__isnull=True)
            )
            qs = qs.filter(Exists(tags))
        else:
            versions = _version_selectors[name](proceeding, value)
            qs = with_versions(proceeding, qs, versions) if mailbox else qs.filter(pk__in=versions)
    return qs


def with_versions(proceeding, messages, versions):
    """Messages whose own file, or a visible attachment, is one of these document versions."""
    attachments = visibility.linked_parts(proceeding).filter(
        message__correspondence_id=OuterRef("pk"),
    ).filter(Exists(visibility.child_links(proceeding).filter(
        parent_version_id=OuterRef("message__native_version_id"),
        locator=OuterRef("path"),
        child_item_id=OuterRef("child_item_id"),
        child_version_id__in=versions,
    )))
    non_email = scope.all_visible_versions(proceeding).filter(
        pk__in=versions, evidence_item_id=OuterRef("evidence_item_id"),
    )
    return messages.filter(
        Q(email__native_version_id__in=versions) | Exists(attachments)
        | Q(email__isnull=True) & Exists(non_email)
    )
