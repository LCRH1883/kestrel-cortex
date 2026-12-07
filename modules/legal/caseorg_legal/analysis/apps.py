from django.apps import AppConfig


class AnalysisConfig(AppConfig):
    name = "caseorg_legal.analysis"
    label = "analysis"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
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
