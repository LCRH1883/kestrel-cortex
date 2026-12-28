"""Legal tables the CaseFleet release added are held back from an older copy under core's casefleet-v1."""

from caseorg_core.cases.apps import CASEFLEET_CAPABILITY
from caseorg_core.sync import hooks, registry

from caseorg_legal.analysis.apps import CASEFLEET_LEGAL_MODELS


def test_casefleet_legal_models_need_the_capability():
    covered = hooks.capability_models(CASEFLEET_CAPABILITY)
    assert CASEFLEET_LEGAL_MODELS <= covered
    for label in CASEFLEET_LEGAL_MODELS:
        assert registry.REGISTRY[label] != registry.LOCAL
        assert not hooks.supports_batch([{"model": label}], set())
        assert hooks.supports_batch([{"model": label}], {CASEFLEET_CAPABILITY})
