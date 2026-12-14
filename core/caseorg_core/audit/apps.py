from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = "caseorg_core.audit"
    label = "audit"
    verbose_name = "Activity log"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import signals

        signals.connect()
