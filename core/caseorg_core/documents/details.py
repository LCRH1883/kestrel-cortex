"""Evidence details (CF3): what the user says about a document, plus what email and chat records already say.

- ``stored``: the user's own values (``EvidenceDetails``), one row per item, made on the first save. The document
  date itself is ``EvidenceItem.document_date`` (also read by production); ``EvidenceDetails`` keeps only how
  precise that date is (day, month or year), for display.
- ``derived``: for an email or a chat, the sender, recipients, date and custodian come from the correspondence and
  chat records and are shown read-only ("from the email"). They are never copied into ``EvidenceDetails``.
- ``effective``: what the list and the panel show, derived values first.

Saving details never touches a file, a version or a hash. Callers pass items already scoped through
``documents.scope``; nothing here widens what a proceeding may see.
"""

from __future__ import annotations

import datetime as dt

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions

from .details_models import EvidenceDetails

TEXT_FIELDS = ("document_type", "author", "custodian", "document_number", "source_folder", "memo")
FIELDS = ("document_date", "date_precision", "recipients", *TEXT_FIELDS)
# Fields an email or a chat already answers; they cannot be typed over for those items.
DERIVED_FIELDS = ("document_date", "date_precision", "author", "recipients", "custodian")
MAX_LENGTH = {"document_type": 80, "author": 300, "custodian": 200, "document_number": 80, "source_folder": 1000}
PRECISIONS = set(EvidenceDetails.Precision.values)


class DetailsError(ValueError):
    pass


def empty() -> dict:
    return {"document_date": None, "date_precision": "day", "recipients": [], **{f: "" for f in TEXT_FIELDS}}


def stored_values(row: EvidenceDetails | None, item) -> dict:
    """The user's values for ``item``: the date from the item, everything else from its details row (if any)."""
    date = item.document_date.isoformat() if item.document_date else None
    if row is None:
        return {**empty(), "document_date": date}
    return {
        "document_date": date,
        "date_precision": row.date_precision,
        "recipients": list(row.recipients or []),
        **{f: getattr(row, f) for f in TEXT_FIELDS},
    }


def stored_for(item_ids) -> dict[int, EvidenceDetails]:
    return {row.evidence_item_id: row for row in EvidenceDetails.objects.filter(evidence_item_id__in=list(item_ids))}


# ------------------------------------------------------------------ derived from emails and chats


def derived_for(items) -> dict[int, dict]:
    """{item id: {"from": "email"|"chat", field: value}} for the emails and chats among ``items``."""
    items = list(items)
    ids = [i.pk for i in items]
    out: dict[int, dict] = {}
    if not ids:
        return out
    # Imported lazily: correspondence and chats build on documents, not the reverse.
    from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant

    mails = Correspondence.objects.filter(evidence_item_id__in=ids).prefetch_related("participants")
    for mail in mails:
        people = list(mail.participants.all())
        name = lambda p: p.display_name or p.address  # noqa: E731
        author = next((name(p) for p in people if p.role == CorrespondenceParticipant.Role.FROM), "")
        recipients = [name(p) for p in people if p.role in ("to", "cc", "bcc")]
        out[mail.evidence_item_id] = {
            "from": mail.type if mail.type in ("email", "letter", "fax") else "email",
            "document_date": mail.sent_at.date().isoformat() if mail.sent_at else None,
            "date_precision": "day",
            "author": author,
            "recipients": recipients,
            "custodian": mail.custodian,
        }
    from caseorg_core.chats.models import ChatParticipant, ChatSource

    chat_ids = [i for i in ids if i not in out]
    sources = (
        ChatSource.objects.filter(version__evidence_item_id__in=chat_ids)
        .select_related("version")
        .order_by("version__evidence_item_id", "-version__number")
    )
    latest: dict[int, ChatSource] = {}
    for source in sources:
        latest.setdefault(source.version.evidence_item_id, source)
    run_ids = [s.current_run_id for s in latest.values() if s.current_run_id]
    people: dict[int, list[str]] = {}
    for p in ChatParticipant.objects.filter(run_id__in=run_ids).order_by("run_id", "-message_count", "name"):
        people.setdefault(p.run_id, []).append(p.name)
    for item_id, source in latest.items():
        out[item_id] = {
            "from": "chat",
            "document_date": source.coverage_start.date().isoformat() if source.coverage_start else None,
            "date_precision": "day",
            "author": source.self_name,
            "recipients": [n for n in people.get(source.current_run_id, []) if n != source.self_name],
            "custodian": source.self_name,
        }
    return out


def effective(stored: dict, derived: dict | None) -> dict:
    values = dict(stored)
    if derived:
        for field in DERIVED_FIELDS:
            values[field] = derived.get(field, values[field])
    return values


# ------------------------------------------------------------------ list columns


def summaries(proceeding, items) -> dict[int, dict]:
    """The columns the Files table shows for each item: effective details, events count and exhibit."""
    items = list(items)
    ids = [i.pk for i in items]
    rows = stored_for(ids)
    derived = derived_for(items)
    events = event_counts(proceeding, ids)
    from . import item_columns

    extra = item_columns.extra(proceeding, items)
    out = {}
    for item in items:
        values = effective(stored_values(rows.get(item.pk), item), derived.get(item.pk))
        out[item.pk] = {
            "details": {k: values[k] for k in (
                "document_date", "date_precision", "document_type", "author", "document_number", "source_folder",
            )},
            "events": events.get(item.pk, 0),
            **extra.get(item.pk, {}),
        }
    return out


def event_counts(proceeding, item_ids) -> dict[int, int]:
    """{item id: number of this case's events with an account citing the item}, directly or through a use."""
    from django.db.models import Q

    from caseorg_core.chronology.models import EventAccount

    ids = list(item_ids)
    if not ids:
        return {}
    accounts = EventAccount.objects.filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding),
        event__links__proceeding=proceeding,
    )
    pairs: set[tuple[int, int]] = set()
    for path in ("anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item"):
        pairs |= set(accounts.filter(**{f"{path}__in": ids}).values_list(path, "event_id").distinct())
    counts: dict[int, int] = {}
    for item_id, _event in pairs:
        counts[item_id] = counts.get(item_id, 0) + 1
    return counts


# ------------------------------------------------------------------ saving


def clean(changes: dict, *, partial: bool = True) -> dict:
    """Validate a change set; returns only known fields, normalised. Raises DetailsError."""
    if not isinstance(changes, dict):
        raise DetailsError("Send the details as an object.")
    unknown = set(changes) - set(FIELDS)
    if unknown:
        raise DetailsError(f"Unknown detail: {', '.join(sorted(unknown))}.")
    out = {}
    for field, value in changes.items():
        if field == "document_date":
            if value in (None, ""):
                out[field] = None
                continue
            try:
                out[field] = dt.date.fromisoformat(str(value)).isoformat()
            except ValueError as exc:
                raise DetailsError("Document date must be a date (YYYY-MM-DD).") from exc
        elif field == "date_precision":
            if value not in PRECISIONS:
                raise DetailsError("Date precision must be day, month or year.")
            out[field] = value
        elif field == "recipients":
            if isinstance(value, str):
                value = [v for v in (s.strip() for s in value.replace(";", "\n").split("\n")) if v]
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise DetailsError("Recipients must be a list of names.")
            if len(value) > 200:
                raise DetailsError("At most 200 recipients.")
            out[field] = [v.strip()[:300] for v in value if v.strip()]
        else:
            if value is None:
                value = ""
            if not isinstance(value, str):
                raise DetailsError(f"{field.replace('_', ' ').capitalize()} must be text.")
            value = value.strip()
            limit = MAX_LENGTH.get(field)
            if limit and len(value) > limit:
                raise DetailsError(f"{field.replace('_', ' ').capitalize()} is longer than {limit} characters.")
            out[field] = value
    return out


def apply(item, changes: dict, *, user, proceeding=None, derived: dict | None = None) -> tuple[dict, dict]:
    """Save cleaned ``changes`` on ``item``. Returns (before, after) for the fields that changed.

    Fields an email or chat already answers are left alone for those items (they are not in the result)."""
    if derived:
        changes = {k: v for k, v in changes.items() if k not in DERIVED_FIELDS}
    with transaction.atomic():
        locked = type(item).objects.select_for_update().only("pk", "document_date").get(pk=item.pk)
        row = EvidenceDetails.objects.select_for_update().filter(evidence_item=item).first()
        current = stored_values(row, locked)
        before, after = {}, {}
        for field, value in changes.items():
            if current[field] != value:
                before[field], after[field] = current[field], value
        if not after:
            return {}, {}
        if "document_date" in after:
            value = after["document_date"]
            item.document_date = locked.document_date = dt.date.fromisoformat(value) if value else None
            locked.save(update_fields=["document_date"])
        rest = {k: v for k, v in after.items() if k != "document_date"}
        if rest:
            if row is None:
                row = EvidenceDetails(evidence_item=item)
            for field, value in rest.items():
                setattr(row, field, value)
            row.updated_by = user
            row.save()
        audit.record(user, actions.EVIDENCE_DETAILS_CHANGED, target=item, proceeding=proceeding,
                     detail={"fields": sorted(after)})
    return before, after


def dismiss(item, fingerprint: str, *, user) -> None:
    with transaction.atomic():
        row, _ = EvidenceDetails.objects.select_for_update().get_or_create(evidence_item=item)
        if fingerprint not in row.dismissed_suggestions:
            row.dismissed_suggestions = [*row.dismissed_suggestions, fingerprint][-50:]
            row.updated_by = user
            row.save(update_fields=["dismissed_suggestions", "updated_by", "updated_at"])
