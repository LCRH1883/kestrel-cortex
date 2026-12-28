"""Evidence pairs are case-specific and visible in both directions while both ends are in scope."""

import pytest
from django.db import IntegrityError, transaction

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import copies, fixtures
from caseorg_core.documents.models import EvidenceItem, EvidenceLink, FamilyLink, LabelAlias, UseGrant
from caseorg_core.documents.tests import client, upload  # noqa: F401
from caseorg_core.review.models import Restriction

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/C1/evidence"


def _upload(client, text, **kwargs):
    code = kwargs.get("proceeding", "C1")
    result = upload(client, fixtures.text_pdf([[text]]), **kwargs)
    assert result.status_code == 201, result.content
    return EvidenceItem.objects.get(proceeding__code=code, label=result.json()["label"])


@pytest.fixture
def pair(client):  # noqa: F811
    return _upload(client, "Synthetic invoice"), _upload(client, "Synthetic receipt")


def _link(client, source, other, base=BASE):
    return client.post(f"{base}/{source.label}/links", {"label": other.label}, format="json")


def _labels(client, item, base=BASE):
    return client.get(f"{base}/{item.label}").json()["related_labels"]


def _types(client, item, base=BASE):
    return client.get(f"{base}/{item.label}").json()["related_types"]


def test_symmetric_pair_replay_and_unlink_do_not_change_records(client, pair):  # noqa: F811
    first, second = pair
    assert _link(client, second, first).status_code == 201
    assert _link(client, first, second).json() == {"created": False}
    assert EvidenceLink.objects.count() == 1
    assert AuditEvent.objects.filter(action=actions.EVIDENCE_LINKED).count() == 1
    assert copies.used_as_evidence(first) and copies.used_as_evidence(second)
    assert _labels(client, first) == [second.label] and _labels(client, second) == [first.label]
    assert _types(client, first) == {second.label: "related"}
    rows = {row["label"]: row["related_labels"] for row in client.get(BASE).json()}
    assert rows == {first.label: [second.label], second.label: [first.label]}

    for _ in range(2):
        assert client.delete(f"{BASE}/{first.label}/links/{second.label}").status_code == 204
    assert AuditEvent.objects.filter(action=actions.EVIDENCE_UNLINKED).count() == 1
    assert not EvidenceLink.objects.exists()
    assert _labels(client, first) == _labels(client, second) == []
    assert not FamilyLink.objects.exists()
    assert first.versions.count() == second.versions.count() == 1 and UseGrant.objects.count() == 2


@pytest.mark.parametrize("relationship,inverse", [
    ("supports", "supported_by"), ("supported_by", "supports"),
    ("attachment", "has_attachment"), ("has_attachment", "attachment"),
    ("contradicts", "contradicts"), ("duplicate", "duplicate"),
])
def test_typed_link_reads_from_each_end_and_replay_keeps_type(client, pair, relationship, inverse):  # noqa: F811
    first, second = pair
    data = {"label": first.label, "relationship": relationship}
    assert client.post(f"{BASE}/{second.label}/links", data, format="json").status_code == 201
    assert _link(client, first, second).json() == {"created": False}
    assert _types(client, second) == {first.label: relationship}
    assert _types(client, first) == {second.label: inverse}
    assert {row["label"]: row["related_types"] for row in client.get(BASE).json()} == {
        first.label: {second.label: inverse}, second.label: {first.label: relationship},
    }
    event = AuditEvent.objects.get(action=actions.EVIDENCE_LINKED)
    assert event.detail == {"other": first.label, "relationship": relationship}
    assert not FamilyLink.objects.exists()
    assert EvidenceLink.objects.count() == 1 and UseGrant.objects.count() == 2


def test_change_type_preserves_pair_and_audits_each_change_once(client, pair):  # noqa: F811
    first, second = pair
    url = f"{BASE}/{second.label}/links/{first.label}"
    data = {"relationship": "supports"}
    assert client.patch(url, data, format="json").status_code == 404
    assert _link(client, first, second).status_code == 201
    original = EvidenceLink.objects.get()
    assert client.patch(url, data, format="json").json() == data
    assert client.patch(url, data, format="json").status_code == 200
    assert _types(client, first) == {second.label: "supported_by"}
    assert EvidenceLink.objects.get().pk == original.pk
    event = AuditEvent.objects.get(action=actions.EVIDENCE_LINK_CHANGED)
    assert event.detail == {"other": first.label, "previous": "related", "relationship": "supports"}
    assert client.delete(f"{BASE}/{first.label}/links/{second.label}").status_code == 204
    event = AuditEvent.objects.get(action=actions.EVIDENCE_UNLINKED)
    assert event.detail == {"other": second.label, "relationship": "supported_by"}


def test_invalid_type_is_rejected_by_api_and_database(client, pair):  # noqa: F811
    first, second = pair
    url = f"{BASE}/{first.label}/links"
    bad = {"relationship": "unknown"}
    assert client.post(url, {"label": second.label, **bad}, format="json").status_code == 400
    assert _link(client, first, second).status_code == 201
    for payload in ({}, bad, {"relationship": ""}, {"relationship": None}):
        assert client.patch(f"{url}/{second.label}", payload, format="json").status_code == 400
    with pytest.raises(IntegrityError), transaction.atomic():
        EvidenceLink.objects.update(**bad)
    assert EvidenceLink.objects.get().relationship == "related"
    assert not AuditEvent.objects.filter(action=actions.EVIDENCE_LINK_CHANGED).exists()


def test_only_two_distinct_visible_evidence_items_are_accepted(client, pair):  # noqa: F811
    first, second = pair
    alias = LabelAlias.objects.create(label="EV-OLD", evidence_item=first, proceeding=first.proceeding)
    assert _link(client, first, first).status_code == 400
    assert _link(client, first, alias).status_code == 400
    # Upload enough items in C2 so `private` has a label that does not exist in C1.
    for idx in range(2):
        _upload(client, f"C2 filler {idx}", proceeding="C2")
    private = _upload(client, "Other case", proceeding="C2")
    letter = _upload(client, "Letter", placed_in="correspondence")
    for other in (private, letter):
        assert _link(client, other, first).status_code == _link(client, first, other).status_code == 404
    assert not EvidenceLink.objects.exists()
    case = Proceeding.objects.get(code="C1")
    for a, b in ((first, first), (second, first)):
        with pytest.raises(IntegrityError), transaction.atomic():
            EvidenceLink.objects.create(proceeding=case, first=a, second=b)


def test_link_never_crosses_cases_even_if_both_items_are_shared(client, pair):  # noqa: F811
    first, second = pair
    case = Proceeding.objects.get(code="C2")
    other = "/api/proceedings/C2/evidence"
    for item in pair:
        UseGrant.objects.create(proceeding=case, acquisition=item.acquisitions.get(), status="approved")
    assert _link(client, first, second).status_code == 201
    assert _labels(client, second, other) == []
    assert _link(client, second, first, other).status_code == 201
    assert client.delete(f"{other}/{first.label}/links/{second.label}").status_code == 204
    assert _labels(client, second) == [first.label]


@pytest.mark.parametrize("reason", ["sealed", "revoked", "trashed"])
def test_hidden_end_hides_link_and_prevents_changes(client, pair, reason):  # noqa: F811
    first, second = pair
    assert _link(client, first, second).status_code == 201
    if reason == "sealed":
        Restriction.objects.create(item=second, category=Restriction.Category.SEALED, created_by=second.created_by)
    elif reason == "revoked":
        UseGrant.objects.filter(acquisition__evidence_item=second).update(status=UseGrant.Status.REVOKED)
    else:
        assert client.post(f"{BASE}/{second.label}/trash", {}, format="json").status_code == 200
    assert _labels(client, first) == []
    assert [r["related_labels"] for r in client.get(BASE).json()] == [[]]
    assert _types(client, first) == {}
    assert [r["related_types"] for r in client.get(BASE).json()] == [{}]
    assert _link(client, first, second).status_code == 404
    url = f"{BASE}/{first.label}/links/{second.label}"
    assert client.patch(url, {"relationship": "duplicate"}, format="json").status_code == 404
    assert client.delete(f"{BASE}/{first.label}/links/{second.label}").status_code == 404
    assert EvidenceLink.objects.count() == 1
    if reason == "trashed":
        assert client.post(f"/api/proceedings/C1/trash/{second.label}/restore").status_code == 200
        assert _labels(client, first) == [second.label]


def test_copy_metadata_only_identifies_permitted_sources(client):  # noqa: F811
    source = _upload(client, "Shared letter", placed_in="correspondence", received_from="Hidden source",
                     name="hidden.pdf", proceeding="C1")
    revoked_acq = source.acquisitions.get()
    UseGrant.objects.filter(acquisition=revoked_acq).update(status="revoked")
    _upload(client, "Shared letter", received_from="Visible", name="visible.pdf", attach_to=source.label)
    result = client.post(f"{BASE}/{source.label}/mark-as-evidence", {}, format="json")
    assert result.status_code == 201
    url = f"{BASE}/{result.json()['label']}"
    detail = client.get(url).json()
    assert detail["acquisitions"][0]["received_from"] == "Visible"
    assert detail["versions"][0]["original_name"] == "visible.pdf"
    assert client.get(BASE).json()[0]["copied_from"] == source.label
    UseGrant.objects.filter(acquisition__evidence_item=source, proceeding__code="C1").update(status="revoked")
    assert client.get(BASE).json()[0]["copied_from"] is None
    assert source.label not in client.get(url).content.decode()


def _link_many(client, item, labels):
    return client.post(f"{BASE}/{item.label}/links", {"labels": labels}, format="json")


def test_group_type_uses_chosen_item_as_source_and_skips_existing_links(client, pair):  # noqa: F811
    first, source = pair
    last = _upload(client, "Last receipt")
    existing = _upload(client, "Statement")
    assert _link(client, source, existing).status_code == 201
    data = {"labels": [last.label, existing.label, first.label], "relationship": "has_attachment"}
    result = client.post(f"{BASE}/{source.label}/links", data, format="json")
    assert result.json() == {"created": [first.label, last.label], "existing": [existing.label]}
    assert _types(client, source) == {
        first.label: "has_attachment", last.label: "has_attachment", existing.label: "related",
    }
    assert _types(client, first) == _types(client, last) == {source.label: "attachment"}


def test_group_links_only_to_the_chosen_item_and_skips_repeats(client, pair):  # noqa: F811
    first, second = pair
    third = _upload(client, "Purchase order")
    fourth = _upload(client, "Statement")
    grants = UseGrant.objects.count()
    assert _link(client, first, second).status_code == 201
    targets = [third.label, first.label, fourth.label, third.label]
    saved = _link_many(client, second, targets)
    assert saved.status_code == 201
    assert saved.json() == {"created": [third.label, fourth.label], "existing": [first.label]}
    replay = _link_many(client, second, targets[::-1])
    assert replay.status_code == 200 and replay.json()["created"] == []
    assert _labels(client, second) == sorted(set(targets))
    for other in [first, third, fourth]:
        assert _labels(client, other) == [second.label]
    assert EvidenceLink.objects.count() == AuditEvent.objects.filter(action=actions.EVIDENCE_LINKED).count() == 3
    assert UseGrant.objects.count() == grants
    assert client.delete(f"{BASE}/{third.label}/links/{second.label}").status_code == 204
    assert _labels(client, third) == []
    assert _labels(client, second) == [first.label, fourth.label]


def test_group_requires_every_endpoint_in_scope_and_rolls_back_self_link(client, pair):  # noqa: F811
    first, second = pair
    for idx in range(2):
        _upload(client, f"C2 filler {idx}", proceeding="C2")
    private = _upload(client, "Another case", proceeding="C2")
    letter = _upload(client, "Letter", placed_in="correspondence")
    hidden = _upload(client, "Sealed item")
    Restriction.objects.create(item=hidden, category=Restriction.Category.SEALED, created_by=hidden.created_by)
    for other in [private, letter, hidden]:
        assert _link_many(client, second, [first.label, other.label]).status_code == 404
        assert _link_many(client, other, [first.label, second.label]).status_code == 404
    for labels in ([], [first.label, second.label], [first.label] * 100, "invalid"):
        assert _link_many(client, second, labels).status_code == 400
    for body in ({}, {"label": first.label, "labels": [first.label]}):
        assert client.post(f"{BASE}/{second.label}/links", body, format="json").status_code == 400
    assert not EvidenceLink.objects.exists()
    assert not AuditEvent.objects.filter(action=actions.EVIDENCE_LINKED).exists()
