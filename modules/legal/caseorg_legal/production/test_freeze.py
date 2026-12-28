"""Freezing: numbers from the case's P- series, deterministic manifest, the trigger, new editions, status."""

import hashlib
import json

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents import kept_uses, numbering
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_legal.binders.models import CaseAlias

from . import services
from .models import Format, ProductionEdition, ProductionEntry, RedactionConfirmation

pytestmark = pytest.mark.django_db


def _frozen(world, *versions, title="First production"):
    production = services.create_production(world.case, title=title, recipient="Defendant's counsel",
                                            user=world.user)
    edition = production.editions.get()
    for v in versions:
        services.add_entry(edition, v)
    return services.freeze(edition, world.user)


def test_freeze_numbers_entries_in_order_and_mirrors_case_labels(world):
    (a, va), (b, vb) = world.item(), world.item()
    edition = _frozen(world, va, vb)
    assert edition.is_frozen and edition.frozen_by == world.user
    numbers = list(edition.entries.order_by("order").values_list("production_number", "production_seq"))
    assert numbers == [("P-0001", 1), ("P-0002", 2)]
    aliases = CaseAlias.objects.filter(proceeding=world.case, namespace="production").order_by("label")
    assert [(x.label, x.evidence_item_id) for x in aliases] == [("P-0001", a.id), ("P-0002", b.id)]
    entry = edition.entries.get(item=a)
    assert entry.acquisition == a.acquisitions.get() and entry.page_count == 1
    event = AuditEvent.objects.get(action=services.AUDIT_EDITION_FROZEN)
    assert event.detail["manifest_sha256"] == edition.manifest_sha256 and event.proceeding == world.case


def test_manifest_is_deterministic_and_its_hash_is_canonical_json(world):
    (_, va), (_, vb) = world.item(), world.item()
    edition = _frozen(world, va, vb)
    again = services.build_manifest(ProductionEdition.objects.get(pk=edition.pk))
    assert again == edition.manifest
    canonical = json.dumps(edition.manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert edition.manifest_sha256 == hashlib.sha256(canonical).hexdigest() == services.manifest_sha256(again)
    text = json.dumps(edition.manifest)
    for private in ("frozen_at", "created_at", f'"id": {edition.id}', world.user.username):
        assert private not in text
    first = edition.manifest["entries"][0]
    assert first["production_number"] == "P-0001" and first["blob_sha256"] == va.blob.sha256
    assert first["file_sha256"] == va.blob.sha256 and first["format"] == Format.PDF


def test_the_same_entries_give_the_same_hash_whatever_order_rows_were_written(world):
    (_, va), (_, vb) = world.item(), world.item()
    edition = _frozen(world, va, vb)
    shuffled = dict(edition.manifest, entries=list(reversed(edition.manifest["entries"])))
    rebuilt = services.build_manifest(edition)
    assert services.manifest_sha256(rebuilt) == edition.manifest_sha256
    assert services.manifest_sha256(shuffled) != edition.manifest_sha256  # order is part of what was produced


def test_freeze_refuses_with_the_preflight_and_changes_nothing(world):
    (_, ok), (bad, vbad) = world.item(), world.item()
    PrivilegeAssessment.objects.create(item=bad, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=world.user, reviewed_at=timezone.now())
    production = services.create_production(world.case, title="P", user=world.user)
    edition = production.editions.get()
    services.add_entry(edition, ok)
    services.add_entry(edition, vbad)
    with pytest.raises(services.PreflightFailed) as exc:
        services.freeze(edition, world.user)
    assert [p["code"] for p in exc.value.result["blockers"]] == ["privilege_asserted"]
    edition.refresh_from_db()
    assert not edition.is_frozen and not edition.entries.exclude(production_number="").exists()
    assert not CaseAlias.objects.exists()


def test_the_trigger_refuses_edits_to_a_frozen_edition_and_its_entries(world):
    (_, va), (_, vb) = world.item(), world.item()
    edition = _frozen(world, va)
    entry = edition.entries.get()
    attempts = [
        lambda: ProductionEdition.objects.filter(pk=edition.pk).update(format_default=Format.NATIVE),
        lambda: ProductionEdition.objects.filter(pk=edition.pk).delete(),
        lambda: ProductionEntry.objects.filter(pk=entry.pk).update(format=Format.NATIVE),
        lambda: ProductionEntry.objects.filter(pk=entry.pk).delete(),
        lambda: ProductionEntry.objects.create(edition=edition, order=9, item=vb.evidence_item, version=vb),
    ]
    for attempt in attempts:
        with pytest.raises(DatabaseError), transaction.atomic():
            attempt()
    with pytest.raises(services.FrozenEditionError):
        services.add_entry(edition, vb)
    with pytest.raises(services.FrozenEditionError):
        services.set_format(edition, Format.NATIVE)
    with pytest.raises(services.FrozenEditionError):
        services.freeze(edition, world.user)


def test_redaction_confirmations_are_append_only(world):
    _, v = world.item()
    row = services.confirm_redaction(v, world.user)
    with pytest.raises(ValueError):
        row.save()
    for attempt in (lambda: RedactionConfirmation.objects.filter(pk=row.pk).update(note="changed"),
                    lambda: RedactionConfirmation.objects.filter(pk=row.pk).delete()):
        with pytest.raises(DatabaseError), transaction.atomic():
            attempt()


def test_a_new_edition_keeps_numbers_appends_new_ones_and_records_withdrawn_items(world):
    (a, va), (b, vb), (c, vc) = world.item(), world.item(), world.item()
    first = _frozen(world, va, vb)
    production = first.production
    second = services.new_edition(production, copy_from=first)
    with pytest.raises(services.ProductionError, match="still a draft"):
        services.new_edition(production)
    assert second.status == "draft" and second.entries.count() == 2
    services.remove_entry(second, second.entries.get(item=a))
    services.add_entry(second, vc)
    second = services.freeze(second, world.user)
    numbers = dict(second.entries.values_list("item_id", "production_number"))
    assert numbers == {b.id: "P-0002", c.id: "P-0003"}
    assert second.manifest["withdrawn"] == [
        {"production_number": "P-0001", "evidence_label": a.label, "version": 1, "since_edition": 1}]
    first.refresh_from_db()
    assert first.manifest_sha256 and list(first.entries.values_list("production_number", flat=True)) == [
        "P-0001", "P-0002"]
    # Putting the same version back later gives it its old number again.
    third = services.new_edition(production, copy_from=second)
    assert services.add_entry(third, va).production_number == "P-0001"


def test_numbers_continue_across_productions_of_a_case_and_restart_in_another_case(world):
    (_, va), (_, vb), (_, vo) = world.item(), world.item(), world.item(case=world.other)
    _frozen(world, va)
    second = _frozen(world, vb, title="Second production")
    assert second.entries.get().production_number == "P-0002"
    production = services.create_production(world.other, title="Other", user=world.user)
    edition = production.editions.get()
    services.add_entry(edition, vo)
    assert services.freeze(edition, world.user).entries.get().production_number == "P-0001"


def test_the_prefix_comes_from_settings_numbering(world, client):
    kinds = {k["area"]: k for k in client.get("/api/settings/numbering").json()["kinds"]}
    assert kinds["production"]["prefix"] == "P-" and kinds["production"]["per_case"]
    assert kinds["production"]["next_label"] == "P-0001"
    res = client.patch("/api/settings/numbering", {"prefixes": {"production": "prod"}}, format="json")
    assert res.status_code == 200, res.json()
    assert {k["area"]: k["prefix"] for k in res.json()["kinds"]}["production"] == "PROD-"
    assert client.patch("/api/settings/numbering", {"prefixes": {"production": "EV-"}},
                        format="json").status_code == 400
    _, v = world.item()
    assert _frozen(world, v).entries.get().production_number == "PROD-0001"
    # It is a number series, not a kind of stored file.
    assert not numbering.is_numbered("production")


def test_a_case_label_already_using_the_number_stops_the_freeze(world):
    (a, va), (b, _) = world.item(), world.item()
    CaseAlias.objects.create(proceeding=world.case, evidence_item=b, label="p-0001")
    with pytest.raises(services.ProductionError, match="already a case label"):
        _frozen(world, va)
    assert not ProductionEdition.objects.filter(status="frozen").exists()


def test_status_is_derived_per_version(world):
    (a, va), (b, vb) = world.item(), world.item()
    production = services.create_production(world.case, title="Disclosure", user=world.user)
    edition = production.editions.get()
    services.add_entry(edition, va)
    assert services.item_status(world.case, a)[0]["statuses"][0]["code"] == "proposed"
    services.add_entry(edition, vb)
    services.freeze(edition, world.user)
    (row,) = services.item_status(world.case, a)
    assert row["statuses"][0]["text"] == "Produced as P-0001 in “Disclosure”, edition 1."
    va2 = world.version(a, "corrected copy")
    second = services.new_edition(production, copy_from=edition)
    services.remove_entry(second, second.entries.get(item=a))
    services.add_entry(second, va2)
    services.remove_entry(second, second.entries.get(item=b))
    services.freeze(second, world.user)
    v1, v2 = services.item_status(world.case, a)
    assert v1["statuses"][0]["code"] == "corrected" and "corrected in edition 2" in v1["statuses"][0]["text"]
    assert v2["statuses"][0]["code"] == "produced"
    assert services.item_status(world.case, b)[0]["statuses"][0]["code"] == "withdrawn"
    (c, _) = world.item()
    PrivilegeAssessment.objects.create(item=c, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=world.user, reviewed_at=timezone.now())
    assert [s["code"] for s in services.item_status(world.case, c)[0]["statuses"]] == ["privilege_proposed"]
    assert services.item_status(world.other, a) == []


def test_frozen_editions_are_listed_as_kept_uses(world):
    a, va = world.item()
    _frozen(world, va)
    (use,) = [u for u in kept_uses.everywhere(a) if u["kind"] == "frozen_production_edition"]
    assert use["blocks_delete"] and "First production" in use["detail"]
