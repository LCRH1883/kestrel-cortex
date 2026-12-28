from django.apps import AppConfig

DATED_NOTES_CAPABILITY = "dated-notes-v1"


def has_note_date(change: dict) -> bool:
    """A copy without the column would accept the note, drop its date, and later send the empty date back."""
    return change.get("model") == "drafts.WorkingDocument" and bool((change.get("fields") or {}).get("noted_at"))


class DraftsConfig(AppConfig):
    name = "caseorg_core.drafts"
    label = "drafts"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from caseorg_core.sync import hooks

        hooks.register_capability(DATED_NOTES_CAPABILITY, required_for=has_note_date)

        from django.db.models import Count, F

        from caseorg_core.citations import ocr_review
        from caseorg_core.documents import item_uses

        from . import file_places as draft_places
        from . import uses
        from .models import DocumentSourceLink

        def draft_link_counts(proceeding, anchor_ids: set[int]) -> dict[int, int]:
            if not anchor_ids:
                return {}
            rows = (
                DocumentSourceLink.objects.filter(
                    revision__document__proceeding=proceeding,
                    revision_id=F("revision__document__head_id"),
                    anchor_id__in=anchor_ids,
                )
                .values("anchor_id")
                .annotate(count=Count("id", distinct=True))
            )
            return {row["anchor_id"]: row["count"] for row in rows}

        ocr_review.register_readonly_usage("draft_links", draft_link_counts)
        # Where a file is used; ``places`` names the drafts in Diagnostics when a file has a problem.
        item_uses.register("drafts", uses.shown, order=80, places=draft_places.places)
