"""A frozen production edition transfers whole through sync, and a received one is locked by the trigger."""

from copy import deepcopy

import pytest
from django.db import DatabaseError, transaction

from caseorg_core.review.models import Restriction
from caseorg_core.sync import applier, hooks, registry, serializer
from caseorg_core.sync.s3_testing import wipe_synced_rows

from . import services, sync
from .models import ProductionEdition, ProductionEntry

pytestmark = pytest.mark.django_db


def test_every_production_model_is_classified():
    for label, cls in {"production.Production": registry.MUTABLE, "production.ProductionEdition": registry.MUTABLE,
                       "production.ProductionEntry": registry.MUTABLE,
                       "production.RedactionConfirmation": registry.IMMUTABLE}.items():
        assert registry.REGISTRY.get(label) == cls, label
    assert not [m for m in registry.unclassified() if m.startswith("production.")]


@pytest.fixture
def frozen(world):
    (_, va), (_, vb) = world.item(), world.item()
    production = services.create_production(world.case, title="Synced production", user=world.user)
    edition = production.editions.get()
    entry = services.add_entry(edition, va)
    services.set_bates_pages(edition, entry, [{"page": 1, "identifier": "ABC-0001"}])
    services.add_entry(edition, vb)
    return services.freeze(edition, world.user)


def test_a_frozen_edition_travels_as_one_snapshot(world, frozen):
    user = world.user
    changes = serializer.export_local_changes(user, limit=500)["changes"]
    (snapshot,) = [c for c in changes if c["model"] == "production.ProductionEdition"]
    assert not any(c["model"] == "production.ProductionEntry" for c in changes)
    assert len(snapshot["snapshot"]["entries"]) == 2
    assert not hooks.supports_batch([snapshot], set(hooks.capabilities()) - {sync.BATES_CAPABILITY})
    assert hooks.supports_batch([snapshot], set(hooks.capabilities()))
    wipe_synced_rows()
    rest = [c for c in changes if c != snapshot]
    damaged = deepcopy(snapshot)
    damaged["snapshot"]["entries"][0]["fields"]["production_number"] = "P-0099"
    assert applier.apply_batch(rest + [damaged], default_user=user)["errors"]
    assert not ProductionEdition.objects.exists() and not ProductionEntry.objects.exists()
    applier.apply_batch(rest, default_user=user)
    for _ in range(2):
        result = applier.apply_batch([snapshot], default_user=user)
        assert result["applied"] == 1 and not result["errors"], result
    received = ProductionEdition.objects.get()
    assert received.is_frozen and received.manifest_sha256 == frozen.manifest_sha256
    assert sorted(received.entries.values_list("production_number", flat=True)) == ["P-0001", "P-0002"]
    assert received.entries.get(production_number="P-0001").bates_pages == [{"page": 1, "identifier": "ABC-0001"}]
    with pytest.raises(DatabaseError), transaction.atomic():
        received.entries.update(format="native")


def test_a_withheld_source_withholds_the_whole_edition(world, frozen):
    item = frozen.entries.first().item
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=world.user)
    changes = serializer.export_local_changes(world.user, limit=500)["changes"]
    assert not any(c["model"] in ("production.ProductionEdition", "production.ProductionEntry") for c in changes)

def test_a_draft_page_mapping_is_held_back_from_older_peers(world):
    _, version = world.item()
    production = services.create_production(world.case, title="Draft production", user=world.user)
    edition = production.editions.get()
    entry = services.add_entry(edition, version)
    older = set(hooks.capabilities()) - {sync.BATES_CAPABILITY}
    changes = serializer.export_local_changes(world.user, limit=500)["changes"]
    assert hooks.supports_batch(changes, older)
    services.set_bates_pages(edition, entry, [{"page": 1, "identifier": "ABC-0001"}])
    changes = serializer.export_local_changes(world.user, limit=500)["changes"]
    assert not hooks.supports_batch(changes, older)
