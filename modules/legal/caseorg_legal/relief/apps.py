from django.apps import AppConfig


class ReliefConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.relief"
    label = "relief"
    verbose_name = "Relief sought"

    def ready(self) -> None:
        from caseorg_core.sync import hooks

        hooks.register_merge_parts(self.get_model("ReliefSought"), (
            ("Number", ("proceeding", "local_id")), ("Amount", ("amount", "currency", "calculation")),
        ))
