from django.apps import AppConfig


class TasksConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.tasks"
    label = "tasks"

    def ready(self) -> None:
        from caseorg_core.sync import hooks

        from .models import Task

        # A second task is an ordinary one: an analysis gap has at most one task (uniq_task_gap_key).
        no_gap = {"gap_type": "", "gap_key": "", "target_kind": "", "target_id": None}
        hooks.register_keep_both(Task, lambda fields: {**fields, **no_gap})
        hooks.register_merge_parts(Task, (
            ("Status", ("status", "completed_at", "rationale")),
            ("Case and links", ("proceeding", "claim_local_id", "evidence_label", "correspondence_label",
                                "review_anchor", "comparison_anchor", "gap_type", "gap_key", "target_kind")),
            ("Source", ("source_kind", "source_label", "source_url")),
        ))
        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .services import search_provider

        try:
            providers.register("task", search_provider)
        except AttributeError:
            return

