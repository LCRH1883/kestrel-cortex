from django.apps import AppConfig

# An older copy has no table for these notes and would drop them while moving its cursor past them.
PERSON_NOTES_CAPABILITY = "person-notes-v1"


class PeopleConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.people"
    label = "people"
    verbose_name = "People in a case: lawyers, witnesses and others"

    def ready(self) -> None:
        from caseorg_core.cases import case_people
        from caseorg_core.sync import hooks

        from . import case_people as legal_people
        from . import why_proposals

        case_people.register_members("case_roles", legal_people.members)
        case_people.register_related_members("firms", legal_people.firms)
        case_people.register_adder(legal_people.add_mentioned)
        hooks.require_capability_for_models(PERSON_NOTES_CAPABILITY, {"people.CasePersonNote"})
        why_proposals.register()
        hooks.register_capability(why_proposals.CAPABILITY, required_for=why_proposals.needs_capability)
        hooks.register_merge_parts(self.get_model("CaseRole"), (
            ("Role", ("proceeding", "party", "role", "title", "side")), ("Firm", ("connection", "firm")),
            ("Status", ("status", "valid_from", "valid_to")),
        ))
