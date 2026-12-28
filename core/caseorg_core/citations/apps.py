from django.apps import AppConfig


class CitationsConfig(AppConfig):
    name = "caseorg_core.citations"
    label = "citations"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from django.db.models.signals import post_save

        from caseorg_core.documents import item_flags
        from caseorg_core.sync import hooks

        from . import recheck, review_state
        from .models import SourceComment

        # A finished new reading: follow the passages that are certain, and leave the rest for a person.
        post_save.connect(recheck.reading_saved, sender="extraction.ExtractionRun",
                          dispatch_uid="citations.recheck_passages")
        hooks.register_merge_parts(SourceComment, (("Passage", ("proceeding", "anchor")),))
        hooks.register_keep_both(SourceComment, lambda fields: {**fields, "saved_note_id": None})
        item_flags.register(review_state.FLAG, review_state.item_flags)
