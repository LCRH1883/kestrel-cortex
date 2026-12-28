from django.apps import AppConfig

from caseorg_core.sync import hooks

ADDITIONAL_CLAIMS_CAPABILITY = "additional-pleading-drafts-v1"


def _requires_additional_claims(change: dict) -> bool:
    fields = change.get("fields") or {}
    if change.get("model") == "intake.PleadingDraft":
        return fields.get("form") in ("counterclaim", "third_party")
    return change.get("model") == "intake.PleadingDraftParty" and fields.get("recipient") is True


class IntakeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.intake"
    label = "intake"
    verbose_name = "Starting a case's pleadings"

    def ready(self):
        hooks.register_capability(ADDITIONAL_CLAIMS_CAPABILITY, required_for=_requires_additional_claims)
