from django.apps import AppConfig


class RegisterConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.register"
    label = "register"
    verbose_name = "Case document register"

    def ready(self) -> None:
        try:
            from caseorg_core.search import providers
        except ImportError:
            return
        from .search_provider import search_case_documents

        try:
            providers.register("case_document", search_case_documents)
        except AttributeError:
            return
