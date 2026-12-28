from django.apps import AppConfig


class ResearchConfig(AppConfig):
    name = "caseorg_legal.research"
    label = "research"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from caseorg_core.ai.services.tools import register_tools, run_tool

        from . import ai_tools

        register_tools({
            "search_case_law": run_tool(ai_tools.search),
            "read_case_law": run_tool(ai_tools.read),
            "lookup_citation": run_tool(ai_tools.lookup_citation),
            "propose_authority": run_tool(ai_tools.propose),
            "get_treatment": run_tool(ai_tools.get_treatment),
        })
