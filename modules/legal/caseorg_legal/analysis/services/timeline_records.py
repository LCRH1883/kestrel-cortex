"""Scoped records for the document and court procedure timeline lenses."""

from datetime import date, datetime
from urllib.parse import quote

from django.db.models import Q

from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.services.visibility import mailbox
from caseorg_core.documents import scope

from ...register.correspondence_access import visible_entries
from ...register.services import court_timeline
from ...register.visibility import permitted_pleading_versions


def record_rows(proceeding, lens):
    base = f"/c/{quote(proceeding.code, safe='')}"
    if lens == "procedure":
        for row in court_timeline(proceeding)["items"]:
            day = date.fromisoformat(row["event_date"]) if row["event_date"] else None
            label = row["title"] or row["family_label"] or row["event_kind_label"]
            yield {
                "id": f"procedure:{row['id']}", "group": "procedure", "label": label,
                "day": day, "time": row["event_time"], "timezone": row["timezone"],
                "status": f"{row['event_kind_label']} · {row['certainty_label']}",
                "uncertain": row["certainty"] != "confirmed",
                "href": f"{base}/documents/{row['family_id']}" if row["family_id"] else f"{base}/court-timeline",
            }
        return
    versions = permitted_pleading_versions(proceeding).select_related("family")
    for version in versions:
        yield {
            "id": f"document:{version.id}", "group": "documents",
            "label": f"{version.family.display_label} · v{version.version_number}",
            "day": version.meaningful_date, "status": version.get_date_kind_display(),
            "href": f"{base}/documents/{version.family_id}",
        }
    letters = visible_entries(proceeding).filter(
        Q(promoted_evidence__isnull=True) | Q(promoted_evidence__in=scope.visible_items(proceeding)),
    ).exclude(source_email__in=mailbox(proceeding).values("evidence_item"))  # listed below, as the email itself
    for letter in letters:
        yield {
            "id": f"letter:{letter.id}", "group": "letters", "label": letter.subject,
            "day": letter.correspondence_date, "status": letter.get_status_display(),
            "href": f"{base}/correspondence/letter-{letter.id}",
        }
    for message in mailbox(proceeding).select_related("evidence_item"):
        precision = message.date_precision
        try:
            reported = (
                datetime.fromisoformat(message.sent_at_reported)
                if precision != Correspondence.Precision.UNKNOWN else None
            )
        except ValueError:
            reported = None
        timed = reported and precision in (Correspondence.Precision.MINUTE, Correspondence.Precision.SECOND)
        yield {
            "id": f"message:{proceeding.code}:{message.id}", "group": "letters",
            "label": message.subject or message.evidence_item.label,
            "day": reported.date() if reported else None,
            "time": reported.time().isoformat(timespec=precision + "s") if timed else None,
            "timezone": reported.strftime("%z") if timed else "",
            "status": "Reported sent date" if reported else "Sent date unknown",
            "href": f"{base}/correspondence/{quote(message.evidence_item.label, safe='')}",
        }
