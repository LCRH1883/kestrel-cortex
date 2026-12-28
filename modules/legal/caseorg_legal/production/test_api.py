"""Productions API: case scope, entries, format, preflight, freeze, manifest, status, redaction; document_date."""

import pytest
from rest_framework.test import APIClient

from caseorg_core.documents.models import UseGrant
from caseorg_core.review.models import ItemTag, Tag

from . import services
from .models import Production, ProductionEntry

pytestmark = pytest.mark.django_db

P = "/api/proceedings/PRD1"


def _production(client):
    res = client.post(f"{P}/productions", {"title": "First production", "recipient": "Defendant's counsel"},
                      format="json")
    assert res.status_code == 201, res.json()
    return res.json()


def test_signed_out_users_get_nothing(world):
    assert APIClient().get(f"{P}/productions").status_code in (401, 403)


def test_create_add_check_freeze_and_read_the_manifest(world, client):
    a, va = world.item()
    body = _production(client)
    assert body["editions"][0]["number"] == 1 and body["editions"][0]["format_default"] == "pdf"
    ed = body["editions"][0]["id"]
    res = client.post(f"{P}/production-editions/{ed}/entries", {"label": a.label}, format="json")
    assert res.status_code == 201, res.json()
    assert res.json()["version"] == 1 and res.json()["production_number"] is None
    entry_id = res.json()["id"]
    assert client.patch(f"{P}/production-editions/{ed}/entries/{entry_id}", {"format": "native"},
                        format="json").json()["format"] == "native"
    res = client.patch(f"{P}/production-editions/{ed}", {"format_default": "native", "apply_to_all": True},
                       format="json")
    assert res.json()["format_default"] == "native"
    check = client.get(f"{P}/production-editions/{ed}/preflight").json()
    assert check["can_freeze"] and check["blockers"] == []
    assert client.get(f"{P}/production-editions/{ed}/manifest").status_code == 404
    res = client.post(f"{P}/production-editions/{ed}/freeze")
    assert res.status_code == 200, res.json()
    assert res.json()["frozen"] and res.json()["entries"][0]["production_number"] == "P-0001"
    manifest = client.get(f"{P}/production-editions/{ed}/manifest").json()
    assert manifest["manifest"]["entries"][0]["production_number"] == "P-0001"
    status = client.get(f"{P}/evidence/{a.label}/production-status").json()
    assert status["versions"][0]["statuses"][0]["code"] == "produced"
    # Frozen: changes are refused with 409.
    assert client.post(f"{P}/production-editions/{ed}/entries", {"label": a.label},
                       format="json").status_code == 409
    assert client.delete(f"{P}/production-editions/{ed}/entries/{entry_id}").status_code == 409
    res = client.post(f"/api/proceedings/PRD1/productions/{body['id']}/editions", {"copy_from": ed}, format="json")
    assert res.status_code == 201 and res.json()["entries"][0]["production_number"] == "P-0001"


def test_freeze_with_blockers_returns_the_preflight(world, client):
    a, _ = world.item(audience=UseGrant.Audience.PRIVATE)
    ed = _production(client)["editions"][0]["id"]
    client.post(f"{P}/production-editions/{ed}/entries", {"label": a.label}, format="json")
    res = client.post(f"{P}/production-editions/{ed}/freeze")
    assert res.status_code == 400
    assert res.json()["preflight"]["blockers"][0]["code"] == "not_shareable"
    assert "not cleared for sharing" in res.json()["detail"]


def test_another_cases_items_and_editions_are_refused(world, client):
    foreign, _ = world.item(case=world.other)
    ed = _production(client)["editions"][0]["id"]
    assert client.post(f"{P}/production-editions/{ed}/entries", {"label": foreign.label},
                       format="json").status_code == 404
    assert not ProductionEntry.objects.exists()
    other_prod = services.create_production(world.other, title="Elsewhere", user=world.user)
    other_ed = other_prod.editions.get().id
    for url in (f"{P}/production-editions/{other_ed}", f"{P}/production-editions/{other_ed}/preflight",
                f"{P}/productions/{other_prod.id}"):
        assert client.get(url).status_code == 404, url
    assert client.post(f"{P}/production-editions/{other_ed}/freeze").status_code == 404
    assert client.get(f"{P}/evidence/{foreign.label}/production-status").status_code == 404
    assert [p["title"] for p in client.get(f"{P}/productions").json()] == ["First production"]
    assert Production.objects.count() == 2


def test_a_version_this_case_may_not_use_is_refused(world, client):
    a, _ = world.item()
    world.version(a, "copy from elsewhere", grant=False)
    ed = _production(client)["editions"][0]["id"]
    assert client.post(f"{P}/production-editions/{ed}/entries", {"label": a.label, "version": 2},
                       format="json").status_code == 404
    # Without a version: the latest one this case may use.
    assert client.post(f"{P}/production-editions/{ed}/entries", {"label": a.label},
                       format="json").json()["version"] == 1


def test_redaction_confirmation_needs_an_explicit_tick(world, client):
    a, _ = world.item()
    url = f"{P}/evidence/{a.label}/redaction-confirmations"
    assert client.post(url, {"version": 1, "confirmed": False}, format="json").status_code == 400
    res = client.post(url, {"version": 1, "confirmed": True, "note": "Checked"}, format="json")
    assert res.status_code == 201 and res.json()["confirmed_by"] == "producer"
    assert [r["version"] for r in client.get(url).json()] == [1]
    status = client.get(f"{P}/evidence/{a.label}/production-status").json()
    assert status["needs_redaction"] is False and status["versions"][0]["redaction_confirmed"] is True
    tag, _ = Tag.objects.get_or_create(name=services.REDACTION_TAG)
    ItemTag.objects.create(item=a, tag=tag, proceeding=world.case, added_by=world.user)
    world.version(a, "second copy")
    status = client.get(f"{P}/evidence/{a.label}/production-status").json()
    assert status["needs_redaction"] is True
    assert [v["redaction_confirmed"] for v in status["versions"]] == [True, False]
    foreign, _ = world.item(case=world.other)
    assert client.post(f"{P}/evidence/{foreign.label}/redaction-confirmations", {"version": 1, "confirmed": True},
                       format="json").status_code == 404


def test_document_date_is_read_and_written_on_the_item(world, client):
    a, _ = world.item()
    url = f"{P}/evidence/{a.label}"
    assert client.get(url).json()["document_date"] is None
    res = client.patch(url, {"document_date": "2024-03-14"}, format="json")
    assert res.status_code == 200 and res.json()["document_date"] == "2024-03-14"
    assert [r["document_date"] for r in client.get(f"{P}/evidence").json() if r["label"] == a.label] == [
        "2024-03-14"]
    assert client.patch(url, {"document_date": "not a date"}, format="json").status_code == 400
    assert client.patch(url, {"document_date": None}, format="json").json()["document_date"] is None
    foreign, _ = world.item(case=world.other)
    assert client.patch(f"{P}/evidence/{foreign.label}", {"document_date": "2024-01-01"},
                        format="json").status_code == 404
