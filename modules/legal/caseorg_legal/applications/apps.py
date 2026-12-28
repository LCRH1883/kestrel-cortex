from django.apps import AppConfig


class ApplicationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.applications"
    label = "applications"
    verbose_name = "Applications, hearings and orders"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (keeps group respondents in step with membership)

        from caseorg_core.cases import extensions

        from .pinpoints import hidden_task_ids

        extensions.hidden_task_ids.register(hidden_task_ids)

        from caseorg_core.sync import hooks

        from . import sync_rules

        # Both links may be empty, but one never is: a row whose application or case is not here yet waits for it.
        hooks.require_reference("applications.CourtDetermination", "application", "proceeding")
        hooks.register_capability(sync_rules.CAPABILITY, required_for=sync_rules.needs_update)

        from . import proposal_handlers

        proposal_handlers.register()
        hooks.register_capability(proposal_handlers.CAPABILITY, required_for=proposal_handlers.needs_capability)

        hooks.register_merge_parts(self.get_model("Application"), (
            ("Applicant", ("applicant", "brought_by_other_side")),
        ))
        hooks.register_merge_parts(self.get_model("HearingOccurrence"), (
            ("Date and status", ("status", "scheduled_for", "duration_minutes")),
            ("Application", ("application", "sequence_number")),
        ))
        hooks.register_merge_parts(self.get_model("OrderTerm"), (
            ("Due date", ("due_date", "due_basis", "due_basis_note", "due_counted_from", "trigger_event")),
            ("Status", ("status", "done_on", "changed_by")),
            ("Order", ("determination", "request", "term_number")),
            ("Source", ("source_version", "source_page", "source_paragraph")),
        ))

        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .search_provider import search_applications

        try:
            providers.register("application", search_applications)
        except AttributeError:
            return
