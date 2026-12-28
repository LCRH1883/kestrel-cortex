from django.apps import AppConfig

# Tables the CaseFleet release added. An older copy has no tables for them and would drop their rows while moving
# its cursor past them, so it is not sent them (nor sends to a hub without them) until it is updated. Legal-only
# tables join the same capability from the legal app (caseorg_legal.analysis). LOCAL tables never sync.
CASEFLEET_CAPABILITY = "casefleet-v1"
CASEFLEET_CORE_MODELS = frozenset({
    "cases.Thing", "cases.ProceedingThing", "cases.EventThing", "cases.ThingMerge", "cases.CaseStage",
    "documents.EvidenceDetails", "documents.MediaTranscript",
    "review.PageView", "review.ReaderBookmark",
    "transcripts.Transcript", "transcripts.TranscriptLine",
    "ai.DocumentSummary",
})


class CasesConfig(AppConfig):
    name = "caseorg_core.cases"
    label = "cases"

    def ready(self):
        from caseorg_core.sync import give_way, hooks

        from . import roles

        # A receiver without the rejection tables would drop them and still move its cursor past them, and then
        # offer a rejected name again.
        hooks.register_capability(
            "name-rejections-v1",
            required_for=lambda change: change["model"] in {"cases.NameRejection", "cases.NameRejectionWithdrawal"},
        )
        hooks.require_capability_for_models(CASEFLEET_CAPABILITY, CASEFLEET_CORE_MODELS)

        give_way.register(self.get_model("ProceedingParty"), "party", roles.moved_from)
        hooks.register_merge_parts(self.get_model("Party"))
        hooks.register_merge_parts(self.get_model("PartyAddress"), (
            ("Address", ("line1", "line2", "city", "region", "postal_code", "country")),
            ("Dates", ("valid_from", "valid_to")), ("Belongs to", ("party", "proceeding", "kind")),
        ))
        hooks.register_merge_parts(self.get_model("Thing"))
        hooks.register_merge_parts(self.get_model("ClaimIssue"), (
            ("Number", ("proceeding", "local_id")), ("Put forward by", ("advanced_by", "advanced_joinder")),
        ))
        hooks.register_merge_parts(self.get_model("ProceedingParty"), (
            ("Role", ("proceeding", "party", "role", "side")), ("Status", ("status", "added_on", "removed_on")),
        ))
