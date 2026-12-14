"""A frozen edition must transfer whole through the normal sync policy."""
import io
import uuid
from copy import deepcopy

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError, transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures
from caseorg_core.documents.intake import import_file
from caseorg_core.review.models import Restriction
from caseorg_core.sync import applier, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncChange
from caseorg_core.sync.s3_testing import wipe_synced_rows

from . import services
from .models import Binder, BinderEdition, BinderLeaf, BinderPlacement

pytestmark = pytest.mark.django_db


@pytest.fixture
def source():
    user = get_user_model().objects.create_superuser("synthetic-owner", password="synthetic-password")
    case = Proceeding.objects.create(code="S1", title="Demo", court="Synthetic", court_file_number="01")
    version = import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([["Example"]])),
                          filename="demo.pdf", proceeding=case, request_id=uuid.uuid4().hex, synthetic=True).version
    binder = Binder.objects.create(proceeding=case, title="Demo map", created_by=user)
    edition = BinderEdition.objects.create(binder=binder, number=1)
    first_seq = SyncChange.objects.get(row_uuid=uuid_for(edition)).seq
    services.add_leaves(edition, volume=1, tab="A", leaf_start=1, kind=BinderLeaf.Kind.COVER)
    leaf, = services.add_leaves(edition, volume=1, tab="A", leaf_start=2, version=version, page_start=1)
    services.add_placement(edition, leaf, version=version, page_start=1)
    return user, services.freeze(edition, user), version, first_seq


def test_snapshot_is_atomic_across_pages_and_replay(source):
    user, edition, _, first_seq = source
    first = serializer.export_local_changes(user, since=first_seq - 1, limit=1)
    assert not first["changes"] and first["has_more"]
    changes = serializer.export_local_changes(user, limit=500)["changes"]
    snapshot, = [c for c in changes if c["model"] == "binders.BinderEdition"]
    assert not any(c["model"] in ("binders.BinderLeaf", "binders.BinderPlacement") for c in changes)
    wipe_synced_rows()
    damaged = deepcopy(snapshot)
    damaged["snapshot"]["leaves"][1]["fields"]["source_page"] = 5
    result = applier.apply_batch([c for c in changes if c != snapshot] + [damaged], default_user=user)
    assert result["errors"] and not BinderEdition.objects.exists() and not BinderLeaf.objects.exists()
    missing = deepcopy(snapshot)
    missing["snapshot"]["placements"][0]["fields"]["leaf"] = str(uuid.uuid4())
    assert applier.apply_batch([missing], default_user=user)["errors"]
    assert not BinderEdition.objects.exists() and not BinderLeaf.objects.exists()
    for _ in range(2):
        result = applier.apply_batch([snapshot], default_user=user)
        assert result["applied"] == 1 and not result["errors"]
    received = BinderEdition.objects.get()
    assert received.is_frozen and received.manifest_sha256 == edition.manifest_sha256
    assert BinderPlacement.objects.get().leaf == BinderLeaf.objects.get(leaf=2)
    assert received.leaves.count() == 2
    with pytest.raises(DatabaseError), transaction.atomic():
        received.leaves.update(note="Must fail")


def test_one_withheld_source_withholds_the_entire_snapshot(source):
    user, _, version, _ = source
    Restriction.objects.create(item=version.evidence_item, category=Restriction.Category.SEALED, created_by=user)
    changes = serializer.export_local_changes(user, limit=500)["changes"]
    assert not any(c["model"] in ("binders.BinderEdition", "binders.BinderLeaf", "binders.BinderPlacement")
                   for c in changes)


def test_read_only_verifier_detects_legacy_empty_edition(source):
    from django.core.management import CommandError, call_command

    _, original, _, _ = source
    call_command("verify_binder_maps", stdout=io.StringIO())
    incomplete = BinderEdition.objects.create(
        binder=original.binder, number=2, status="frozen", frozen_at=original.frozen_at,
        manifest=original.manifest, manifest_sha256=original.manifest_sha256,
    )
    with pytest.raises(CommandError, match="1 of 2"):
        call_command("verify_binder_maps", stdout=io.StringIO())
    incomplete.refresh_from_db()
    assert incomplete.is_frozen and incomplete.leaves.count() == 0
