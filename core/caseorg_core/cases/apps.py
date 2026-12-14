from django.apps import AppConfig


class CasesConfig(AppConfig):
    name = "caseorg_core.cases"
    label = "cases"

    def ready(self):
        from caseorg_core.sync import hooks

        # A receiver without the rejection tables would drop them and still move its cursor past them, and then
        # offer a rejected name again.
        hooks.register_capability(
            "name-rejections-v1",
            required_for=lambda change: change["model"] in {"cases.NameRejection", "cases.NameRejectionWithdrawal"},
        )
