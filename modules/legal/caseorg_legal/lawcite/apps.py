from django.apps import AppConfig


class LawciteConfig(AppConfig):
    name = "caseorg_legal.lawcite"
    label = "lawcite"
    verbose_name = "Citations in drafts"
    default_auto_field = "django.db.models.BigAutoField"
