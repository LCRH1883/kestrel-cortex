from django.apps import AppConfig


class LegislationConfig(AppConfig):
    name = "caseorg_legal.legislation"
    label = "legislation"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from caseorg_core.ai.services.tools import register_tools, run_tool

        from . import ai_tools

        register_tools({
            "search_legislation": run_tool(ai_tools.search),
            "read_legislation_section": run_tool(ai_tools.read),
        })

        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from .services import search_provider

        try:
            providers.register("legislation", search_provider)
        except AttributeError:
            return
