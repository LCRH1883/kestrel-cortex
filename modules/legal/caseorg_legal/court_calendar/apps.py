from django.apps import AppConfig


class CourtCalendarConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.court_calendar"
    label = "court_calendar"
    verbose_name = "Court & trial calendar sync"

    def ready(self) -> None:
        # The "deadline" AI proposal (Find deadlines in correspondence) adds a court date when accepted.
        from .proposal_handlers import register_deadline_proposal_handler

        register_deadline_proposal_handler()

        from caseorg_core.sync import hooks

        from . import reply

        hooks.register_capability(reply.CAPABILITY, required_for=reply.has_reply)
        hooks.register_merge_parts(self.get_model("CourtDate"), (
            ("Date and time", ("start_at", "end_at", "all_day", "timezone", "basis", "basis_note", "counted_from",
                               "counted_event")),
            ("Reply", ("reply_to", "reply_party")),
        ))
