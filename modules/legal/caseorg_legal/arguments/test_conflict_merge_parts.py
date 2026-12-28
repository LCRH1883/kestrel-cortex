"""Which legal records can be merged detail by detail after two computers changed them. Their parts are checked with all
others in caseorg_core.sync.test_sync_conflict_merge."""

from django.apps import apps

from caseorg_core.sync import conflict_merge, hooks

MERGED = {"court_calendar.CourtDate", "applications.Application", "applications.HearingOccurrence",
          "applications.OrderTerm", "arguments.Argument", "analysis.FactualProposition", "analysis.Incident",
          "analysis.LegalElement", "analysis.KeyEventReview", "relief.ReliefSought", "people.CaseRole"}


def test_legal_records_that_can_be_merged():
    assert MERGED == {m._meta.label for m in hooks.mergeable_models() if m.__module__.startswith("caseorg_legal.")}


def test_links_copies_and_filed_work_are_never_merged():
    for label in ("arguments.EvidenceUse", "binders.BinderEdition", "register.DocumentFamilyVersion"):
        assert conflict_merge.merge_problem(apps.get_model(label), {}, {}) == conflict_merge.NOT_SPLIT
