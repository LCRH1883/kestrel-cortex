from django.apps import AppConfig


class IntakeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.intake"
    label = "intake"
    verbose_name = "Starting a case's pleadings"
