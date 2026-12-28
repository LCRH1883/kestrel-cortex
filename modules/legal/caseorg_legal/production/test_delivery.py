"""Delivery records ("Record that I sent this"): append-only, frozen editions only, status text, API, sync."""

import datetime

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from caseorg_core.audit.models import AuditEvent
from caseorg_core.sync import applier, registry, serializer
from caseorg_core.sync.s3_testing import wipe_synced_rows

from . import services
from .models import ProductionDelivery

pytestmark = pytest.mark.django_db
P = "/api/proceedings/PRD1"
TODAY = timezone.localdate


@pytest.fixture
def frozen(world):
    _, version = world.item()
    production = services.create_production(world.case, title="First production", recipient="Defendant's counsel",
                                            user=world.user)
    edition = production.editions.get()
    services.add_entry(edition, version)
    return services.freeze(edition, world.user)


def _send(world, edition, **kw):
    args = {"delivered_on": TODAY(), "method": "email", "recipient": "Counsel for the defendant", **kw}
    return services.record_delivery(edition, world.user, **args)


def test_the_delivery_model_is_classified_as_immutable():
    assert registry.REGISTRY.get("production.ProductionDelivery") == registry.IMMUTABLE


def test_a_delivery_is_append_only(world, frozen):
    row = _send(world, frozen, note="Sent with a covering letter")
    row.note = "changed"
    with pytest.raises(ValueError, match="append-only"):
        row.save()
    with pytest.raises(ValueError, match="append-only"):
        row.delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        ProductionDelivery.objects.filter(pk=row.pk).update(recipient="someone else")
    with pytest.raises(DatabaseError), transaction.atomic():
        ProductionDelivery.objects.filter(pk=row.pk).delete()
    second = _send(world, frozen, recipient="Counsel for the defendant (corrected)")
    assert list(frozen.deliveries.values_list("id", flat=True)) == [row.id, second.id]
    assert AuditEvent.objects.filter(action=services.AUDIT_EDITION_SENT).count() == 2


def test_only_a_frozen_edition_can_be_recorded_as_sent(world, frozen):
    draft = services.new_edition(frozen.production)
    with pytest.raises(services.ProductionError, match="Freeze"):
        _send(world, draft)
    # The database refuses it as well, whatever the service says.
    with pytest.raises(DatabaseError), transaction.atomic():
        ProductionDelivery.objects.create(edition=draft, delivered_on=TODAY(), method="email", recipient="x",
                                          recorded_by=world.user, recorded_at=timezone.now())
    with pytest.raises(services.ProductionError, match="future"):
        _send(world, frozen, delivered_on=TODAY() + datetime.timedelta(days=1))
    with pytest.raises(services.ProductionError, match="before the edition was frozen"):
        _send(world, frozen, delivered_on=TODAY() - datetime.timedelta(days=1))
    with pytest.raises(services.ProductionError, match="who"):
        _send(world, frozen, recipient="  ")
    assert not ProductionDelivery.objects.exists()


def test_the_status_says_when_it_was_first_sent(world, frozen):
    item = frozen.entries.get().item
    (text,) = [s["text"] for v in services.item_status(world.case, item) for s in v["statuses"]]
    assert text == "Produced as P-0001 in “First production”, edition 1."
    _send(world, frozen)
    _send(world, frozen, method="mail")
    (status,) = [s for v in services.item_status(world.case, item) for s in v["statuses"]]
    day = TODAY().isoformat()
    assert status["text"] == f"Produced as P-0001 in “First production”, edition 1, sent on {day}."
    assert status["sent_on"] == day and services.first_sent_on(frozen) == TODAY()


def test_the_api_records_and_lists_deliveries(world, frozen, client):
    url = f"{P}/production-editions/{frozen.id}"
    assert client.get(url).json()["sent_on"] is None
    res = client.post(f"{url}/deliveries", {"delivered_on": TODAY().isoformat(), "method": "hand",
                                            "recipient": "Defendant's counsel", "note": "Two copies"}, format="json")
    assert res.status_code == 201, res.json()
    assert res.json()["method_label"] == "By hand" and res.json()["recorded_by"] == "producer"
    body = client.get(url).json()
    assert body["sent_on"] == TODAY().isoformat()
    assert [d["recipient"] for d in body["deliveries"]] == ["Defendant's counsel"]
    assert client.get(f"{url}/deliveries").json()[0]["note"] == "Two copies"
    bad = client.post(f"{url}/deliveries", {"delivered_on": TODAY().isoformat(), "method": "pigeon",
                                            "recipient": "x"}, format="json")
    assert bad.status_code == 400
    draft = services.new_edition(frozen.production)
    res = client.post(f"{P}/production-editions/{draft.id}/deliveries",
                      {"delivered_on": TODAY().isoformat(), "method": "email", "recipient": "x"}, format="json")
    assert res.status_code == 400 and "Freeze" in res.json()["detail"]
    # Another case's edition is not found from this case.
    other = services.create_production(world.other, title="Other", user=world.user).editions.get()
    assert client.get(f"{P}/production-editions/{other.id}/deliveries").status_code == 404


def test_a_delivery_travels_after_its_edition(world, frozen):
    _send(world, frozen)
    changes = serializer.export_local_changes(world.user, limit=500)["changes"]
    deliveries = [c for c in changes if c["model"] == "production.ProductionDelivery"]
    assert len(deliveries) == 1
    wipe_synced_rows()
    # One batch: the frozen edition (a snapshot) and its delivery; the delivery must wait for the edition.
    result = applier.apply_batch(changes, default_user=world.user)
    assert not result["errors"] and not result["skipped"], result
    received = ProductionDelivery.objects.get()
    assert received.edition.is_frozen and received.recipient == "Counsel for the defendant"
