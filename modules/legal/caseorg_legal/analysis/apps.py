from django.apps import AppConfig


class AnalysisConfig(AppConfig):
    name = "caseorg_legal.analysis"
    label = "analysis"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from django.db.models.signals import post_save

        from caseorg_core.audit import actions
        from caseorg_core.citations import sheet_sync
        from caseorg_core.citations.models import Anchor
        from caseorg_core.sync import hooks

        from .document_models import TransactionDecision
        from .mention_models import MentionDecision
        from .services import decision_anchors, decision_sync, document_jobs, mention_sync

        post_save.connect(document_jobs.reading_finished, sender="extraction.ExtractionRun",
                          dispatch_uid="analysis.resume_waiting_statements")

        hooks.register_snapshot(Anchor, decision_anchors, members=())
        hooks.register_snapshot(TransactionDecision, decision_sync, members=())
        hooks.register_snapshot(MentionDecision, mention_sync, members=())
        hooks.register_capability(sheet_sync.CAPABILITY, required_for=lambda change: "sheet_anchor" in change)
        hooks.register_capability(
            "statement-reviews-v1",
            required_for=lambda change: "statement_anchor" in change
            or change.get("model") == TransactionDecision._meta.label,
        )
        hooks.register_capability(
            "mention-reviews-v1",
            required_for=lambda change: "mention_anchor" in change
            or change.get("model") == MentionDecision._meta.label,
        )

        actions.register("export.analysis_frozen", "Prepared an analysis export")
        actions.register("analysis.transactions_exported", "Exported private transactions",
                         area="analysis", area_words="Analysis")
        for key, label in (("started", "Started statement analysis"), ("failed", "Statement analysis failed"),
                           ("cancel", "Cancelled statement analysis"), ("retry", "Retried statement analysis"),
                           ("needs_sources", "Requested more statement evidence"),
                           ("accept", "Accepted a transaction"), ("reject", "Rejected a transaction")):
            actions.register(f"analysis.documents_{key}", label, area="analysis", area_words="Analysis")
        for key, label in (("started", "Started finding names and dates"), ("failed", "Finding names and dates failed"),
                           ("cancel", "Cancelled finding names and dates"),
                           ("retry", "Retried finding names and dates")):
            actions.register(f"analysis.mentions_{key}", label, area="analysis", area_words="Analysis")
        for key, label in (("linked", "Linked a name to a person"), ("none_of_them", "Ruled out the people offered"),
                           ("not_person", "Marked text as not a person's name"),
                           ("created", "Recorded a new person named in a document"),
                           ("date_reading", "Chose a date reading"), ("keep_readings", "Kept a date's wording"),
                           ("not_date", "Marked text as not a date")):
            actions.register(f"analysis.mentions_{key}", label, area="analysis", area_words="Analysis")
        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from .services.propositions import search_provider

        providers.register("proposition", search_provider)

        from .services.incidents import search_provider as incident_search

        providers.register("incident", incident_search)

        from .services.inference_search import search_provider as inference_search

        providers.register("inference", inference_search)

        from .services.search_terms import search_provider as term_search

        providers.register("analysis_term", term_search)
