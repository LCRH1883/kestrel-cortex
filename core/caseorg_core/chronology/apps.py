from django.apps import AppConfig

# Changes an older copy would store wrongly: it would drop the fields and show an archived, merged or qualified
# event as a plain one, or have no table for event tags. Such a copy is not sent them until it is updated.
GRID_CAPABILITY = "chronology-grid-v1"


def needs_grid(change: dict) -> bool:
    model = change.get("model")
    if model == "chronology.EventTag":
        return True
    if model not in ("chronology.Event", "chronology.EventAccount"):
        return False
    fields = change.get("fields") or {}
    return bool(
        fields.get("archived_at") or fields.get("merged_into") or fields.get("notes")
        or fields.get("date_qualifier") not in (None, "on") or fields.get("manual_order") is not None
    )


class ChronologyConfig(AppConfig):
    name = "caseorg_core.chronology"
    label = "chronology"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from django.db.models import Count

        from caseorg_core.citations import ocr_review
        from caseorg_core.documents import item_uses
        from caseorg_core.documents.view_order import OrderedRows
        from caseorg_core.platform import saved_views
        from caseorg_core.sync import hooks
        from caseorg_core.sync.conflict_merge import DATE

        from . import grid, uses
        from .models import Event, EventAccount, EventRelation, RelationSource

        def shared_account_counts(proceeding, anchor_ids: set[int]) -> dict[int, int]:
            if not anchor_ids:
                return {}
            rows = (
                EventAccount.objects.filter(
                    proceeding__isnull=True,
                    event__links__proceeding=proceeding,
                    anchor_id__in=anchor_ids,
                )
                .values("anchor_id")
                .annotate(count=Count("id", distinct=True))
            )
            return {row["anchor_id"]: row["count"] for row in rows}

        def shared_relation_counts(proceeding, anchor_ids: set[int]) -> dict[int, int]:
            if not anchor_ids:
                return {}
            rows = (
                RelationSource.objects.filter(
                    relation__proceeding__isnull=True,
                    relation__from_event__links__proceeding=proceeding,
                    relation__to_event__links__proceeding=proceeding,
                    anchor_id__in=anchor_ids,
                )
                .values("anchor_id")
                .annotate(count=Count("id", distinct=True))
            )
            return {row["anchor_id"]: row["count"] for row in rows}

        ocr_review.register_mutable_usage(
            "event_accounts",
            lambda proceeding: EventAccount.objects.filter(proceeding=proceeding),
        )
        ocr_review.register_mutable_usage(
            "relation_sources",
            lambda proceeding: RelationSource.objects.filter(relation__proceeding=proceeding),
        )
        ocr_review.register_readonly_usage("shared_event_accounts", shared_account_counts)
        ocr_review.register_readonly_usage("shared_relation_sources", shared_relation_counts)

        item_uses.register("events", uses.shown, order=20)
        hooks.register_merge_parts(Event, (DATE, ("Archived or merged", ("archived_at", "merged_into"))))
        hooks.register_merge_parts(EventAccount, (
            DATE, ("Source", ("evidence_use", "anchor", "source_text")), ("Event", ("event", "proceeding")),
        ))
        hooks.register_merge_parts(EventRelation, (
            ("Relation", ("from_event", "to_event", "kind", "proceeding")),
            ("Review", ("review_status", "dispute_state")),
        ))
        hooks.register_keep_both(EventAccount)
        hooks.register_keep_both(Event, reason="It would put the same event in the chronology twice.")
        hooks.register_capability(GRID_CAPABILITY, required_for=needs_grid)
        hooks.register_capability(saved_views.CAPABILITY, required_for=saved_views.has_surface)
        saved_views.register_surface("events", fields=grid.FIELDS, columns=grid.COLUMNS, sorts=grid.SORTS,
                                     ordered=OrderedRows(Event, grid.own_order_pks, grid.own_order_refs))
        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from .services import search_provider

        try:
            providers.register("event", search_provider)
        except AttributeError:
            return
