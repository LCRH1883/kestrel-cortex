from django.apps import AppConfig


class AiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_core.ai"
    label = "ai"

    def ready(self) -> None:
        from caseorg_core.sync import hooks

        from .models import Proposal
        from .services import document_translations, list_orders
        from .services.planning_proposals import register as register_planning_proposals
        from .services.proposal_sync import is_terminal_review, push_review_changes

        def visible_review(obj, scope):
            handler = hooks.snapshot_handler(Proposal)
            return handler is None or handler.prepare(obj, None, scope, None, {})

        hooks.register_push_comparison(Proposal, push_review_changes, is_terminal_review, visible=visible_review)
        hooks.register_capability(
            "planning-results-v1",
            required_for=lambda change: change.get("model") == Proposal._meta.label
            and (change.get("fields") or {}).get("kind") in (Proposal.Kind.TASK, Proposal.Kind.EVENT),
        )
        hooks.register_capability(
            "binder-order-proposals-v1",
            required_for=lambda change: change.get("model") == Proposal._meta.label
            and (change.get("fields") or {}).get("kind") == Proposal.Kind.BINDER_ORDER,
        )
        hooks.register_capability(document_translations.CAPABILITY, required_for=document_translations.needs_capability)
        register_planning_proposals()
        document_translations.register()
        hooks.register_capability(list_orders.CAPABILITY, required_for=list_orders.needs_capability)
        list_orders.register()

        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .services.snippets import search_provider

        try:
            providers.register("approved_snippet", search_provider)
        except AttributeError:
            return

